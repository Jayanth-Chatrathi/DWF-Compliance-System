from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from json import JSONDecodeError
from json import JSONDecoder
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

ROOT_DIR = Path(__file__).resolve().parents[1]
CORE_BACKEND_DIR = ROOT_DIR / "backend_python"
if str(CORE_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_BACKEND_DIR))

from envvars import getenv
from floors import FLOOR_ARTIFACTS, FLOORS_DIRNAME, INDEX_FILENAME
from process_dwg import process_dwg as run_full_pipeline
from query.engine import CADQueryEngine

from fastapi import Depends

from .auth import get_current_user
from .org import get_current_org
from . import db

from .models import (
    ChatHistoryResponse,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ChatSource,
    EventLogResponse,
    ProcessResponse,
    QueryRequest,
    QueryResponse,
    RAGStatusResponse,
    ResultsResponse,
    StatusResponse,
    UpdateJobTitleRequest,
    UpdateJobTitleResponse,
    UploadResponse,
)

JOBS_DIR = ROOT_DIR / "data" / "jobs"
DEFAULT_DOMAIN_PROFILE = getenv("DWG_DOMAIN_PROFILE", "building")

# Aspose.CAD's DWG parser is native (non-Python) code: feeding it a file that
# isn't structurally a DWG (garbage bytes, a truncated/corrupt file, a
# renamed non-DWG file) has been observed to crash with a Windows access
# violation deep inside the native library rather than raising a catchable
# Python exception - that crash can take down the whole backend process,
# not just the one job. This header check runs before anything is handed to
# Aspose, so a malformed upload is rejected here with a normal 400 instead
# of ever reaching the parser. It is deliberately cheap (a handful of bytes,
# no real parsing) - it's a first line of defense against garbage input, not
# a guarantee that every byte after the header is well-formed.
_DWG_SENTINEL_SIZE = 6
_DWG_MIN_FILE_SIZE = 256
# One sentinel per DWG release from AutoCAD R10 (1988) onward, per the
# published DWG format spec. Older pre-R10 sentinels (MC0.0, AC1.xx,
# AC1001-AC1004) are omitted: they're of variable length and vanishingly
# unlikely to show up as a real upload here.
_DWG_SENTINELS = {
    b"AC1006",  # R10
    b"AC1009",  # R11/R12
    b"AC1012",  # R13
    b"AC1014",  # R14
    b"AC1015",  # 2000
    b"AC1018",  # 2004
    b"AC1021",  # 2007
    b"AC1024",  # 2010
    b"AC1027",  # 2013
    b"AC1032",  # 2018
}


def _looks_like_dwg(header: bytes) -> bool:
    return len(header) >= _DWG_SENTINEL_SIZE and header[:_DWG_SENTINEL_SIZE] in _DWG_SENTINELS

# data/jobs/{job_id}/ is temporary scratch space: raw pipeline artifacts (can
# reach multiple GB) are downloaded by the user, then swept once durable data
# (compliance_report -> Postgres, chunks -> Weaviate) has been captured
# elsewhere. Only runs when Postgres persistence is configured - without it,
# the filesystem is the only record of a job, so nothing is ever swept.
_JOB_TTL_HOURS = float(getenv("DWG_JOB_TTL_HOURS", "24"))
# Safety-net TTL for jobs that never got a rag_status.json at all (e.g.
# uploaded before RAG ingestion existed, or the job failed before reaching
# that stage) - don't hold scratch space forever just because RAG never ran.
_JOB_TTL_NO_RAG_HOURS = _JOB_TTL_HOURS * 3

router = APIRouter()
_status_lock = threading.Lock()


def _job_dir(job_id: str) -> Path:
    return JOBS_DIR / job_id


def _job_meta_path(job_id: str) -> Path:
    return _job_dir(job_id) / "job_meta.json"


def _default_title(filename: str) -> str:
    """Auto-filled run title: the uploaded filename minus its .dwg extension.
    Matches the backfill used for pre-existing rows in
    db/migrations/0004_add_job_title.sql, so old and new jobs are consistent."""
    if filename.lower().endswith(".dwg"):
        return filename[: -len(".dwg")]
    return filename


def _rag_status_path(job_id: str) -> Path:
    return _job_dir(job_id) / "rag_status.json"


def _update_rag_status(job_id: str, status: str, chunk_count: int = 0, error: str | None = None) -> None:
    payload: Dict[str, Any] = {"status": status, "chunk_count": chunk_count}
    if error:
        payload["error"] = error
    _write_json(_rag_status_path(job_id), payload)


def _rag_chunk_count(job_id: str) -> int:
    """Chunk count straight from Weaviate -- the durable store the TTL sweep is documented
    above to leave alone, unlike rag_status.json, which lives in data/jobs/{job_id}/ and is
    swept along with everything else there.

    Opens its own client connection -- fine for a single lookup (e.g. one job's /rag/status
    poll), but each connect_to_weaviate_cloud() call is a full handshake+auth round trip, so
    never call this in a loop over many jobs. Use _bulk_rag_ready_job_ids for that (see
    list_jobs), which shares one connection across all of them."""
    try:
        from rag.store import WeaviateStore, get_client

        with get_client() as client:
            return WeaviateStore(job_id).count(client)
    except Exception:  # noqa: BLE001 - Weaviate unreachable/unconfigured must not break status checks
        return 0


def _rag_status_from_file(job_id: str) -> Dict[str, Any] | None:
    """Fast local read only -- None means rag_status.json is missing (TTL-swept scratch dir,
    or ingestion never ran), in which case the caller needs a live Weaviate check instead."""
    path = _rag_status_path(job_id)
    if not path.exists():
        return None
    return _read_json(path)


def _bulk_rag_ready_job_ids(job_ids: list[str]) -> set[str]:
    """Live Weaviate check for jobs whose rag_status.json was swept, sharing a single client
    connection across all of them instead of opening one per job. Listing pages (Documents,
    Chat sidebar) used to call the per-job _rag_chunk_count for every older job whose scratch
    dir had aged out -- each one a fresh connect_to_weaviate_cloud() handshake -- which is what
    made those lists take "forever" to load once a project accumulated more than a couple of
    old runs. Also persists any "ready" result back to rag_status.json so the *next* request
    (for this job, from either this endpoint or /rag/status) hits the fast local-file path and
    never touches Weaviate again for it."""
    if not job_ids:
        return set()
    ready: set[str] = set()
    try:
        from rag.store import WeaviateStore, get_client

        with get_client() as client:
            for job_id in job_ids:
                try:
                    count = WeaviateStore(job_id).count(client)
                except Exception:  # noqa: BLE001 - one bad job_id shouldn't sink the whole batch
                    continue
                if count > 0:
                    ready.add(job_id)
                    _update_rag_status(job_id, "ready", count)
    except Exception:  # noqa: BLE001 - Weaviate unreachable/unconfigured must not break listing
        pass
    return ready


