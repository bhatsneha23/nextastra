from backend.app.appliers.docx_applier import TARGET_TYPES
from backend.app.appliers.errors import InvalidImageError, InvalidTargetError
from backend.app.appliers.text_format import resolve_text_targets
from backend.app.appliers.images import image_stream
from backend.app.schemas.blueprint import Blueprint, ImageElement, StoryParagraph, TextboxElement
from backend.app.schemas.edit_plan import EditPlan, ReplaceImage, ReplaceWithImage, SetTextFormat


def validate_edit_plan(blueprint: Blueprint, plan: EditPlan) -> list[str]:
    """Check original targets, read-only content, images, and the deletion limit."""
    if plan.clarification_required:
        return [plan.clarification_required]
    targets = {element.id: element for element in blueprint.elements}
    for section in blueprint.sections:
        for story in (*section.headers.values(), *section.footers.values()):
            for element in (*story.paragraphs, *story.images, *story.textboxes):
                targets[element.id] = element

    body_ids = {
        element.id for element in blueprint.elements
        if isinstance(element, ImageElement) or getattr(element, "text", "").strip()
    }
    children: dict[str, set[str]] = {}
    for element in blueprint.elements:
        if isinstance(element, (TextboxElement, ImageElement)) and element.parent_id:
            children.setdefault(element.parent_id, set()).add(element.id)

    errors = []
    deleted: set[str] = set()
    for index, action in enumerate(plan.actions, start=1):
        if isinstance(action, SetTextFormat):
            try:
                resolved = resolve_text_targets(blueprint, action)
                if deleted.intersection(resolved):
                    errors.append(f"Action {index} (set_text_format): a target was already removed")
            except InvalidTargetError as exc:
                errors.append(f"Action {index} (set_text_format): {exc}")
            continue
        identifier = action.element_id
        element = targets.get(identifier)
        prefix = f"Action {index} ({action.action}, {identifier})"
        if element is None or identifier in deleted:
            errors.append(f"{prefix}: target does not exist or was already removed")
            continue
        if _read_only(element):
            errors.append(f"{prefix}: target is read-only")
            continue
        if identifier.split("_", 1)[0] not in TARGET_TYPES[action.action]:
            errors.append(f"{prefix}: action does not fit the target type")
            continue
        if isinstance(element, StoryParagraph) and element.contains_fields and not plan.allow_field_overwrite:
            errors.append(f"{prefix}: target contains fields and requires allow_field_overwrite")
        dependents = children.get(identifier, set())
        if action.action in {"delete_element", "set_text", "replace_with_image"} and any(
            _read_only(targets[dependent]) for dependent in dependents
        ):
            errors.append(f"{prefix}: target contains a read-only floating image or text box")
        if isinstance(action, (ReplaceImage, ReplaceWithImage)):
            try:
                image_stream(action.image_path).close()
            except InvalidImageError as exc:
                errors.append(f"{prefix}: {exc}")
        if action.action == "delete_element":
            deleted.add(identifier)
            deleted.update(dependents)
    deleted_count = len(body_ids & deleted)
    # Refuse plans that could accidentally remove a substantial part of the document.
    if deleted_count * 10 > len(body_ids) * 3:
        errors.append(
            f"Plan deletes {deleted_count} of {len(body_ids)} non-empty body elements. "
            "The limit is 30%."
        )
    return errors


def _read_only(element: object) -> bool:
    """Identify elements outside the editable DOCX surface."""
    return isinstance(element, TextboxElement) or (
        isinstance(element, ImageElement) and element.placement == "floating"
    )
