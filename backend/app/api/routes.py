import logging
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File as UploadField, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.agents.workflow import build_workflow
from backend.app.analyzers.docx import load_docx
from backend.app.analyzers.pptx import (
    InvalidPptxError, PptxTooLargeError, analyze_pptx, apply_pptx_command,
)
from backend.app.api.history import load_history
from backend.app.api.schemas import (
    CitationInfo, MessageInfo, MessageRequest, MessageResult, ParagraphReference, PptxAnalysisInfo,
    SessionDetails, SessionInfo, UploadInfo,
)
from backend.app.api.security import ensure_owner, owner_digest
from backend.app.api.session_llm import SessionLLM
from backend.app.api.storage import (
    DOCX_MEDIA_TYPE, UploadError, UploadKind, UploadTooLargeError, validate_pptx_filename,
)
from backend.app.db.models import Artifact, ChatSession, Citation, File, Message, SessionOwner, new_id
from backend.app.handlers.base import InvalidDocxError
from backend.app.schemas.blueprint import ParagraphElement

router = APIRouter()
logger = logging.getLogger(__name__)


def _database(request: Request) -> Iterator[Session]:
    """Open a database session for the lifetime of an API request."""
    with request.app.state.session_factory() as database:
        yield database


Database = Annotated[Session, Depends(_database)]


Owner = Annotated[str | None, Depends(owner_digest)]


def _session(database: Session, session_id: str, owner: str | None) -> ChatSession:
    """Look up a conversation or return a readable 404."""
    session = database.scalar(
        select(ChatSession).join(SessionOwner).where(
            ChatSession.id == session_id, SessionOwner.credential_hash == owner,
        )
    ) if owner else None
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
def create_session(database: Database, request: Request, response: Response) -> ChatSession:
    """Start a new document conversation."""
    session = ChatSession(id=new_id())
    database.add(session)
    database.flush()
    database.add(SessionOwner(session_id=session.id, credential_hash=ensure_owner(request, response)))
    database.commit()
    return session


@router.get("/sessions", response_model=list[SessionInfo])
def list_sessions(database: Database, owner: Owner) -> list[ChatSession]:
    """Return conversations ordered by their creation time."""
    if owner is None:
        return []
    return list(database.scalars(
        select(ChatSession).join(SessionOwner).where(SessionOwner.credential_hash == owner)
        .order_by(ChatSession.created_at, ChatSession.id)
    ))


def _latest_document(database: Session, session_id: str) -> File | None:
    """Find the most recent uploaded source for the conversation."""
    return database.scalar(
        select(File).where(File.session_id == session_id, File.kind == "docx")
        .order_by(File.uploaded_at.desc(), File.id.desc()).limit(1)
    )


@router.get("/sessions/{session_id}", response_model=SessionDetails)
def get_session(session_id: str, request: Request, database: Database, owner: Owner) -> SessionDetails:
    """Return the session's active document and available images."""
    session = _session(database, session_id, owner)
    document = _latest_document(database, session_id)
    latest = database.scalar(
        select(Artifact).where(
            Artifact.session_id == session_id, Artifact.source_file_id == document.id,
        ).order_by(Artifact.version.desc()).limit(1)
    ) if document is not None else None
    images = database.scalars(select(File).where(
        File.session_id == session_id, File.kind == "image",
    ).order_by(File.uploaded_at, File.id))
    paragraphs: list[ParagraphReference] = []
    if document is not None:
        storage = request.app.state.storage
        source = (
            _stored_path(storage.artifacts, latest.stored_name)
            if latest is not None
            else _stored_path(storage.files, document.stored_name)
        )
        try:
            _, blueprint, _ = load_docx(source)
        except (InvalidDocxError, OSError) as exc:
            raise HTTPException(422, "Could not inspect the current DOCX") from exc
        paragraph_elements = [
            element for element in blueprint.elements if isinstance(element, ParagraphElement)
        ]
        paragraphs = [
            ParagraphReference(
                id=element.id, text_preview=element.text[:180], text_length=len(element.text),
                truncated=len(element.text) > 180,
            )
            for element in paragraph_elements
        ]
    return SessionDetails(
        active_version=latest.version if latest is not None else None,
        id=session.id, created_at=session.created_at,
        document=UploadInfo(file_id=document.id, filename=document.original_name, kind="docx") if document else None,
        images=[UploadInfo(file_id=item.id, filename=item.original_name, kind="image") for item in images],
        paragraphs=paragraphs,
    )


@router.get("/sessions/{session_id}/messages", response_model=list[MessageInfo])
def list_messages(session_id: str, database: Database, owner: Owner) -> list[MessageInfo]:
    """Recover conversation history with version numbers and citation sources."""
    _session(database, session_id, owner)
    messages = database.execute(
        select(Message, Artifact.version)
        .outerjoin(Artifact, (Artifact.id == Message.artifact_id) & (Artifact.session_id == session_id))
        .where(Message.session_id == session_id).order_by(Message.id)
    ).all()
    citations: dict[str, list[CitationInfo]] = {}
    for item in database.scalars(
        select(Citation).join(Artifact).where(Artifact.session_id == session_id).order_by(Citation.id)
    ):
        citations.setdefault(item.artifact_id, []).append(CitationInfo.model_validate(item, from_attributes=True))
    return [
        MessageInfo(
            id=message.id, role=message.role, content=message.content, created_at=message.created_at,
            artifact_id=message.artifact_id, version=version, citations=citations.get(message.artifact_id, []),
        )
        for message, version in messages
    ]


