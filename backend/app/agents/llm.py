import json
from collections import deque
from collections.abc import Iterable
from threading import Lock
from typing import Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from openai import OpenAIError
from pydantic import ValidationError

from backend.app.config import Settings
from backend.app.schemas.edit_plan import EditPlan


class LLMError(ValueError):
    """The planner could not produce a usable plan."""


class LLMClient(Protocol):
    """Accept a planning prompt and return an EditPlan."""

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Generate a typed edit plan."""
        ...


def parse_plan(value: object) -> EditPlan:
    """Validate provider data and surface concise, field-specific issues."""
    try:
        if isinstance(value, EditPlan):
            return value
        if isinstance(value, str):
            return EditPlan.model_validate(json.loads(value))
        return EditPlan.model_validate(value)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Invalid edit-plan JSON at line {exc.lineno}, column {exc.colno}") from exc
    except ValidationError as exc:
        issues = [
            f"{'.'.join(map(str, error['loc'])) or 'plan'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        raise LLMError("Invalid edit plan: " + "; ".join(issues)) from exc


class FakeLLM:
    """Return scripted responses in order and repeat the last when exhausted."""

    def __init__(self, plans: Iterable[object] = ()) -> None:
        """Configure optional scripted plans or malformed responses for tests."""
        self._lock = Lock()
        self._plans = deque(plans)
        self._last: object = EditPlan(actions=[])

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Return the next scripted response after schema validation."""
        with self._lock:
            if self._plans:
                self._last = self._plans.popleft()
            return parse_plan(self._last)


class OpenAIClient:
    """Request JSON through LangChain and validate it with the shared schema."""

    def __init__(self, api_key: str, model: str) -> None:
        """Configure a bounded structured-output request."""
        self._model = ChatOpenAI(model=model, api_key=api_key, timeout=30, max_retries=0)
        self._structured = self._model.with_structured_output(method="json_mode", include_raw=True)

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Validate JSON mode output against EditPlan."""
        try:
            response = self._structured.invoke([
                SystemMessage(content=system), HumanMessage(content=prompt),
            ])
        except OpenAIError as exc:
            raise LLMError(f"OpenAI planning request failed ({type(exc).__name__})") from exc
        if response["parsing_error"] is not None:
            raise LLMError("OpenAI did not return a valid JSON object")
        return parse_plan(response["parsed"])


def create_llm(settings: Settings) -> LLMClient:
    """Select OpenAI only when explicitly configured with a key."""
    if settings.llm_provider == "openai" and settings.openai_api_key:
        return OpenAIClient(settings.openai_api_key.get_secret_value(), settings.openai_model)
    if settings.fake_edit_plan is not None:
        return FakeLLM([settings.fake_edit_plan])
    from backend.app.agents.local_planner import LocalPlanner

    return LocalPlanner()
