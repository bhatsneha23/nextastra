from pathlib import Path

from backend.app.agents.llm import LLMClient, LLMError, parse_plan
from backend.app.schemas.edit_plan import EditPlan, ReplaceImage, ReplaceWithImage


class SessionLLM:
    """Resolve planner image references through the current session's uploads."""

    def __init__(self, llm: LLMClient, images: dict[str, Path]) -> None:
        """Keep a per-request allowlist of uploaded image paths."""
        self.llm = llm
        self.offline = bool(getattr(llm, "offline", False))
        self.images = images

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Translate authorized IDs to filesystem paths after the planner returns."""
        plan = parse_plan(self.llm.plan(system, prompt))
        actions = []
        for action in plan.actions:
            if isinstance(action, (ReplaceImage, ReplaceWithImage)):
                image = self.images.get(action.image_path)
                if image is None:
                    raise LLMError("Use an image ID uploaded to this session for image actions")
                action = action.model_copy(update={"image_path": str(image)})
            actions.append(action)
        return plan.model_copy(update={"actions": actions})
