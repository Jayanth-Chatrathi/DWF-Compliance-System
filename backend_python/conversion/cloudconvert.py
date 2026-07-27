"""CloudConvert client: DWG/DWF -> DXF (+ sidecar raster images), with input-hash caching.

Why this exists
---------------
The compliance flow ingests AutoCAD drawings but every downstream stage operates on DXF
(ezdxf) and on the raster certificates that CloudConvert emits as sidecar files. This module
is the single ingestion boundary: give it a `.dwg`/`.dwf`, get back a vector `.dxf` plus the
raster images that the drawing's IMAGE entities reference (the Sharjah planning/plot
certificates, in the sample).

Determinism & cost
-------------------
CloudConvert is an external, metered service (1 credit per convert). To keep the flow
deterministic *and* cheap, outputs are cached by SHA-256 of the input bytes + target format:
the same drawing is converted exactly once, and every later run reads the cached artifacts.
Delete the cache dir to force a re-convert.

Auth
----
API key resolution order: `CLOUDCONVERT_API_KEY` env var, then the file named by
`CLOUDCONVERT_API_KEY_FILE`, then a local `.env`/`cloudconvertapi.txt`. The key needs the
`task.read` + `task.write` scopes (see flow/README.md).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import requests

LOGGER = logging.getLogger(__name__)

API_BASE = "https://api.cloudconvert.com/v2"
_POLL_INTERVAL_S = 2.0
_POLL_TIMEOUT_S = 300.0

# Magic-byte signatures used to tell the vector DXF from the raster sidecars.
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_BMP_MAGIC = b"BM"
_TIFF_MAGICS = (b"II*\x00", b"MM\x00*")


class CloudConvertError(RuntimeError):
    """Raised for auth failures, job errors, or timeouts."""


@dataclass
class ConversionResult:
    """Outcome of one conversion: the vector DXF plus any raster sidecars."""

    input_path: Path
    input_sha256: str
    output_format: str
    dxf: Optional[Path]
    rasters: List[Path] = field(default_factory=list)
    all_files: List[Path] = field(default_factory=list)
    from_cache: bool = False

    def to_dict(self) -> Dict[str, object]:
        return {
            "input_path": str(self.input_path),
            "input_sha256": self.input_sha256,
            "output_format": self.output_format,
            "dxf": str(self.dxf) if self.dxf else None,
            "rasters": [str(p) for p in self.rasters],
            "all_files": [str(p) for p in self.all_files],
            "from_cache": self.from_cache,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_outputs(files: List[Path]) -> ConversionResult | None:
    """Split converted files into (vector dxf, raster sidecars) by content sniffing.

    CloudConvert names every output `input-N.dxf` regardless of real type, so extension is
    unreliable; we sniff magic bytes. The one true ASCII/binary DXF becomes `.dxf`, the rest
    (PNG/BMP/TIFF) are raster certificates.
    """
    dxf: Optional[Path] = None
    rasters: List[Path] = []
    for f in files:
        with open(f, "rb") as fh:
            head = fh.read(64)
        if head.startswith(_PNG_MAGIC) or head.startswith(_BMP_MAGIC) or head.startswith(_TIFF_MAGICS):
            rasters.append(f)
        elif b"SECTION" in head[:32] or head.startswith(b"AutoCAD Binary DXF"):
            dxf = f
        else:
            # Unknown signature: first unknown becomes the DXF, extras are treated as rasters.
            if dxf is None:
                dxf = f
            else:
                rasters.append(f)
    if dxf is None and not rasters:
        return None
    return ConversionResult(
        input_path=Path(),
        input_sha256="",
        output_format="",
        dxf=dxf,
        rasters=sorted(rasters),
        all_files=sorted(files),
    )


class CloudConvertClient:
    """Thin CloudConvert v2 job runner with local, content-addressed caching."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_base: str = API_BASE,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.api_key = (api_key or self._resolve_key()).strip()
        self.session = session or requests.Session()

    # ------------------------------------------------------------------ auth
    @staticmethod
    def _resolve_key() -> str:
        key = os.environ.get("CLOUDCONVERT_API_KEY")
        if key:
            return key
        candidates = [os.environ.get("CLOUDCONVERT_API_KEY_FILE")]
        candidates += [
            os.path.join(os.getcwd(), "cloudconvertapi.txt"),
            os.path.expanduser(r"~/OneDrive/Documents/cloudconvertapi.txt"),
        ]
        for c in candidates:
            if c and Path(c).exists():
                return Path(c).read_text(encoding="utf-8").strip()
        raise CloudConvertError(
            "No CloudConvert API key. Set CLOUDCONVERT_API_KEY, CLOUDCONVERT_API_KEY_FILE, "
            "or place cloudconvertapi.txt in the working directory."
        )

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    # --------------------------------------------------------------- caching
    @staticmethod
    def _cache_key(input_sha: str, output_format: str) -> str:
        return f"{input_sha[:16]}.{output_format}"

    def _load_cached(self, cache_dir: Path, input_path: Path, input_sha: str, fmt: str) -> Optional[ConversionResult]:
        slot = cache_dir / self._cache_key(input_sha, fmt)
        manifest = slot / "manifest.json"
        if not manifest.exists():
            return None
        data = json.loads(manifest.read_text(encoding="utf-8"))
        files = [slot / name for name in data.get("files", [])]
        if not all(f.exists() for f in files):
            return None
        res = classify_outputs(files) or ConversionResult(input_path, input_sha, fmt, None)
        res.input_path, res.input_sha256, res.output_format, res.from_cache = input_path, input_sha, fmt, True
        LOGGER.info("CloudConvert cache hit for %s (%s)", input_path.name, self._cache_key(input_sha, fmt))
        return res

    def _store_cache(self, cache_dir: Path, input_sha: str, fmt: str, files: List[Path]) -> List[Path]:
        slot = cache_dir / self._cache_key(input_sha, fmt)
        slot.mkdir(parents=True, exist_ok=True)
        stored: List[Path] = []
        for f in files:
            dest = slot / f.name
            if f.resolve() != dest.resolve():
                dest.write_bytes(f.read_bytes())
            stored.append(dest)
        (slot / "manifest.json").write_text(
            json.dumps({"input_sha256": input_sha, "format": fmt, "files": [p.name for p in stored]}, indent=2),
            encoding="utf-8",
        )
        return stored

    # -------------------------------------------------------------- convert
    def convert(
        self,
        input_path: os.PathLike | str,
        output_format: str = "dxf",
        cache_dir: os.PathLike | str | None = None,
        input_format: Optional[str] = None,
    ) -> ConversionResult:
        """Convert `input_path` to `output_format`, returning vector + raster outputs.

        Results are cached under `cache_dir` (default: <input dir>/.cc_cache) keyed by the
        input's SHA-256, so repeated calls do not re-spend credits.
        """
        input_path = Path(input_path)
        if not input_path.exists():
            raise CloudConvertError(f"Input not found: {input_path}")
        input_format = input_format or input_path.suffix.lstrip(".").lower()
        input_sha = _sha256_file(input_path)
        cache_dir = Path(cache_dir) if cache_dir else input_path.parent / ".cc_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        cached = self._load_cached(cache_dir, input_path, input_sha, output_format)
        if cached is not None:
            return cached

        LOGGER.info("Converting %s -> %s via CloudConvert (cache miss)", input_path.name, output_format)
        files = self._run_job(input_path, input_format, output_format, cache_dir / "_tmp")
        stored = self._store_cache(cache_dir, input_sha, output_format, files)

        res = classify_outputs(stored) or ConversionResult(input_path, input_sha, output_format, None)
        res.input_path, res.input_sha256, res.output_format = input_path, input_sha, output_format
        res.all_files = stored
        if res.dxf is None and output_format == "dxf":
            raise CloudConvertError("Conversion produced no DXF output.")
        return res

    def _api(self, method: str, path: str, json_body: Optional[dict] = None) -> dict:
        resp = self.session.request(method, f"{self.api_base}{path}", headers=self._headers(), json=json_body, timeout=60)
        if resp.status_code >= 400:
            raise CloudConvertError(f"{method} {path} -> {resp.status_code}: {resp.text[:400]}")
        return resp.json()

    def _run_job(self, input_path: Path, input_format: str, output_format: str, tmp_dir: Path) -> List[Path]:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        job = self._api("POST", "/jobs", {
            "tasks": {
                "up": {"operation": "import/upload"},
                "conv": {
                    "operation": "convert",
                    "input": "up",
                    "input_format": input_format,
                    "output_format": output_format,
                    "engine": "cadconverter",
                },
                "exp": {"operation": "export/url", "input": "conv"},
            }
        })["data"]
        job_id = job["id"]

        upload = next(t for t in job["tasks"] if t["name"] == "up")
        form = upload["result"]["form"]
        with open(input_path, "rb") as fh:
            r = self.session.post(form["url"], data=form["parameters"], files={"file": (input_path.name, fh)}, timeout=180)
        if r.status_code >= 400:
            raise CloudConvertError(f"Upload failed: {r.status_code} {r.text[:300]}")

        deadline = time.time() + _POLL_TIMEOUT_S
        while time.time() < deadline:
            time.sleep(_POLL_INTERVAL_S)
            data = self._api("GET", f"/jobs/{job_id}?include=tasks")["data"]
            status = data["status"]
            if status == "error":
                msgs = "; ".join(t.get("message", "") for t in data["tasks"] if t["status"] == "error")
                raise CloudConvertError(f"Job failed: {msgs}")
            if status == "finished":
                export = next(t for t in data["tasks"] if t["name"] == "exp")
                return self._download(export["result"]["files"], tmp_dir)
        raise CloudConvertError(f"Job {job_id} timed out after {_POLL_TIMEOUT_S:.0f}s")

    def _download(self, files: List[dict], dest_dir: Path) -> List[Path]:
        out: List[Path] = []
        for f in files:
            dest = dest_dir / f["filename"]
            with self.session.get(f["url"], stream=True, timeout=180) as r:
                r.raise_for_status()
                with open(dest, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
            out.append(dest)
        return out
