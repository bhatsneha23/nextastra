from itertools import groupby
from typing import Any

from backend.app.schemas.blueprint import Blueprint, ParagraphElement, RunInfo


def _format_key(run: RunInfo) -> tuple[object, ...]:
    """Identify adjacent runs with equal effective formatting."""
    return (*run.effective.model_dump().values(), run.underline)


def to_compact(blueprint: Blueprint) -> list[dict[str, Any]]:
    """Project body elements into a small text view with grouped spacing."""
    styles = {style.id: style.effective for style in blueprint.styles}
    parents_with_content = {
        parent_id for element in blueprint.elements
        if (parent_id := getattr(element, "parent_id", None)) is not None
    }
    entries: list[dict[str, Any]] = []
    for element in blueprint.elements:
        style = getattr(element, "style", None)
        text = getattr(element, "text", "")
        effective = styles.get(style)
        if isinstance(element, ParagraphElement):
            if not text.strip() and element.id not in parents_with_content:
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
        entries.append({
            "id": element.id, "type": element.type, "style": style,
            "font": font, "size_pt": size, "text": text[:120],
        })
    return entries