def _rag_readiness(job_id: str) -> RAGStatusResponse:
    """Prefers the fast local status file; falls back to asking Weaviate directly once a job's
    scratch directory has been TTL-swept. A swept job is not the same thing as an un-ingested
    one -- its chunks still live in Weaviate -- but rag_status.json disappearing along with the
    rest of data/jobs/{job_id}/ used to be read as "never started", so every job past the TTL
    showed "waiting for pipeline" forever even though it had already been indexed and was fully
    queryable."""
    payload = _rag_status_from_file(job_id)
    if payload is not None:
        return RAGStatusResponse(
            job_id=job_id,
            status=payload.get("status", "not_started"),
            chunk_count=int(payload.get("chunk_count") or 0),
            error=payload.get("error"),
        )

    chunk_count = _rag_chunk_count(job_id)
    if chunk_count > 0:
        # Persist the discovery so the next poll (this endpoint is polled every ~1.5s while
        # a chat tab is open) reads the local file instead of re-querying Weaviate every time.
        _update_rag_status(job_id, "ready", chunk_count)
        return RAGStatusResponse(job_id=job_id, status="ready", chunk_count=chunk_count)

    if not _job_dir(job_id).exists():
        raise HTTPException(status_code=404, detail="Job not found")
    return RAGStatusResponse(job_id=job_id, status="not_started")


def _status_path(job_id: str) -> Path:
    return _job_dir(job_id) / "status.json"


def _event_log_path(job_id: str) -> Path:
    return _job_dir(job_id) / "events.json"


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, indent=2)

    # Windows can transiently reject atomic replace when another process holds
    # a read handle. Retry with short backoff, then fall back to direct write.
    for attempt in range(5):
        tmp = path.with_suffix(path.suffix + f".tmp.{uuid.uuid4().hex}")
        try:
            tmp.write_text(content, encoding="utf-8")
            os.replace(str(tmp), str(path))
            return
        except PermissionError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            time.sleep(0.03 * (attempt + 1))

    path.write_text(content, encoding="utf-8")


def _read_json(path: Path) -> Dict[str, Any]:
    # Mirrors the retry in _write_json: Windows can transiently reject a read
    # (PermissionError/sharing violation) while a concurrent writer's
    # os.replace() is in flight on the same path.
    raw = None
    for attempt in range(5):
        try:
            raw = path.read_text(encoding="utf-8")
            break
        except PermissionError:
            time.sleep(0.03 * (attempt + 1))
    if raw is None:
        raw = path.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict):
            return payload
        return {}
    except JSONDecodeError:
        recovered = _recover_last_json_object(raw)
        if recovered is not None:
            # Heal malformed files (e.g., concatenated writes) to avoid repeated failures.
            _write_json(path, recovered)
            return recovered
        raise


def _recover_last_json_object(raw: str) -> Dict[str, Any] | None:
    decoder = JSONDecoder()
    idx = 0
    length = len(raw)
    candidates: list[Dict[str, Any]] = []

    while idx < length:
        while idx < length and raw[idx].isspace():
            idx += 1
        if idx >= length:
            break

        try:
            obj, end = decoder.raw_decode(raw, idx)
            if isinstance(obj, dict):
                candidates.append(obj)
            idx = end
            continue
        except JSONDecodeError:
            next_start = raw.find("{", idx + 1)
            if next_start < 0:
                break
            idx = next_start

    if not candidates:
        return None

    for candidate in reversed(candidates):
        if isinstance(candidate.get("events"), list):
            return candidate
    return candidates[-1]


def _set_status(job_id: str, status: str, progress: int, stage: str, errors: list[str] | None = None) -> None:
    _set_status_internal(job_id, status, progress, stage, errors=errors, log_event=True)


def _set_status_internal(
    job_id: str,
    status: str,
    progress: int,
    stage: str,
    errors: list[str] | None = None,
    log_event: bool = True,
) -> None:
    with _status_lock:
        payload = {
            "job_id": job_id,
            "status": status,
            "progress": progress,
            "stage": stage,
            "errors": errors or [],
        }
        _write_json(_status_path(job_id), payload)

    if log_event:
        level = "error" if status == "failed" else "info"
        message = f"{status.upper()}: {stage} ({progress}%)"
        details: Dict[str, Any] = {}
        if errors:
            details["errors"] = list(errors)
        _append_event(job_id, level=level, message=message, status=status, progress=progress, stage=stage, details=details)


def _append_event(
    job_id: str,
    level: str,
    message: str,
    status: str | None = None,
    progress: int | None = None,
    stage: str | None = None,
    details: Dict[str, Any] | None = None,
) -> None:
    details = details or {}
    path = _event_log_path(job_id)
    with _status_lock:
        if path.exists():
            try:
                payload = _read_json(path)
            except JSONDecodeError:
                payload = {"job_id": job_id, "events": []}
            events = payload.get("events", [])
            if not isinstance(events, list):
                events = []
        else:
            events = []

        seq = len(events) + 1
        events.append(
            {
                "seq": seq,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": level,
                "message": message,
                "status": status,
                "progress": progress,
                "stage": stage,
                "details": details,
            }
        )
        _write_json(path, {"job_id": job_id, "events": events})


def _read_events(job_id: str, since: int = 0, limit: int = 200) -> Dict[str, Any]:
    path = _event_log_path(job_id)
    if not path.exists():
        return {"job_id": job_id, "events": []}

    payload = _read_json(path)
    events = payload.get("events", [])
    if not isinstance(events, list):
        events = []

    filtered = [evt for evt in events if int(evt.get("seq", 0)) > since]
    if limit > 0:
        filtered = filtered[-limit:]
    return {"job_id": job_id, "events": filtered}


# Artifacts too large to safely embed inline in an API response or duplicate
# into extracted_info.json — they can reach hundreds of MB to multiple GB on
# real-world drawings with many block instances. Fetch these individually via
# /results/{job_id}/raw/{artifact} instead.
_LARGE_ARTIFACTS = {"dxf_semantic", "entity_registry", "cad_model", "relation_graph"}


