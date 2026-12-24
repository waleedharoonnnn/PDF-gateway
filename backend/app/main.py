from fastapi import FastAPI

from scanner import __version__

app = FastAPI(title="PDF Gateway", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
