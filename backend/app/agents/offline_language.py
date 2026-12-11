import re
from typing import Any

from backend.app.agents.llm import LLMError
from backend.app.schemas.blueprint import Blueprint, ParagraphElement

QUOTED = re.compile(r'''"([^"]*)"|“([^”]*)”|‘([^’]*)’|(?<!\w)'((?:[^']|'(?=\w))*)'(?!\w)''')
BOUNDARY = re.compile(
    r"\s*(?:[;\n]+|(?:,?\s+and(?:\s+then)?|,?\s+then|[.,])\s+"
    r"(?=(?:please\s+)?(?:change|set|make|turn|replace|swap|format|bold|italicize|color|centre|center|delete|add|insert|remove|resize)\b))\s*",
    re.IGNORECASE,
)
COLORS = {
    "red": "#FF0000", "yellow": "#FFFF00", "blue": "#0000FF", "green": "#008000",
    "black": "#000000", "white": "#FFFFFF", "orange": "#FFA500", "purple": "#800080",
    "gray": "#808080", "grey": "#808080", "pink": "#FFC0CB", "brown": "#A52A2A",
}
COLOR = r"(?:#[\da-f]{6}|" + "|".join(COLORS) + ")"
NUMBER = r"\d+(?:\.\d+)?"
UNITS = r"(?:\s*(?:pt|points?))?"
ORDINALS = {word: index for index, word in enumerate(
    ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"), 1
)}
CASELESS = re.IGNORECASE


def quoted_parts(request: str) -> list[str]:
    """Extract literal quoted text without normalizing its content."""
    return [next(value for value in match.groups() if value is not None) for match in QUOTED.finditer(request)]


def clauses(request: str) -> list[str]:
    """Split instruction boundaries outside quoted literals."""
    masked = QUOTED.sub(lambda match: "X" * len(match.group()), request)
    result = []
    start = 0
    for match in BOUNDARY.finditer(masked):
        result.append(request[start:match.start()].strip())
        start = match.end()
    result.append(request[start:].strip())
    return result


def document_index(blueprint: Blueprint, request: str) -> list[dict[str, Any]]:
    """Project target and exact-match metadata without sending full paragraph text."""
    headings = {style.id: style.heading_level for style in blueprint.styles}
    paragraphs = {item.id: item for item in blueprint.elements if isinstance(item, ParagraphElement)}
    groups: dict[str, str] = {}
    for section in blueprint.sections:
        for story in (*section.headers.values(), *section.footers.values()):
            paragraphs.update({item.id: item for item in story.paragraphs})
            if story.paragraphs:
                groups.update({item.id: story.paragraphs[0].id for item in story.paragraphs})
    literals = set(quoted_parts(request)) - {""}
    return [{
        "id": item.id,
        "heading": headings.get(item.style),
        "story": groups.get(item.id),
        "title": item.style == "Title",
        "nonempty": bool(item.text.strip()),
        "colors": sorted({run.effective.color.upper() for run in item.runs
                          if run.text.strip() and run.effective.color}),
        "matches": {literal: item.text.count(literal) for literal in literals if literal in item.text},
    } for item in paragraphs.values()]


