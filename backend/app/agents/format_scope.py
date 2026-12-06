import re

from backend.app.schemas.edit_plan import EditPlan, ParagraphTextTarget, SetTextFormat

QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')
PARAGRAPH = re.compile(r"\bp_[1-9][0-9]*\b", re.IGNORECASE)
LEVELS = re.compile(r"\bheadings?(?:\s+levels?)?\s+([1-9]\b(?:\s*(?:,|and)\s*[1-9]\b)*)", re.IGNORECASE)
PAGE = re.compile(r"\b(?:page\s+\d+|(?:first|second|third|last|next|previous)\s+page)\b", re.IGNORECASE)


def check_format_scope(request: str, document: list[dict], plan: EditPlan) -> str | None:
    """Require formatting selectors grounded in the user's current instruction."""
    actions = [action for action in plan.actions if isinstance(action, SetTextFormat)]
    if re.match(r"^\s*format\b", request, re.IGNORECASE) and (not actions or len(actions) != len(plan.actions)):
        return "Specify one supported text-formatting instruction, separately from other edits."
    if not actions:
        return None
    quotes = {match.group(1) or match.group(2) for match in QUOTED.finditer(request)}
    instruction = QUOTED.sub("", request)
    if PAGE.search(instruction):
        return "Page-based formatting targets are unsupported. Specify a body paragraph ID or heading levels."
    if re.search(r"\b(?:except|excluding|other than)\b", instruction, re.IGNORECASE):
        return "List only the paragraph IDs or heading levels to format."
    paragraphs = {identifier.lower() for identifier in PARAGRAPH.findall(instruction)}
    all_headings = bool(re.search(r"\ball\s+headings\b", instruction, re.IGNORECASE))
    levels = {
        entry["heading_level"] for entry in document
        if "heading_level" in entry and entry.get("id", "").startswith("p_")
    } if all_headings else {
        int(level) for match in LEVELS.findall(instruction) for level in re.findall(r"[1-9]", match)
    }
    cues = {
        "size_pt": r"\b(?:size|points?|pt)\b|\dpt\b",
        "color": r"\b(?:colou?r|red|blue|green|black|white|gray|grey|orange|purple|yellow|pink|brown)\b|#[0-9a-f]{6}\b",
        "bold": r"\b(?:bold|unbold|boldface)\b",
        "italic": r"\b(?:italics?|italicize|italicise)\b",
    }
    planned_levels: set[int] = set()
    planned_paragraphs: set[str] = set()
    for name, cue in cues.items():
        if any(getattr(action, name) is not None for action in actions) and not re.search(cue, instruction, re.IGNORECASE):
            return "Specify the font properties to change: size, color, bold, or italic."
    explicit = re.findall(r"\b(size|color|bold|italic)\s*=\s*([#\w.+-]+)", instruction, re.IGNORECASE)
    for name, value in explicit:
        property_name = {"size": "size_pt"}.get(name.lower(), name.lower())
        proposed = [getattr(action, property_name) for action in actions if getattr(action, property_name) is not None]
        if property_name == "size_pt":
            try:
                requested_value = float(value)
            except ValueError:
                return "Font size must be a number in points."
        else:
            requested_value = {"true": True, "false": False}.get(value.lower(), value.lower())
            proposed = [item.lower() if isinstance(item, str) else item for item in proposed]
        if not proposed or any(item != requested_value for item in proposed):
            return "The edit plan does not match the explicit font properties. Please restate the formatting."
    for action in actions:
        target = action.target
        if isinstance(target, ParagraphTextTarget):
            planned_paragraphs.add(target.element_id)
            if target.element_id not in paragraphs:
                return "Specify the body paragraph ID to format, such as p_1."
            if (target.text is not None and target.text not in quotes) or (target.text is None and quotes):
                return "Specify the exact text to format in double quotes, or request the whole paragraph."
        else:
            planned_levels.update(target.levels)
    if planned_paragraphs and planned_paragraphs != paragraphs:
        return "Specify every body paragraph to format by ID."
    if planned_levels != levels and (planned_levels or all_headings):
        return "Specify the Word heading levels to format, or explicitly request all headings."
    return None
