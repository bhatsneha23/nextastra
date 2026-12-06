from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from backend.app.agents.workflow import PriorTurn
from backend.app.db.models import Artifact, Message

MAX_HISTORY_TURNS = 6
MAX_REQUEST_CHARS = 900
MAX_REPLY_CHARS = 350


def load_history(database: Session, session_id: str, source_id: str) -> list[PriorTurn]:
    """Read recent successful turns for the active source in chronological order."""
    user = aliased(Message)
    prior_request = (
        select(user.content)
        .where(user.session_id == session_id, user.role == "user", user.id < Message.id)
        .order_by(user.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = database.execute(
        select(prior_request, Message.content, Artifact.version)
        .join(Artifact, Artifact.id == Message.artifact_id)
        .where(
            Message.session_id == session_id, Message.role == "assistant",
            Artifact.session_id == session_id, Artifact.source_file_id == source_id,
        )
        .order_by(Message.id.desc())
        .limit(MAX_HISTORY_TURNS)
    ).all()
    return [
        {"request": request[:MAX_REQUEST_CHARS], "reply": reply[:MAX_REPLY_CHARS], "version": version}
        for request, reply, version in reversed(rows) if request is not None
    ]
