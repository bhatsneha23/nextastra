from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File as UploadField, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.agents.workflow import build_workflow
from backend.app.api.schemas import CitationInfo, MessageInfo, MessageRequest, MessageResult, SessionInfo, UploadInfo
from backend.app.api.session_llm import SessionLLM
from backend.app.api.storage import DOCX_MEDIA_TYPE, UploadError, UploadKind, UploadTooLargeError
from backend.app.db.models import Artifact, ChatSession, Citation, File, Message, new_id

router = APIRouter()


def _database(request: Request) -> Iterator[Session]:
    """Open a database session for the lifetime of an API request."""
    with request.app.state.session_factory() as database:
        yield database


Database = Annotated[Session, Depends(_database)]


def _session(database: Session, session_id: str) -> ChatSession:
    """Look up a conversation or return a readable 404."""
    session = database.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session


def _advance_revision(database: Session, session_id: str, revision: int) -> None:
    """Reject save attempts based on an out-of-date session snapshot."""
    result = database.execute(
        update(ChatSession)
        .where(ChatSession.id == session_id, ChatSession.revision == revision)
        .values(revision=revision + 1)
    )
    if result.rowcount != 1:
        raise HTTPException(409, "The session changed while this request ran. Please retry.")


def _stored_path(directory: Path, name: str) -> Path:
    """Resolve a stored name within its dedicated directory."""
    path = (directory / name).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(404, "Stored file not found")
    return path


@router.post("/sessions", response_model=SessionInfo, status_code=201)
def create_session(database: Database) -> ChatSession:
    """Start a new document conversation."""
    session = ChatSession()
    database.add(session)
    database.commit()
    return session


@router.get("/sessions", response_model=list[SessionInfo])
def list_sessions(database: Database) -> list[ChatSession]:
    """Return conversations ordered by their creation time."""
    return list(database.scalars(select(ChatSession).order_by(ChatSession.created_at, ChatSession.id)))


@router.get("/sessions/{session_id}/messages", response_model=list[MessageInfo])
def list_messages(session_id: str, database: Database) -> list[Message]:
    """Recover the conversation in message order."""
    _session(database, session_id)
    return list(database.scalars(
        select(Message).where(Message.session_id == session_id).order_by(Message.id)
    ))


@router.post("/sessions/{session_id}/upload", response_model=UploadInfo, status_code=201)
def upload_file(
    session_id: str, request: Request, database: Database,
    file: Annotated[UploadFile, UploadField()],
    kind: Annotated[UploadKind, Form()] = "docx",
) -> UploadInfo:
    """Validate a document or an explicitly marked image before accepting it."""
    session = _session(database, session_id)
    filename = file.filename or ""
    try:
        path = request.app.state.storage.store(
            file.file, filename, kind, request.app.state.settings.max_upload_bytes,
        )
    except UploadTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    record = File(
        id=new_id(), session_id=session_id, original_name=filename, kind=kind, stored_name=path.name,
    )
    try:
        _advance_revision(database, session_id, session.revision)
        database.add(record)
        database.commit()
    except (SQLAlchemyError, HTTPException):
        database.rollback()
        path.unlink(missing_ok=True)
        raise
    return UploadInfo(file_id=record.id, filename=filename, kind=kind)


@router.post("/sessions/{session_id}/messages", response_model=MessageResult)
def send_message(
    session_id: str, body: MessageRequest, request: Request, response: Response, database: Database,
) -> MessageResult:
    """Run a turn against the current document and persist a separate artifact."""
    session = _session(database, session_id)
    storage = request.app.state.storage
    upload = database.scalar(
        select(File).where(File.session_id == session_id, File.kind == "docx")
        .order_by(File.uploaded_at.desc(), File.id.desc()).limit(1)
    )
    if upload is None:
        raise HTTPException(400, "Upload a DOCX to this session first")
    latest = database.scalar(
        select(Artifact).where(Artifact.session_id == session_id).order_by(Artifact.version.desc()).limit(1)
    )
    if latest is not None and latest.source_file_id == upload.id:
        source = _stored_path(storage.artifacts, latest.stored_name)
    else:
        source = _stored_path(storage.files, upload.stored_name)
    images = {
        item.id: _stored_path(storage.files, item.stored_name)
        for item in database.scalars(select(File).where(File.session_id == session_id, File.kind == "image"))
    }
    revision, source_id, filename = session.revision, upload.id, upload.original_name
    version = latest.version + 1 if latest else 1
    database.rollback()

    artifact_id = new_id()
    output = storage.artifacts / f"{artifact_id}.docx"
    client = SessionLLM(request.app.state.llm, images)
    result = build_workflow(client, request.app.state.research).invoke({
        "file_path": source, "source_filename": filename, "output_path": output,
        "user_request": body.content, "image_refs": list(images),
    })
    errors = result["errors"]
    citations = [] if errors else [CitationInfo.model_validate(item) for item in result.get("citations", [])]
    if errors:
        reply = "The edit could not be completed. " + " ".join(errors)
        response.status_code = 422
    elif result["edit_plan"].actions:
        reply = f"Saved the edited document as version {version}."
    else:
        reply = f"No changes were proposed. Saved a copy as version {version}."

    try:
        _advance_revision(database, session_id, revision)
        if not errors:
            database.add(Artifact(
                id=artifact_id, session_id=session_id, source_file_id=source_id,
                stored_name=output.name, version=version,
            ))
            database.flush()
            database.add_all([
                Citation(artifact_id=artifact_id, **item.model_dump()) for item in citations
            ])
        database.add(Message(session_id=session_id, role="user", content=body.content))
        database.add(Message(
            session_id=session_id, role="assistant", content=reply,
            artifact_id=None if errors else artifact_id,
        ))
        database.commit()
    except (SQLAlchemyError, HTTPException):
        database.rollback()
        output.unlink(missing_ok=True)
        raise

    return MessageResult(
        reply=reply, artifact_id=None if errors else artifact_id,
        version=None if errors else version, citations=citations, errors=errors,
    )


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: str, request: Request, database: Database) -> FileResponse:
    """Download an immutable DOCX version by its artifact ID."""
    artifact = database.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "Artifact not found")
    path = _stored_path(request.app.state.storage.artifacts, artifact.stored_name)
    return FileResponse(path, media_type=DOCX_MEDIA_TYPE, filename=f"document-v{artifact.version}.docx")