def _collect_extracted_info(job_id: str, job_dir: Path) -> Dict[str, Any]:
    file_map = {
        "dxf_semantic": job_dir / "dxf_semantic.json",
        "entity_registry": job_dir / "entity_registry.json",
        "cad_model": job_dir / "cad_model.json",
        "relation_graph": job_dir / "relation_graph.json",
        "page_semantic": job_dir / "semantic" / "page_semantic.json",
        "building_spatial_model": job_dir / "building_spatial_model.json",
        "building_knowledge_model": job_dir / "building_knowledge_model.json",
        "knowledge_graph": job_dir / "knowledge_graph.json",
        "compliance_report": job_dir / "compliance_report.json",
        "processing_report": job_dir / "processing_report.json",
        "run_manifest": job_dir / "run_manifest.json",
    }

    extracted: Dict[str, Any] = {
        "job_id": job_id,
        "generated_files": {},
        "missing_files": [],
        "data": {},
    }

    for key, path in file_map.items():
        if not path.exists():
            extracted["missing_files"].append(path.name)
            continue
        extracted["generated_files"][key] = {
            "path": str(path),
            "size_bytes": path.stat().st_size,
        }
        # Large artifacts are duplicated on disk already (job_dir/{key}.json) -
        # bundling them again here previously produced multi-GB extracted_info
        # files that could OOM the pipeline process on large drawings.
        if key not in _LARGE_ARTIFACTS:
            extracted["data"][key] = _read_json(path)

    output_path = job_dir / "extracted_info.json"
    _write_json(output_path, extracted)
    return extracted


def _has_ready_results(job_dir: Path) -> bool:
    report_path = job_dir / "processing_report.json"
    semantic_path = job_dir / "dxf_semantic.json"
    cad_model_path = job_dir / "cad_model.json"

    if not (report_path.exists() and semantic_path.exists() and cad_model_path.exists()):
        return False

    try:
        report_payload = _read_json(report_path)
    except JSONDecodeError:
        return False

    conversion_status = str(report_payload.get("conversion_status") or "")
    errors = report_payload.get("errors") or []
    return conversion_status == "completed" and not errors


def _ensure_terminal_status(job_id: str, current: Dict[str, Any]) -> Dict[str, Any]:
    status = str(current.get("status") or "")
    progress = int(current.get("progress") or 0)
    stage = str(current.get("stage") or "")

    if status != "processing" or progress < 100 or stage != "Complete":
        return current

    job_dir = _job_dir(job_id)
    if not _has_ready_results(job_dir):
        return current

    healed = {
        "job_id": job_id,
        "status": "completed",
        "progress": 100,
        "stage": "Complete",
        "errors": [],
    }
    _set_status_internal(job_id, "completed", 100, "Complete", errors=[], log_event=False)
    return healed


def _sweep_expired_jobs() -> None:
    if not db.is_configured() or not JOBS_DIR.exists():
        return

    now = datetime.now(timezone.utc)
    for job_dir in JOBS_DIR.iterdir():
        if not job_dir.is_dir():
            continue
        job_id = job_dir.name

        meta_path = _job_meta_path(job_id)
        if not meta_path.exists():
            continue
        try:
            meta = _read_json(meta_path)
            created_at = datetime.fromisoformat(str(meta.get("created_at")))
        except (JSONDecodeError, ValueError, TypeError):
            continue
        age_hours = (now - created_at).total_seconds() / 3600

        status_path = _status_path(job_id)
        if not status_path.exists():
            continue
        try:
            job_status = _read_json(status_path).get("status")
        except JSONDecodeError:
            continue
        if job_status not in ("completed", "failed"):
            continue  # still in progress - never sweep

        rag_path = _rag_status_path(job_id)
        if rag_path.exists():
            try:
                rag_status = _read_json(rag_path).get("status")
            except JSONDecodeError:
                rag_status = None
            if rag_status not in ("ready", "failed"):
                continue  # RAG ingestion still running - never delete mid-ingest
            if age_hours < _JOB_TTL_HOURS:
                continue
        else:
            if age_hours < _JOB_TTL_NO_RAG_HOURS:
                continue

        shutil.rmtree(job_dir, ignore_errors=True)


def _persist_job_to_db(job_id: str, job_dir: Path, status: str) -> None:
    """Upsert this job's durable record (metadata + compliance_report, if any)
    into Postgres. No-ops when SUPABASE_SERVICE_ROLE_KEY isn't configured, so
    local dev works unchanged without Supabase set up. Safe to call with no
    compliance_report.json present (e.g. skip_compliance=True) - stored as
    null and updated by a later upsert once a report exists."""
    if not db.is_configured():
        return
    meta_path = _job_meta_path(job_id)
    if not meta_path.exists():
        return
    meta = _read_json(meta_path)
    user_id = meta.get("user_id")
    org_id = meta.get("org_id")
    if not user_id or not org_id:
        return

    report_path = job_dir / "compliance_report.json"
    compliance_report = _read_json(report_path) if report_path.exists() else None
    filename = meta.get("filename") or "unknown.dwg"

    db.upsert_job(
        job_id=job_id,
        user_id=user_id,
        org_id=org_id,
        filename=filename,
        title=meta.get("title") or _default_title(filename),
        status=status,
        created_at=meta.get("created_at") or datetime.now(timezone.utc).isoformat(),
        compliance_report=compliance_report,
    )


def _run_compliance_flow(job_id: str, job_dir: Path, input_path: Path) -> None:
    """Generate the municipal compliance report for a finished job.

    `process_dwg` is run with skip_compliance=True (its own engine checks interior egress, a
    different question), so the plot-level planning report comes from the LangGraph flow in
    backend_python/flow/: certificates out of the DWG's embedded OLE objects, read by Gemini,
    evaluated against the design. Both halves go through Aspose.CAD.

    Non-fatal by design. Extraction has already succeeded by this point, and the flow depends on
    things the extraction does not: a Gemini key, network access, and the drawing actually
    embedding its certificates. A failure here downgrades the job to "no report" rather than
    discarding a good extraction -- the same treatment RAG ingestion gets below.

    The flow runs in a `compliance/` subdirectory because both orchestrators write a
    `run_manifest.json`, and the API/Data Viewer expect `process_dwg`'s. Only the two report
    files are copied up into the job directory, where `_persist_job_to_db`,
    `_collect_extracted_info` and `/results/{job_id}/raw/compliance_report` already look for them.

    `process_dwg` has already finished by this point, so its extraction artifacts are on disk in
    `job_dir` -- that is what `extraction_dir` hands the flow. The flow's `measure_site` node
    reads `dxf_semantic.json` from there to back the setback and coverage rules with measured
    plot geometry; if extraction produced nothing usable the flow falls back to the
    annotation-derived values on its own.
    """
    if (getenv("DWG_COMPLIANCE_FLOW", "1") or "1").strip().lower() in {"0", "false", "no"}:
        _append_event(job_id, level="info", message="Compliance flow disabled (DWG_COMPLIANCE_FLOW=0)", stage="Compliance")
        return

    backend = (getenv("DWG_GUIDELINE_BACKEND", "gemini") or "gemini").strip()
    try:
        from flow import run_flow

        _set_status(job_id, "processing", 92, "Generating compliance report")
        _append_event(job_id, level="info", message="Reading municipal certificates from the drawing",
                      stage="Compliance", details={"backend": backend})

        flow_dir = job_dir / "compliance"
        final = run_flow(input_path, job_dir=flow_dir, backend=backend, extraction_dir=job_dir)

        # site_geometry.json only exists when the plot geometry reconciled against the
        # certificate; it is copied up too so the measured setback/coverage figures behind the
        # report's findings are auditable from the Documents page like the report itself.
        # design.json (the unit schedule: per-unit floor + AREA= callout, and their total) is
        # copied up for the same reason and so rag/chunker.py can read it — before this it stayed
        # in the flow's compliance/ subdirectory and was invisible to the chat assistant, which
        # then had no correct number to quote for "total buildup area" / "floor area" questions.
        # rules.json (the municipal certificate itself: permitted use, permitted floors, both
        # setbacks, the parking waiver, the mezzanine restriction, the owner and the numbered
        # conditions verbatim) is copied up for exactly the same reason — it stayed behind here
        # too, so every question about what the *permit* says had no source in the chat index and
        # was answered from compliance verdicts, which carry a rule's outcome but not its text.
        for name in ("compliance_report.json", "compliance_report.pdf", "site_geometry.json",
                     "design.json", "rules.json"):
            src = flow_dir / name
            if src.exists():
                shutil.copyfile(src, job_dir / name)

        summary = dict(getattr(final.get("report"), "summary", {}) or {})
        _append_event(
            job_id, level="info",
            message=f"Compliance report generated: {summary.get('verdict', 'unknown')}",
            stage="Compliance", details=summary,
        )
    except Exception as exc:  # noqa: BLE001
        _append_event(
            job_id, level="warning",
            message=f"Compliance report not generated (extraction still succeeded): {exc}",
            stage="Compliance",
        )