def _targets(reference: str, index: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve supported target phrases without guessing from visual position."""
    ref = re.sub(r"^(?:the\s+)", "", reference.strip().lower())
    body = [item for item in index if item["id"].startswith("p_") and item["nonempty"]]
    headings = [item for item in body if item["heading"] is not None]
    if ref in {"all text", "all body text", "body text", "entire body"}:
        selected = body
    elif ref in {"all headings", "every heading"}:
        selected = headings
    elif ref in {"title", "document title"}:
        selected = [item for item in body if item["title"]]
        if len(selected) > 1:
            raise LLMError("Multiple paragraphs use the Word Title style. Specify a paragraph ID.")
    elif match := re.fullmatch(r"(?:(?:all|every)\s+)?(header|footer)s?(?:\s+text)?(?:\s+(?:(?:on|of|for)\s+(?:every|all)\s+pages?))?", ref):
        prefix = "hdr_" if match[1] == "header" else "ftr_"
        selected = [item for item in index if item["id"].startswith(prefix) and item["nonempty"]]
        if len({item["story"] for item in selected}) > 1 and not re.search(r"\b(?:all|every)\b", ref):
            raise LLMError(f"Multiple {match[1]} stories exist. Specify a paragraph ID or explicitly select every {match[1]}.")
    elif match := re.fullmatch(r"heading(?: level)?\s+([1-9])", ref):
        selected = [item for item in headings if item["heading"] == int(match[1])]
    elif match := re.fullmatch(r"(\w+) heading", ref):
        ordinal = ORDINALS.get(match[1])
        if ordinal is None and (number := re.fullmatch(r"([1-9]\d{0,3})(?:st|nd|rd|th)", match[1])):
            ordinal = int(number[1])
        selected = headings[ordinal - 1:ordinal] if ordinal else []
    elif re.fullmatch(r"(?:p|hdr|ftr)_[1-9]\d*", ref):
        selected = [item for item in index if item["id"] == ref and item["nonempty"]]
    else:
        raise LLMError("Specify the Word Title, a heading number or level, header/footer text, all body text, or a paragraph ID.")
    if not selected:
        raise LLMError(f"No editable text matches the requested target: {reference}.")
    return selected


def _rgb(value: str) -> str:
    """Resolve a supported CSS-style named color or explicit RGB value."""
    return COLORS.get(value.lower(), value.upper())


def _format(reference: str, index: list[dict[str, Any]], **properties: Any) -> list[dict[str, Any]]:
    """Create formatting actions for fully resolved paragraphs."""
    selected = _targets(reference, index)
    if source := properties.get("source_color"):
        selected = [item for item in selected if source in item["colors"]]
        if not selected:
            raise LLMError(f"No matching {source} text was found in {reference}.")
    return [{
        "action": "set_text_format", "target": {"kind": "paragraph", "element_id": item["id"]}, **properties,
    } for item in selected]


def interpret_clause(clause: str, index: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert one supported natural-language clause to typed-plan data."""
    phrase = re.sub(r"^please\s+", "", clause.strip(), flags=CASELESS).rstrip(".!?").rstrip()
    literals = quoted_parts(phrase)
    template = QUOTED.sub("@literal@", phrase)
    if match := re.fullmatch(r"(?:replace|swap) (?:the (?:word|phrase) )?@literal@ (?:with|for|to) @literal@(?: in (.+))?", template, CASELESS):
        if len(literals) != 2 or not literals[0]:
            raise LLMError("Quote the text to find and its replacement.")
        find, replacement = literals
        selected = _targets(match[1], index) if match[1] else [
            item for item in index if item["id"].startswith("p_") and item["matches"].get(find)
        ]
        selected = [item for item in selected if item["matches"].get(find)]
        if len(selected) != 1 or not selected[0]["id"].startswith("p_") or (
            selected[0]["matches"][find] != 1 and not re.fullmatch(r"p_\d+", match[1] or "", CASELESS)
        ):
            raise LLMError("The replacement needs a unique match in a body paragraph. Specify the paragraph ID or quote a longer passage.")
        return [{"action": "replace_text", "element_id": selected[0]["id"], "find": find, "replace": replacement}]
    if match := re.fullmatch(r"(?:change|set) (?:the )?(?:font |text )?size (?:of|for) (.+?) to (" + NUMBER + ")" + UNITS, phrase, CASELESS):
        return _format(match[1], index, size_pt=float(match[2]))
    if match := re.fullmatch(r"(?:change|set) (?:the )?(?:font |text )?size to (" + NUMBER + ")" + UNITS + r" for (.+)", phrase, CASELESS):
        return _format(match[2], index, size_pt=float(match[1]))
    if match := re.fullmatch(r"(?:make|set|change) (.+?) (?:to )?(" + NUMBER + ")" + UNITS, phrase, CASELESS):
        return _format(match[1], index, size_pt=float(match[2]))
    if match := re.fullmatch(r"(?:change|replace|turn) (" + COLOR + ") (?:to|with|into) (" + COLOR + ") (?:in|on) (.+)", phrase, CASELESS):
        return _format(match[3], index, source_color=_rgb(match[1]), color=_rgb(match[2]))
    if match := re.fullmatch(r"(?:change|set) (?:the )?(?:font |text )?colou?r (?:of|for) (.+?) (?:from (" + COLOR + ") )?to (" + COLOR + ")", phrase, CASELESS):
        properties = {"color": _rgb(match[3])}
        if match[2]:
            properties["source_color"] = _rgb(match[2])
        return _format(match[1], index, **properties)
    if match := re.fullmatch(r"make (.+?) (?:bold and italic|italic and bold)", phrase, CASELESS):
        return _format(match[1], index, bold=True, italic=True)
    if match := re.fullmatch(r"(?:make|turn|colou?r) (.+?) (?:to )?(" + COLOR + r"|(?:not |non-)?(?:bold|italic))", phrase, CASELESS):
        value = match[2].lower()
        if value.endswith(("bold", "italic")):
            property_name = "bold" if value.endswith("bold") else "italic"
            return _format(match[1], index, **{property_name: value == property_name})
        return _format(match[1], index, color=_rgb(value))
    if match := re.fullmatch(r"(bold|italicize|italicise|unbold) (.+)", phrase, CASELESS):
        verb = match[1].lower()
        return _format(match[2], index, **{"italic" if verb.startswith("italic") else "bold": verb != "unbold"})
    raise LLMError("Offline editing supports quoted text replacement and explicit size, color, bold, or italic changes.")
