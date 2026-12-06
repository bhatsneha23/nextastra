import json
import re

from backend.app.agents.llm import LLMError
from backend.app.schemas.edit_plan import EditPlan, ReplaceText, SetText

SET = re.compile(r"set (p_[1-9]\d*) to (.+)", re.IGNORECASE | re.DOTALL)
REPLACE = re.compile(r'replace "([^"]+)" with "([^"]*)"(?: in (p_[1-9]\d*))?', re.IGNORECASE)


class LocalPlanner:
    """Support explicit text edits without a model or a network call."""

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Translate a supported local command into the existing edit schema."""
        payload = json.loads(prompt)
        request = payload["request"].strip()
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
        raise LLMError('Local mode supports Set p_1 to new text or Replace "old" with "new" in p_1')
