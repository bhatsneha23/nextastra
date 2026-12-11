import json
import re

from backend.app.agents.llm import LLMError, parse_plan
from backend.app.agents.offline_language import clauses, interpret_clause
from backend.app.schemas.edit_plan import EditPlan, ParagraphTextTarget, ReplaceText, SetText, SetTextFormat

SET = re.compile(r"set (p_[1-9]\d*) to (.+)", re.IGNORECASE | re.DOTALL)
REPLACE = re.compile(r'replace "([^"]+)" with "([^"]*)"(?: in (p_[1-9]\d*))?', re.IGNORECASE)

FORMAT = re.compile(
    r'format (?:(p_[1-9]\d*)(?: text "([^"]+)")?|headings ([1-9](?:,[1-9])*)|(all headings)) (.+)',
    re.IGNORECASE,
)
FORMAT_HELP = 'Format p_1 size=14, Format p_1 text "draft" bold=true, or Format headings 1,2 color=#123456'


def _format_plan(match: re.Match[str], document: list[dict]) -> EditPlan:
    """Translate explicit local formatting commands into the typed plan."""
    paragraph, text, levels, all_headings, options = match.groups()
    properties: dict[str, object] = {}
    for option in options.split():
        key, separator, value = option.partition("=")
        if not separator or ("size_pt" if key == "size" else key) in properties or key not in {"size", "color", "bold", "italic"}:
            raise LLMError("Use size, color, bold or italic once each, as name=value")
        if key in {"bold", "italic"}:
            if value not in {"true", "false"}:
                raise LLMError(f"Use {key}=true or {key}=false")
            properties[key] = value == "true"
        elif key == "size":
            try:
                properties["size_pt"] = float(value)
            except ValueError as exc:
                raise LLMError("Font size must be a number in points") from exc
        else:
            properties[key] = value
    if paragraph:
        target = {"kind": "paragraph", "element_id": paragraph.lower(), "text": text}
    else:
        selected = sorted({entry["heading_level"] for entry in document
                           if "heading_level" in entry and entry.get("id", "").startswith("p_")})
        if all_headings and not selected:
            raise LLMError("No built-in Word headings were found. Specify a body paragraph ID instead.")
        target = {"kind": "heading_styles", "levels": selected if all_headings else list(map(int, levels.split(",")))}
    return parse_plan({"actions": [{"action": "set_text_format", "target": target, **properties}]})


def _check_contradictions(plan: EditPlan, index: list[dict]) -> None:
    """Refuse conflicting values on the same original formatting or text target."""
    formatting: dict[tuple[str, str], list[tuple[str | None, object]]] = {}
    replacements: dict[tuple[str, str], str] = {}
    for action in plan.actions:
        if isinstance(action, (SetText, ReplaceText)):
            original = action.find if isinstance(action, ReplaceText) else ""
            text = action.replace if isinstance(action, ReplaceText) else action.text
            key = action.element_id, original
            if any(
                other_id == action.element_id and (
                    (fragment == original and previous != text)
                    or (fragment != original and (fragment in original or original in fragment))
                ) for (other_id, fragment), previous in replacements.items()
            ):
                raise LLMError(f"Conflicting text edits target {action.element_id}.")
            replacements[key] = text
        if not isinstance(action, SetTextFormat):
            continue
        if isinstance(action.target, ParagraphTextTarget):
            ids = [action.target.element_id]
        else:
            ids = [item["id"] for item in index if item["heading"] in action.target.levels]
        for identifier in ids:
            for name in ("size_pt", "color", "bold", "italic"):
                value = getattr(action, name)
                if value is None:
                    continue
                if name == "color":
                    value = value.upper()
                source = action.source_color.upper() if action.source_color else None
                prior = formatting.setdefault((identifier, name), [])
                if any(
                    previous != value and (
                        other is None or source is None or other == source or other == value or source == previous
                    )
                    for other, previous in prior
                ):
                    raise LLMError(f"Conflicting {name} instructions target {identifier}.")
                prior.append((source, value))


class LocalPlanner:
    """Interpret bounded text-editing language without a network call."""

    offline = True

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Resolve all instructions before returning any typed actions."""
        payload = json.loads(prompt)
        request = payload["request"].strip()
        document = payload["document"]
        index = payload.get("target_index", [])
        actions = []
        try:
            for clause in clauses(request):
                if match := FORMAT.fullmatch(clause):
                    actions.extend(_format_plan(match, document).actions)
                elif match := SET.fullmatch(clause):
                    target, text = match.groups()
                    actions.append(SetText(action="set_text", element_id=target.lower(), text=text))
                else:
                    actions.extend(interpret_clause(clause, index))
            plan = parse_plan({"actions": actions})
            _check_contradictions(plan, index)
            return plan
        except LLMError as exc:
            return EditPlan(actions=[], clarification_required=str(exc)[:500])
