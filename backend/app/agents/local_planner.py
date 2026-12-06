import json
import re

from backend.app.agents.llm import LLMError, parse_plan
from backend.app.schemas.edit_plan import EditPlan, ReplaceText, SetText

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


class LocalPlanner:
    """Support explicit text edits without a model or a network call."""

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Translate a supported local command into the existing edit schema."""
        payload = json.loads(prompt)
        request = payload["request"].strip()
        if match := FORMAT.fullmatch(request):
            return _format_plan(match, payload["document"])
        if match := SET.fullmatch(request):
            target, text = match.groups()
            return EditPlan(actions=[SetText(action="set_text", element_id=target.lower(), text=text)])
        if match := REPLACE.fullmatch(request):
            find, replacement, target = match.groups()
            if target is None:
                candidates = [entry["id"] for entry in payload["document"]
                              if entry.get("id", "").startswith("p_") and find in entry.get("text", "")]
                if len(candidates) != 1:
                    raise LLMError("Specify the paragraph for this replacement, for example: Replace \"old\" with \"new\" in p_1")
                target = candidates[0]
            return EditPlan(actions=[ReplaceText(
                action="replace_text", element_id=target.lower(), find=find, replace=replacement,
            )])
        raise LLMError('Local mode supports Set p_1 to new text, Replace "old" with "new" in p_1, and explicit formatting. Examples: ' + FORMAT_HELP)
