from itertools import groupby
from typing import Any

from backend.app.schemas.blueprint import Blueprint, ParagraphElement, RunInfo


def _format_key(run: RunInfo) -> tuple[object, ...]:
    """Identify adjacent runs with equal effective formatting."""
    return (*run.effective.model_dump().values(), run.underline)


def to_compact(
    blueprint: Blueprint, *, include_stories: bool = False, expanded_ids: set[str] | None = None,
    max_expanded_chars: int = 12_000,
) -> list[dict[str, Any]]:
    """Project document elements into a bounded text view with grouped spacing."""
    styles = {style.id: style.effective for style in blueprint.styles}
    expanded_ids = expanded_ids or set()
    # All explicitly expanded targets share one cap so planner context stays bounded.
    remaining_expanded_chars = max_expanded_chars
    heading_levels = {style.id: style.heading_level for style in blueprint.styles if style.heading_level is not None}
    parents_with_content = {
        parent_id for element in blueprint.elements
        if (parent_id := getattr(element, "parent_id", None)) is not None
    }
    entries: list[dict[str, Any]] = []
    elements = list(blueprint.elements)
    if include_stories:
        stories = {
            paragraph.id: paragraph
            for section in blueprint.sections
            for story in (*section.headers.values(), *section.footers.values())
            for paragraph in story.paragraphs
        }
        elements.extend(stories.values())
    for element in elements:
        style = getattr(element, "style", None)
        text = getattr(element, "text", "")
        expanded = element.id in expanded_ids and remaining_expanded_chars > 0
        effective = styles.get(style)
        if isinstance(element, ParagraphElement):
            if (
                not text.strip() and element.id.startswith("p_")
                and element.id not in parents_with_content and not expanded
            ):
                if entries and entries[-1]["type"] == "empty":
                    entries[-1]["count"] += 1
                else:
                    entries.append({"type": "empty", "count": 1, "first_id": element.id})
                continue
            groups = [
                (formatting, "".join(run.text for run in runs))
                for formatting, runs in groupby(element.runs, key=_format_key)
            ]
            formatting = next((key for key, content in groups if content.strip()), None)
            font = formatting[0] if formatting else (effective.font if effective else None)
            size = formatting[1] if formatting else (effective.size_pt if effective else None)
        else:
            font = effective.font if effective else None
            size = effective.size_pt if effective else None
        text_limit = min(len(text), remaining_expanded_chars) if expanded else 120
        compact_text = text[:text_limit]
        if expanded:
            remaining_expanded_chars -= len(compact_text)
        entry = {
            "id": element.id, "type": element.type, "style": style,
            "font": font, "size_pt": size, "text": compact_text,
        }
        if len(compact_text) < len(text):
            entry["text_truncated"] = True
        if isinstance(element, ParagraphElement) and element.id.startswith("p_") and style in heading_levels:
            entry["heading_level"] = heading_levels[style]
        entries.append(entry)
    return entries
