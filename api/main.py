from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .routes import router  # also puts backend_python/ on sys.path

from envvars import getenv


def _load_dotenv() -> None:
    root_dir = Path(__file__).resolve().parents[1]
    env_path = root_dir / ".env"
    if not env_path.exists():
        return

    override_existing = (getenv("DWG_DOTENV_OVERRIDE", "1") or "1").strip().lower() not in {"0", "false", "no"}

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and (override_existing or key not in os.environ):
            os.environ[key] = value


_load_dotenv()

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