def _build_floor_artifacts(job_id: str, job_dir: Path) -> None:
    """Slice the finished artifacts into one directory per drawn storey.

    Runs after the compliance flow because that is what produces `site_geometry.json`, and the
    storey plans are found there -- as the plot-boundary copies the flow reconciles against the
    municipal certificate. Without it there is nothing to slice by, which the index records as a
    reason rather than an error.

    Non-fatal, like the compliance flow and RAG ingestion above it: this is a debugging view of
    an extraction that has already succeeded, so a failure here must not discard the run.
    """
    try:
        from floors import build_floor_artifacts

        index = build_floor_artifacts(job_dir, job_id=job_id)
        if index.get("available"):
            _append_event(
                job_id, level="info",
                message=f"Floor breakdown written: {index.get('floor_count', 0)} floor(s)",
                stage="Floors",
                details={"floors": [f.get("key") for f in index.get("floors", [])]},
            )
        else:
            _append_event(job_id, level="info", message="No floor breakdown for this run",
                          stage="Floors", details={"reason": index.get("reason", "")})
    except Exception as exc:  # noqa: BLE001
        _append_event(
            job_id, level="warning",
            message=f"Floor breakdown not generated (extraction still succeeded): {exc}",
            stage="Floors",
        )


def _run_pipeline(job_id: str) -> None:
    job_dir = _job_dir(job_id)
    input_path = job_dir / "input.dwg"

    try:
        _append_event(job_id, level="info", message="Starting full extraction pipeline", stage="Pipeline")
        _set_status(job_id, "processing", 20, "Running full extraction pipeline")

        def _progress(stage: str, message: str, progress: int | None, details: Dict[str, Any]) -> None:
            p = progress if isinstance(progress, int) else None
            if p is not None and not (p >= 100 and stage == "Complete"):
                _set_status_internal(job_id, "processing", p, stage, log_event=False)
            _append_event(
                job_id,
                level="info",
                message=message,
                status="processing",
                progress=p,
                stage=stage,
                details=details,
            )

        report = run_full_pipeline(
            dwg_path=input_path,
            output_dir=job_dir,
            domain_profile=DEFAULT_DOMAIN_PROFILE,
            progress_callback=_progress,
            # Compliance evaluation is temporarily disabled here - an agentic AI step will
            # replace it. Extraction/data-viewer artifacts (dxf_semantic, cad_model, spatial/
            # knowledge models, etc.) are unaffected; compliance_report.json is simply not
            # generated for now.
            skip_compliance=True,
            # relation_graph.json is a diagnostic download only.  Building it
            # compares every extracted entity and can become millions of edges;
            # spatial/room/knowledge construction does not consume it.
            build_relation_graph=False,
        )

        errors = report.get("errors", [])
        conversion_status = str(report.get("conversion_status") or "")
        if errors or conversion_status != "completed":
            failure_reasons = [str(e) for e in errors]
            if conversion_status != "completed" and not failure_reasons:
                failure_reasons.append(f"Pipeline did not complete conversion (status={conversion_status or 'unknown'})")
            _set_status(job_id, "failed", 100, "Failed", errors=failure_reasons)
            _persist_job_to_db(job_id, job_dir, "failed")
            return

        _run_compliance_flow(job_id, job_dir, input_path)

        _set_status(job_id, "processing", 94, "Splitting artifacts by floor")
        _build_floor_artifacts(job_id, job_dir)

        _set_status(job_id, "processing", 95, "Aggregating extracted JSON outputs")
        _collect_extracted_info(job_id, job_dir)
        _append_event(job_id, level="info", message="Extracted info JSON generated", stage="Aggregation")
        _set_status(job_id, "completed", 100, "Complete")
        _persist_job_to_db(job_id, job_dir, "completed")

        # RAG ingestion — runs after pipeline completes; failure is non-fatal
        try:
            from rag.ingester import RAGIngester
            _update_rag_status(job_id, "ingesting")
            _append_event(job_id, level="info", message="Starting RAG ingestion", stage="RAG")
            chunk_count = RAGIngester(job_id, job_dir).ingest()
            _update_rag_status(job_id, "ready", chunk_count=chunk_count)
            _append_event(
                job_id, level="info",
                message=f"RAG ingestion complete: {chunk_count} chunks indexed",
                stage="RAG",
            )
        except Exception as rag_exc:  # noqa: BLE001
            _update_rag_status(job_id, "failed", error=str(rag_exc))
            _append_event(
                job_id, level="warning",
                message=f"RAG ingestion failed (pipeline still succeeded): {rag_exc}",
                stage="RAG",
            )

    except Exception as exc:  # noqa: BLE001
        _set_status(job_id, "failed", 100, "Failed", errors=[str(exc)])
        _persist_job_to_db(job_id, job_dir, "failed")


