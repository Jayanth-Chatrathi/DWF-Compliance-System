"""Thin HTTP wrapper around a llama-server OpenAI-compatible API.

llama-server (from llama.cpp) serves Qwen2.5-VL-3B-Instruct-GGUF with:

    llama-server --model qwen2.5-vl-3b-instruct-q4_k_m.gguf \\
                 --host 127.0.0.1 --port 8080 \\
                 --ctx-size 8192 --no-gpu

This client sends image+text chat completions to that server.
No GPU, no transformers, no Hugging Face — pure HTTP.

Environment variables (read from .env):
    VLM_BASE_URL   default: http://127.0.0.1:8080
    VLM_MODEL      default: qwen2.5-vl   (llama-server ignores this but it
                   keeps the payload consistent with the OpenAI spec)
    VLM_TIMEOUT    default: 120  (seconds; CPU inference is slow)
"""
from __future__ import annotations

import base64
import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

LOGGER = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "http://127.0.0.1:8080"
_DEFAULT_MODEL = "qwen2.5-vl"
_DEFAULT_TIMEOUT = 120


class VLMUnavailableError(RuntimeError):
    """Raised when the VLM server cannot be reached or returns an error."""


class VLMClient:
    """Send image + text prompts to a running llama-server instance.

    Parameters
    ----------
    base_url:
        Root URL of the llama-server (no trailing slash).
    model:
        Model name forwarded in the OpenAI-style payload (llama-server
        ignores the value but including it keeps payloads spec-compliant).
    timeout:
        HTTP request timeout in seconds.  CPU inference for a 1536×1536
        image tile typically takes 20–90 s on a modern laptop.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("VLM_BASE_URL") or _DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("VLM_MODEL") or _DEFAULT_MODEL
        try:
            self.timeout = int(timeout or os.environ.get("VLM_TIMEOUT") or _DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            self.timeout = _DEFAULT_TIMEOUT

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Return True if the server responds to a health-check ping."""
        try:
            req = urllib.request.Request(
                f"{self.base_url}/health",
                headers={"Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status == 200
        except Exception:
            return False

    def query_image(self, image_path: Path, prompt: str) -> str:
        """Send *image_path* and *prompt* to the VLM; return the text reply.

        Parameters
        ----------
        image_path:
            Path to a PNG/JPEG image file on disk.
        prompt:
            Text instruction sent alongside the image.

        Returns
        -------
        str
            The model's text response.

        Raises
        ------
        VLMUnavailableError
            If the server is unreachable or returns a non-200 status.
        FileNotFoundError
            If *image_path* does not exist.
        """
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        b64_image = self._encode_image(image_path)
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{b64_image}"},
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "max_tokens": 2048,
            "temperature": 0.0,  # deterministic — we parse the output as JSON
        }

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise VLMUnavailableError(
                f"llama-server returned HTTP {exc.code}: {exc.reason}"
            ) from exc
        except OSError as exc:
            raise VLMUnavailableError(
                f"Cannot connect to VLM server at {self.base_url}: {exc}"
            ) from exc

        try:
            data = json.loads(raw)
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            raise VLMUnavailableError(
                f"Unexpected response from llama-server: {exc}\nRaw: {raw[:500]}"
            ) from exc

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _encode_image(image_path: Path) -> str:
        with open(image_path, "rb") as fh:
            return base64.b64encode(fh.read()).decode("ascii")