@router.post("/sessions/{session_id}/upload", response_model=UploadInfo, status_code=201)
def upload_file(
    session_id: str, request: Request, database: Database, owner: Owner,
    file: Annotated[UploadFile, UploadField()],
    kind: Annotated[UploadKind, Form()] = "docx",
) -> UploadInfo:
    """Validate a document or an explicitly marked image before accepting it."""
    session = _session(database, session_id, owner)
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
        # File storage and the database cannot share a transaction; remove the orphaned upload.
        path.unlink(missing_ok=True)
        raise
    return UploadInfo(file_id=record.id, filename=filename, kind=kind)


@router.post(
    "/sessions/{session_id}/pptx/upload",
    response_model=PptxAnalysisInfo,
    status_code=201,
)
def upload_and_analyze_pptx(
    session_id: str, request: Request, database: Database, owner: Owner,
    file: Annotated[UploadFile, UploadField()],
) -> PptxAnalysisInfo:
    """Analyze slide titles and shape text for a session-scoped PPTX upload."""
    _session(database, session_id, owner)
    filename = file.filename or ""
    try:
        validate_pptx_filename(filename)
        data = file.file.read(request.app.state.settings.max_upload_bytes + 1)
        analysis = analyze_pptx(data, max_upload_bytes=request.app.state.settings.max_upload_bytes)
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    except PptxTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except InvalidPptxError as exc:
        raise HTTPException(400, str(exc)) from exc
    return PptxAnalysisInfo(filename=filename, **analysis)


@router.post("/sessions/{session_id}/pptx/edit")
def edit_pptx(
    session_id: str, request: Request, database: Database, owner: Owner,
    file: Annotated[UploadFile, UploadField()],
    instruction: Annotated[str, Form()],
) -> StreamingResponse:
    """Apply one explicit local edit and return a downloadable PPTX copy."""
    _session(database, session_id, owner)
    filename = file.filename or ""
    try:
        validate_pptx_filename(filename)
        data = file.file.read(request.app.state.settings.max_upload_bytes + 1)
        edited = apply_pptx_command(
            data, instruction, max_upload_bytes=request.app.state.settings.max_upload_bytes,
        )
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    except PptxTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    except InvalidPptxError as exc:
        raise HTTPException(400, str(exc)) from exc
    return StreamingResponse(
        BytesIO(edited),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": 'attachment; filename="edited.pptx"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/sessions/{session_id}/messages", response_model=MessageResult)
def send_message(
    session_id: str, body: MessageRequest, request: Request, response: Response, database: Database, owner: Owner,
) -> MessageResult:
    """Run a turn against the current document and persist a separate artifact."""
    session = _session(database, session_id, owner)
    storage = request.app.state.storage
    upload = _latest_document(database, session_id)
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
    history = load_history(database, session_id, source_id)
    prior_citations = [
        CitationInfo.model_validate(item, from_attributes=True).model_dump(exclude_none=True)
        for item in database.scalars(select(Citation).where(Citation.artifact_id == latest.id).order_by(Citation.id))
    ] if latest is not None and latest.source_file_id == source_id else []
    database.rollback()

    artifact_id = new_id()
    output = storage.artifacts / f"{artifact_id}.docx"
    client = SessionLLM(request.app.state.llm, images)
    result = build_workflow(client, request.app.state.research).invoke({
        "file_path": source, "source_filename": filename, "output_path": output,
        "user_request": body.content, "history": history, "image_refs": list(images),
        "prior_citations": prior_citations,
    })
    errors = result["errors"]
    formatted = [] if errors else result.get("formatted_element_ids", [])
    citations = [] if errors else [CitationInfo.model_validate(item) for item in result.get("citations", [])]
    if errors:
        reply = "The edit could not be completed. " + " ".join(errors)
        response.status_code = 422
        logger.info("Edit rejected after %s planning retries", result.get("retry_count", 0))
    elif result["edit_plan"].actions:
        reply = f"Saved the edited document as version {version}."
        if formatted:
            reply += " Text formatting changed in: " + ", ".join(formatted) + "."
        elif any(action.action == "set_text_format" for action in result["edit_plan"].actions):
            reply += " No direct text formatting needed to change."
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
        version=None if errors else version, citations=citations, errors=errors, formatted_element_ids=formatted,
    )


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: str, request: Request, database: Database, owner: Owner) -> FileResponse:
    """Download an immutable DOCX version by its artifact ID."""
    artifact = database.scalar(
        select(Artifact).join(SessionOwner, SessionOwner.session_id == Artifact.session_id).where(
            Artifact.id == artifact_id, SessionOwner.credential_hash == owner,
        )
    ) if owner else None
    if artifact is None:
        raise HTTPException(404, "Artifact not found")
    path = _stored_path(request.app.state.storage.artifacts, artifact.stored_name)
    return FileResponse(
        path, media_type=DOCX_MEDIA_TYPE, filename=f"document-v{artifact.version}.docx",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
