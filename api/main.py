from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .routes import router  # also puts backend_python/ on sys.path

from envvars import getenv, load_dotenv

# Shared with the CLI entry points (run_flow.py, process_dwg.py) -- this used to be a private
# copy here, so only the API ever read .env and a CLI run silently ran unlicensed. See
# envvars.load_dotenv.
load_dotenv(Path(__file__).resolve().parents[1])

app = FastAPI(title="DWG Compliance Extraction API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

_FAQ_PATH = Path(__file__).resolve().parents[1] / "static" / "faq.html"


@app.get("/faq", include_in_schema=False)
def faq_page() -> FileResponse:
    return FileResponse(_FAQ_PATH)