def _filter_complete_scans(scans: list[Dict[str, Any]], include_incomplete: bool) -> list[Dict[str, Any]]:
    """A run only counts as complete - and worth showing a user - once all three stages
    actually finished: extraction (status == completed), the compliance report built, and RAG
    ingestion succeeded. Extraction alone lands on status == "completed" even when the
    compliance flow or RAG ingestion failed (both are non-fatal by design, see
    _run_pipeline/_run_compliance_flow), so status can't be trusted alone - it's the AND of
    all three that matters here. Runs that fail this check are still on disk/in Postgres for
    debugging; they're just filtered out of the default /jobs listing that the UI renders from.

    RAG readiness is checked in two passes rather than per-scan inline: first the fast local
    rag_status.json for each candidate, then a single shared-connection Weaviate lookup (see
    _bulk_rag_ready_job_ids) for whichever ones were swept. Checking each one inline used to
    open a fresh Weaviate connection per job - the thing that made Documents/Chat take
    "forever" to load once a project had more than a couple of older runs."""
    if include_incomplete:
        return scans

    resolved: Dict[str, bool] = {}
    pending: list[str] = []
    for s in scans:
        if s["status"] != "completed" or not s["has_compliance_report"]:
            resolved[s["job_id"]] = False
            continue
        payload = _rag_status_from_file(s["job_id"])
        if payload is None:
            pending.append(s["job_id"])
        else:
            resolved[s["job_id"]] = payload.get("status") == "ready"

    if pending:
        ready_ids = _bulk_rag_ready_job_ids(pending)
        for job_id in pending:
            resolved[job_id] = job_id in ready_ids

    return [s for s in scans if resolved.get(s["job_id"], False)]


@router.get("/jobs")
def list_jobs(
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
    include_incomplete: bool = False,
) -> Dict[str, Any]:
    """This org's previous scans (uploaded by any member), newest first -
    powers the Documents page's scan history list. Backed by Postgres
    (durable across the data/jobs/ TTL sweep) when SUPABASE_SERVICE_ROLE_KEY
    is configured; falls back to scanning job_meta.json files on disk
    otherwise (local dev without Supabase set up, where org resolution is
    also unavailable, so this falls back to per-user scoping there).
    Jobs uploaded before org tracking existed have no meta file/row and are
    skipped rather than shown with ambiguous ownership.

    By default, only fully-complete runs are returned (see _filter_complete_scans) -
    a run that couldn't chunk for RAG, never got a compliance report, or
    otherwise didn't finish the pipeline is a dead end for a user and is
    filtered out here rather than shown in Documents/Chat. Pass
    ?include_incomplete=true to see every run regardless of completeness,
    for debugging - nothing is deleted, this only affects what this endpoint
    returns."""
    user_id = user.get("sub")

    if db.is_configured():
        rows = db.list_jobs(org_id)
        scans = []
        for row in rows:
            status = row.get("status", "unknown")
            has_compliance_report = row.get("compliance_report") is not None
            scans.append(
                {
                    "job_id": row["job_id"],
                    "filename": row.get("filename") or "unknown.dwg",
                    "title": row.get("title") or _default_title(row.get("filename") or "unknown.dwg"),
                    "created_at": row.get("created_at"),
                    "status": status,
                    "progress": 100 if status in ("completed", "failed") else 0,
                    "has_compliance_report": has_compliance_report,
                }
            )
        return {"scans": _filter_complete_scans(scans, include_incomplete)}

    scans: list[Dict[str, Any]] = []

    if JOBS_DIR.exists():
        for job_dir in JOBS_DIR.iterdir():
            if not job_dir.is_dir():
                continue
            job_id = job_dir.name
            meta_path = _job_meta_path(job_id)
            if not meta_path.exists():
                continue
            try:
                meta = _read_json(meta_path)
            except JSONDecodeError:
                continue
            if meta.get("user_id") != user_id:
                continue

            status_file = _status_path(job_id)
            current = _ensure_terminal_status(job_id, _read_json(status_file)) if status_file.exists() else {}

            status = current.get("status", "unknown")
            has_compliance_report = (job_dir / "compliance_report.json").exists()

            filename = meta.get("filename") or "unknown.dwg"
            scans.append(
                {
                    "job_id": job_id,
                    "filename": filename,
                    "title": meta.get("title") or _default_title(filename),
                    "created_at": meta.get("created_at"),
                    "status": status,
                    "progress": current.get("progress", 0),
                    "has_compliance_report": has_compliance_report,
                }
            )

    scans.sort(key=lambda s: s.get("created_at") or "", reverse=True)
    return {"scans": _filter_complete_scans(scans, include_incomplete)}


@router.patch("/jobs/{job_id}/title", response_model=UpdateJobTitleResponse)
def update_job_title(
    job_id: str,
    request: UpdateJobTitleRequest,
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
) -> UpdateJobTitleResponse:
    """Renames a run. Updates job_meta.json (so it survives even without
    Postgres, and so later _persist_job_to_db upserts don't clobber the
    rename with the stale auto-filled title) and, if configured, dwf_jobs
    directly (so the Documents/Chat lists reflect it immediately rather than
    waiting for the next status-driven upsert)."""
    title = request.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty")

    meta_path = _job_meta_path(job_id)
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Job not found")
    meta = _read_json(meta_path)
    if meta.get("org_id") not in (None, org_id):
        raise HTTPException(status_code=403, detail="Not authorized for this job")

    meta["title"] = title
    _write_json(meta_path, meta)

    if db.is_configured():
        db.update_job_title(job_id, org_id, title)

    return UpdateJobTitleResponse(job_id=job_id, title=title)


