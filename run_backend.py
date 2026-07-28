"""Install/update dependencies, then launch the FastAPI backend.

Usage:
    python run_backend.py [--no-install] [uvicorn args...]

Run from the repo root. Any extra args are passed through to uvicorn.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "requirements.txt"
FAQ_SERVER = ROOT / "scripts" / "faq_server.py"


def install_dependencies():
    print(f"Installing/updating dependencies from {REQUIREMENTS} ...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)],
        check=True,
    )


def main():
    args = sys.argv[1:]
    if "--no-install" in args:
        args.remove("--no-install")
    else:
        install_dependencies()

    uvicorn_args = args or ["--host", "0.0.0.0", "--port", "8000", "--reload"]
    cmd = [sys.executable, "-m", "uvicorn", "api.main:app", *uvicorn_args]

    print(f"Starting FAQ page: {sys.executable} {FAQ_SERVER}")
    faq_process = subprocess.Popen([sys.executable, str(FAQ_SERVER)], cwd=str(ROOT))
    try:
        print(f"Starting backend: {' '.join(cmd)}")
        subprocess.run(cmd, check=True, cwd=str(ROOT))
    finally:
        faq_process.terminate()


if __name__ == "__main__":
    main()
