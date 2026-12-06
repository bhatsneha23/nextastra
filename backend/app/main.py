from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from backend.app.agents.llm import LLMClient, create_llm
from backend.app.api.routes import router
from backend.app.api.storage import FileStorage
from backend.app.config import Settings
from backend.app.db.database import make_engine
from backend.app.db.models import Base
from backend.app.rag.research import create_research


def create_app(settings: Settings | None = None, *, llm: LLMClient | None = None) -> FastAPI:
    """Build the DOCX API with configured providers or the fake defaults."""
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """Create database tables and initialize local storage on API startup."""
        engine = make_engine(config.database_url)
        try:
            Base.metadata.create_all(engine)
            application.state.session_factory = sessionmaker(engine, expire_on_commit=False)
            application.state.storage = FileStorage(config.storage_dir)
            application.state.llm = llm if llm is not None else create_llm(config)
            application.state.research = create_research(config)
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="DOCX editing POC", lifespan=lifespan)
    application.state.settings = config
    application.add_api_route("/health", health, methods=["GET"])
    application.include_router(router)
    return application


def health() -> dict[str, str]:
    """Report that the API is running."""
    return {"status": "ok"}


app = create_app()