@router.post("/upload", response_model=UploadResponse)
async def upload(
    file: UploadFile = File(...),
    title: str | None = Form(None),
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
) -> UploadResponse:
    _sweep_expired_jobs()

    filename = file.filename or ""
    if not filename.lower().endswith(".dwg"):
        raise HTTPException(status_code=400, detail="Only .dwg files are supported")

    header = await file.read(_DWG_SENTINEL_SIZE)
    if not _looks_like_dwg(header):
        raise HTTPException(status_code=400, detail="File does not look like a valid DWG file")

    resolved_title = (title or "").strip() or _default_title(filename)

    job_id = uuid.uuid4().hex[:8]
    job_dir = _job_dir(job_id)
    job_dir.mkdir(parents=True, exist_ok=True)
    input_path = job_dir / "input.dwg"

    # Recorded so GET /jobs can list "our org's previous scans" - without
    # this, any authenticated user could list/open any other org's jobs,
    # since job_id alone carries no ownership information. org_id is
    # resolved once here (at upload time) and persisted, rather than
    # re-resolved on every later route, so a job's org doesn't silently
    # change if the uploader's org memberships change afterward.
    _write_json(
        _job_meta_path(job_id),
        {
            "job_id": job_id,
            "user_id": user.get("sub"),
            "user_email": user.get("email"),
            "org_id": org_id,
            "filename": filename,
            "title": resolved_title,
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    total_size = len(header)
    with input_path.open("wb") as out:
        out.write(header)
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_size += len(chunk)
            out.write(chunk)

    if total_size < _DWG_MIN_FILE_SIZE:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="File does not look like a valid DWG file")

    _set_status(job_id, "uploaded", 0, "Uploading")
    _append_event(job_id, level="info", message=f"Uploaded file: {filename}", stage="Upload", details={"filename": filename})
    _persist_job_to_db(job_id, job_dir, "uploaded")
    return UploadResponse(job_id=job_id, status="uploaded")


@router.post("/process/{job_id}", response_model=ProcessResponse)
def process(job_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)) -> ProcessResponse:
    job_dir = _job_dir(job_id)
    if not job_dir.exists() or not (job_dir / "input.dwg").exists():
        raise HTTPException(status_code=404, detail="Job not found")

    current = _read_json(_status_path(job_id)) if _status_path(job_id).exists() else {}
    if current.get("status") == "processing":
        return ProcessResponse(job_id=job_id, status="processing")

    _set_status(job_id, "processing", 10, "Uploading")
    _append_event(job_id, level="info", message="Process request accepted", stage="Queue")
    _persist_job_to_db(job_id, job_dir, "processing")
    background_tasks.add_task(_run_pipeline, job_id)
    return ProcessResponse(job_id=job_id, status="processing")


@router.get("/status/{job_id}", response_model=StatusResponse)
def status(job_id: str, user: dict = Depends(get_current_user)) -> StatusResponse:
    status_file = _status_path(job_id)
    if not status_file.exists():
        raise HTTPException(status_code=404, detail="Job not found")

    payload = _read_json(status_file)
    payload = _ensure_terminal_status(job_id, payload)
    return StatusResponse(**payload)


@router.get("/results/{job_id}", response_model=ResultsResponse)
def results(job_id: str, user: dict = Depends(get_current_user)) -> ResultsResponse:
    job_dir = _job_dir(job_id)
    status_file = _status_path(job_id)
    if not job_dir.exists() or not status_file.exists():
        raise HTTPException(status_code=404, detail="Job not found")

    current = _read_json(status_file)
    current = _ensure_terminal_status(job_id, current)
    if current.get("status") != "completed":
        raise HTTPException(status_code=409, detail="Results are not ready")

    semantic_path = job_dir / "dxf_semantic.json"
    cad_model_path = job_dir / "cad_model.json"
    report_path = job_dir / "processing_report.json"
    extracted_info_path = job_dir / "extracted_info.json"
    manifest_path = job_dir / "run_manifest.json"

    missing = [
        p.name for p in [semantic_path, cad_model_path, report_path] if not p.exists()
    ]
    if missing:
        raise HTTPException(status_code=500, detail=f"Missing output files: {', '.join(missing)}")

    extracted_info = _read_json(extracted_info_path) if extracted_info_path.exists() else _collect_extracted_info(job_id, job_dir)

    # Load manifest if available (for determinism tracking)
    run_manifest = None
    if manifest_path.exists():
        try:
            run_manifest = _read_json(manifest_path)
        except JSONDecodeError:
            pass

    # dxf_semantic.json / cad_model.json can reach hundreds of MB to multiple GB
    # on real drawings (block-heavy floor plans with recursive INSERT expansion).
    # Embedding them in full here previously made the frontend's /results fetch
    # hang or crash the tab, which is why the Extraction Summary card never
    # rendered. Return lightweight summaries built from processing_report's
    # entity_counts instead; full artifact content is available on demand via
    # /results/{job_id}/raw/{artifact}.
    report = _read_json(report_path)
    entity_counts = report.get("entity_counts", {})
    dxf_semantic_summary = {
        "entity_count": entity_counts.get("normalized_entities", 0),
        "layer_count": len(report.get("layers_detected", [])),
    }
    cad_model_summary = {
        "total_entities": entity_counts.get("cad_total_entities", 0),
        "global_type_counts": entity_counts.get("global_type_counts", {}),
    }

    return ResultsResponse(
        job_id=job_id,
        dxf_semantic=dxf_semantic_summary,
        cad_model=cad_model_summary,
        processing_report=report,
        extracted_info=extracted_info,
        run_manifest=run_manifest,
    )


# /results/{job_id} above loads every artifact into one response, including cad_model.json
# and extracted_info.json - both routinely multi-GB on a full drawing (see 2026-07-22
# incident: request never completed, Data Viewer showed nothing). The routes below serve the
# same data per-tab and lazily, with a size guard so a huge tab returns a download link
# instead of trying to inline gigabytes of JSON into an HTTP response and a browser tree view.
_INLINE_PREVIEW_MAX_BYTES = 20_000_000  # 20 MB

_TAB_FILENAMES = {
    "dxf_semantic": "dxf_semantic.json",
    "cad_model": "cad_model.json",
    "processing_report": "processing_report.json",
    "extracted_info": "extracted_info.json",
}


def _require_completed_job(job_id: str) -> Path:
    job_dir = _job_dir(job_id)
    status_file = _status_path(job_id)
    if not job_dir.exists() or not status_file.exists():
        raise HTTPException(status_code=404, detail="Job not found")
    current = _ensure_terminal_status(job_id, _read_json(status_file))
    if current.get("status") != "completed":
        raise HTTPException(status_code=409, detail="Results are not ready")
    return job_dir


