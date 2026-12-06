from fastapi import FastAPI

from backend.app.config import Settings

app = FastAPI(title="DOCX editing POC")
app.state.settings = Settings()


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API is running."""
    return {"status": "ok"}
