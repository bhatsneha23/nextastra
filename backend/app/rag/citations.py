import re
from collections.abc import Iterable

from backend.app.schemas.edit_plan import (
    AddTableRow, EditAction, EditPlan, InsertParagraphAfter, ReplaceText,
    SetFooterText, SetHeaderText, SetTableCell, SetText,
)

CITATION_ID = re.compile(r"\[(C\d+)\]")
SOURCES_REQUEST = re.compile(
    r"\b(?:add|append|include|insert|list|show|provide)\b.{0,80}\b(?:sources|references|bibliography)\b",
    re.IGNORECASE | re.DOTALL,
)


def _generated_text(action: EditAction) -> Iterable[str]:
    """Yield the text the action will actually write."""
    if isinstance(action, (SetText, InsertParagraphAfter, SetTableCell, SetHeaderText, SetFooterText)):
        yield action.text
    elif isinstance(action, ReplaceText):
        yield action.replace
    elif isinstance(action, AddTableRow):
        yield from action.cells


def citation_ids(plan: EditPlan) -> set[str]:
    """Find research IDs used in the plan's generated text."""
    return {identifier for action in plan.actions for text in _generated_text(action)
            for identifier in CITATION_ID.findall(text)}


def validate_citation_ids(plan: EditPlan, available: set[str]) -> list[str]:
    """Reject missing or unsupported citations on researched text edits."""
    used = citation_ids(plan)
    unknown = used - available
    if unknown:
        return ["Unknown citation IDs: " + ", ".join(sorted(unknown))]
    for action in plan.actions:
        text = " ".join(_generated_text(action)).strip()
        if text and not CITATION_ID.search(text):
            return [f"Use an available citation ID such as [C1] for researched text in {action.element_id}"]
    return []