@router.get("/results/{job_id}/summary")
def results_summary(job_id: str, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """Lightweight dashboard data: only small top-level fields, never a full artifact parse."""
    job_dir = _require_completed_job(job_id)

    report_path = job_dir / "processing_report.json"
    report = _read_json(report_path) if report_path.exists() else {}

    summary_path = job_dir / "cad_model_summary.json"
    if summary_path.exists():
        cad_summary = _read_json(summary_path)
    else:
        # Older job, predates cad_model_summary.json being written alongside cad_model.json -
        # degrade gracefully (total count only, no per-type breakdown) rather than parse a
        # potentially multi-GB cad_model.json just to serve a dashboard number.
        entity_counts = report.get("entity_counts") or {}
        cad_summary = {
            "total_entities": entity_counts.get("cad_total_entities", 0),
            "document_count": None,
            "global_type_counts": {},
            "warning_count": len(report.get("warnings") or []),
        }

    # The artifact list _collect_extracted_info() tracks plus site_geometry.json, but just a
    # stat() call per file - no content read, so this stays cheap regardless of how large the
    # files are. Sizes power the Documents page's per-file size display for the download-only
    # side list. site_geometry.json is listed here but deliberately not bundled into
    # extracted_info.json: it is the evidence behind the report's measured setback/coverage
    # findings, so it needs to be downloadable, but nothing reads it as structured data.
    generated_files: Dict[str, Any] = {}
    for key, filename in {
        "dxf_semantic": "dxf_semantic.json",
        "entity_registry": "entity_registry.json",
        "cad_model": "cad_model.json",
        "relation_graph": "relation_graph.json",
        "page_semantic": "semantic/page_semantic.json",
        "building_spatial_model": "building_spatial_model.json",
        "building_knowledge_model": "building_knowledge_model.json",
        "knowledge_graph": "knowledge_graph.json",
        "compliance_report": "compliance_report.json",
        "compliance_report_pdf": "compliance_report.pdf",
        "site_geometry": "site_geometry.json",
        "design": "design.json",
        "processing_report": "processing_report.json",
        "run_manifest": "run_manifest.json",
    }.items():
        path = job_dir / filename
        if path.exists():
            generated_files[key] = {"path": str(path), "size_bytes": path.stat().st_size}

    return {
        "job_id": job_id,
        "entity_count": (report.get("entity_counts") or {}).get("cad_total_entities", 0),
        "total_entities": cad_summary.get("total_entities", 0),
        "global_type_counts": cad_summary.get("global_type_counts", {}),
        "layers_detected": len(report.get("layers_detected") or []),
        "processing_time_seconds": report.get("processing_time_seconds"),
        "generated_files": generated_files,
    }


@router.get("/results/{job_id}/tab/{tab}")
def results_tab(job_id: str, tab: str, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """One artifact's JSON, fetched lazily per Data Viewer tab. Returns a too_large marker
    (with a download link) instead of the content when the file exceeds the inline preview
    threshold - no browser JSON tree view can usefully render gigabytes anyway."""
    if tab not in _TAB_FILENAMES:
        raise HTTPException(status_code=404, detail=f"Unknown tab: {tab}")
    job_dir = _require_completed_job(job_id)

    path = job_dir / _TAB_FILENAMES[tab]
    if not path.exists():
        # Deliberately not falling back to _collect_extracted_info() here for the
        # extracted_info tab: that helper fully parses every other artifact (including
        # cad_model.json, which can be multi-GB) to build its bundle - exactly the cost this
        # endpoint exists to avoid. If it's missing, it wasn't generated during the pipeline
        # run; report that rather than trigger an expensive rebuild on a GET request.
        raise HTTPException(status_code=404, detail=f"{tab} not available for this job")

    size_bytes = path.stat().st_size
    if size_bytes > _INLINE_PREVIEW_MAX_BYTES:
        return {
            "too_large": True,
            "tab": tab,
            "size_bytes": size_bytes,
            "download_url": f"/results/{job_id}/tab/{tab}/download",
        }
    return _read_json(path)


@router.get("/results/{job_id}/tab/{tab}/download")
def results_tab_download(job_id: str, tab: str, user: dict = Depends(get_current_user)) -> FileResponse:
    if tab not in _TAB_FILENAMES:
        raise HTTPException(status_code=404, detail=f"Unknown tab: {tab}")
    job_dir = _require_completed_job(job_id)
    path = job_dir / _TAB_FILENAMES[tab]
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{tab} not available for this job")
    return FileResponse(path, media_type="application/json", filename=f"{job_id}_{tab}.json")


# Broader artifact list than the JsonViewer tabs above (also covers relation_graph,
# compliance_report, spatial/knowledge models) - general-purpose download-any-artifact
# capability. Safe at any file size since FileResponse streams from disk without ever
# holding the content in memory, unlike the JSON-returning endpoints above.
_RAW_ARTIFACTS = {
    "dxf_semantic": "dxf_semantic.json",
    "cad_model": "cad_model.json",
    "entity_registry": "entity_registry.json",
    "relation_graph": "relation_graph.json",
    "processing_report": "processing_report.json",
    "extracted_info": "extracted_info.json",
    "run_manifest": "run_manifest.json",
    "compliance_report": "compliance_report.json",
    "compliance_report_pdf": "compliance_report.pdf",
    "site_geometry": "site_geometry.json",
    "design": "design.json",
    "building_spatial_model": "building_spatial_model.json",
    "building_knowledge_model": "building_knowledge_model.json",
    "knowledge_graph": "knowledge_graph.json",
    "page_semantic": "semantic/page_semantic.json",
}

# Everything here is JSON except the rendered report, so the content type is chosen per file
# rather than hardcoded - a PDF served as application/json downloads as an unopenable file.
_ARTIFACT_MEDIA_TYPES = {".pdf": "application/pdf", ".json": "application/json"}


@router.get("/results/{job_id}/raw/{artifact}", response_model=None)
def results_raw(
    job_id: str,
    artifact: str,
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
) -> FileResponse | JSONResponse:
    """Serve a single job artifact's full JSON content, streamed from disk.

    Kept separate from GET /results so the frontend only pays the cost of
    loading a potentially huge file (cad_model.json can be 1GB+) when the
    user explicitly opens the Data Viewer, not on every completed-job poll.
    """
    if artifact not in _RAW_ARTIFACTS:
        raise HTTPException(status_code=404, detail=f"Unknown artifact: {artifact}")

    job_dir = _job_dir(job_id)
    path = job_dir / _RAW_ARTIFACTS[artifact]
    if job_dir.exists() and path.exists():
        media_type = _ARTIFACT_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, media_type=media_type)

    # data/jobs/{job_id}/ is temporary scratch space (see TTL sweep in /upload) -
    # once it's been cleaned up, the compliance_report is only available from
    # its durable Postgres copy (see _persist_job_to_db). Every other artifact
    # is intentionally NOT persisted anywhere and is simply gone after cleanup.
    if artifact == "compliance_report" and db.is_configured():
        report = db.get_compliance_report(job_id, org_id)
        if report is not None:
            return JSONResponse(report)

    raise HTTPException(status_code=404, detail="Artifact not found")


# Per-storey slices of the artifacts above, written by backend_python/floors/. A floor key is a
# directory name taken (sanitised) from drawing text, and an artifact name is a fixed filename -
# both are validated against what the job's own index.json declares before anything is opened, so
# a request can only ever reach a file this job actually produced.
_FLOOR_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _floors_dir(job_dir: Path) -> Path:
    return job_dir / FLOORS_DIRNAME


def _floor_index(job_dir: Path) -> Dict[str, Any]:
    """This job's floor index, or an unavailable-with-a-reason payload.

    Deliberately not a 404 when the file is missing: "this run has no floor breakdown" is a
    normal outcome (the plot geometry never reconciled, or the job predates this feature), and
    the UI needs to say which rather than render an error.
    """
    path = _floors_dir(job_dir) / INDEX_FILENAME
    if not path.exists():
        return {
            "job_id": job_dir.name,
            "available": False,
            "reason": "This run has no floor breakdown. Runs processed before the breakdown "
                      "existed do not have one; re-upload the drawing to produce it.",
            "floor_count": 0,
            "artifacts": dict(FLOOR_ARTIFACTS),
            "floors": [],
        }
    return _read_json(path)


def _floor_file(job_dir: Path, floor: str, artifact: str) -> Path:
    """Resolve one floor artifact's path, refusing anything the index does not list."""
    if not _FLOOR_KEY_PATTERN.match(floor) or artifact not in FLOOR_ARTIFACTS:
        raise HTTPException(status_code=404, detail="Unknown floor artifact")

    index = _floor_index(job_dir)
    known = {str(f.get("key")) for f in (index.get("floors") or [])}
    if floor not in known:
        raise HTTPException(status_code=404, detail=f"Unknown floor: {floor}")

    floors_dir = _floors_dir(job_dir).resolve()
    path = (floors_dir / floor / FLOOR_ARTIFACTS[artifact]).resolve()
    # Belt and braces on top of the pattern check above: a resolved path that escaped the floors
    # directory is never served, whatever produced it.
    if floors_dir not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail=f"{artifact} not available for floor {floor}")
    return path


@router.get("/results/{job_id}/floors")
def results_floors(job_id: str, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """Which floors this run produced, and which files each one has."""
    return _floor_index(_require_completed_job(job_id))


@router.get("/results/{job_id}/floors/{floor}/{artifact}")
def results_floor_artifact(
    job_id: str,
    floor: str,
    artifact: str,
    user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """One floor artifact's JSON, with the same size guard as the whole-job tabs.

    A floor slice is usually far smaller than the artifact it came from, but not always - the
    unassigned bucket holds everything the drawing places outside every plan, which on a sheet
    with elevations and sections is most of it.
    """
    path = _floor_file(_require_completed_job(job_id), floor, artifact)
    size_bytes = path.stat().st_size
    if size_bytes > _INLINE_PREVIEW_MAX_BYTES:
        return {
            "too_large": True,
            "floor": floor,
            "artifact": artifact,
            "size_bytes": size_bytes,
            "download_url": f"/results/{job_id}/floors/{floor}/{artifact}/download",
        }
    return _read_json(path)


@router.get("/results/{job_id}/floors/{floor}/{artifact}/download", response_model=None)
def results_floor_artifact_download(
    job_id: str,
    floor: str,
    artifact: str,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    path = _floor_file(_require_completed_job(job_id), floor, artifact)
    return FileResponse(path, media_type="application/json",
                        filename=f"{job_id}_{floor}_{artifact}.json")


@router.get("/events/{job_id}", response_model=EventLogResponse)
def events(job_id: str, since: int = 0, limit: int = 200, user: dict = Depends(get_current_user)) -> EventLogResponse:
    job_dir = _job_dir(job_id)
    status_file = _status_path(job_id)
    if not job_dir.exists() or not status_file.exists():
        raise HTTPException(status_code=404, detail="Job not found")

    payload = _read_events(job_id, since=max(0, since), limit=max(1, min(limit, 1000)))
    return EventLogResponse(**payload)


@router.get("/rag/status/{job_id}", response_model=RAGStatusResponse)
def rag_status(job_id: str) -> RAGStatusResponse:
    return _rag_readiness(job_id)


@router.post("/chat/{job_id}", response_model=ChatResponse)
def chat(
    job_id: str,
    request: ChatRequest,
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
) -> ChatResponse:
    if db.is_configured() and db.get_job_org(job_id) not in (None, org_id):
        # None means this job predates org persistence (or DB wasn't configured
        # when it was uploaded) - allow rather than lock out old jobs. A real
        # mismatch means the requester's org doesn't own this job.
        raise HTTPException(status_code=403, detail="Not authorized for this job")

    # _rag_readiness 404s for a job that's genuinely unknown (never ingested and no local
    # scratch dir either); falls back to Weaviate directly for a job whose scratch dir was
    # TTL-swept after ingestion completed, so a swept-but-ingested job still chats normally.
    rag = _rag_readiness(job_id)
    if rag.status != "ready":
        raise HTTPException(status_code=503, detail=f"RAG index status: {rag.status}")

    from rag.engine import RAGEngine
    history = [{"role": m.role, "content": m.content} for m in request.history]
    result = RAGEngine(job_id, _job_dir(job_id)).query(request.message, history=history)

    sources = [
        ChatSource(
            chunk_type=s["chunk_type"],
            entity_id=s.get("entity_id"),
            page_id=s.get("page_id"),
            rule_id=s.get("rule_id"),
            text_snippet=s["text_snippet"],
            score=s.get("score", 0.0),
        )
        for s in result["sources"]
    ]

    if db.is_configured():
        db.append_chat_message(job_id, "user", request.message)
        db.append_chat_message(job_id, "assistant", result["answer"])

    return ChatResponse(
        job_id=job_id,
        answer=result["answer"],
        sources=sources,
        model=result["model"],
    )


@router.get("/chat/{job_id}/history", response_model=ChatHistoryResponse)
def chat_history(
    job_id: str,
    user: dict = Depends(get_current_user),
    org_id: str = Depends(get_current_org),
) -> ChatHistoryResponse:
    """Persisted chat turns for this job, oldest first - lets the frontend
    rehydrate a conversation on reopen instead of starting empty. Empty list
    (not 404) when Postgres isn't configured or no messages exist yet."""
    rows = db.get_chat_history(job_id, org_id) if db.is_configured() else []
    return ChatHistoryResponse(
        job_id=job_id,
        messages=[ChatMessage(role=row["role"], content=row["content"]) for row in rows],
    )


@router.post("/query/{job_id}", response_model=QueryResponse)
def query(job_id: str, request: QueryRequest) -> QueryResponse:
    job_dir = _job_dir(job_id)
    status_file = _status_path(job_id)
    if not job_dir.exists() or not status_file.exists():
        raise HTTPException(status_code=404, detail="Job not found")

    current = _read_json(status_file)
    if current.get("status") != "completed":
        raise HTTPException(status_code=409, detail="Query is available only after processing completes")

    registry_path = job_dir / "entity_registry.json"
    knowledge_graph_path = job_dir / "knowledge_graph.json"
    missing = [
        path.name
        for path in (registry_path, knowledge_graph_path)
        if not path.exists()
    ]
    if missing:
        raise HTTPException(status_code=500, detail=f"Missing query artifacts: {', '.join(missing)}")

    engine = CADQueryEngine(entity_registry_path=registry_path, knowledge_graph_path=knowledge_graph_path)
    result = engine.execute(request.query)
    return QueryResponse(job_id=job_id, **result)
