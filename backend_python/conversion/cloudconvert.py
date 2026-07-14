"""CloudConvert API v2 integration layer for DWF -> DXF conversion."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from .client import ConversionClient
from .models import ConversionRequest, ConversionResult, ConversionStatus

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class CloudConvertConfig:
    """Configuration for CloudConvert API v2 integration."""

    api_key: str
    endpoint: str = "https://api.cloudconvert.com/v2"
    timeout_seconds: int = 30
    poll_interval_seconds: float = 2.0
    poll_timeout_seconds: int = 300

    @classmethod
    def from_env(cls) -> "CloudConvertConfig":
        raw_key = (
            os.getenv("CLOUDCONVERT_API_KEY")
            or os.getenv("CLOUDCONVERT_API_TOKEN")
            or ""
        )
        api_key = _normalize_api_key(raw_key)
        if not api_key:
            raise ValueError("CLOUDCONVERT_API_KEY is not set")

        endpoint = os.getenv("CLOUDCONVERT_ENDPOINT", "https://api.cloudconvert.com/v2").strip() or "https://api.cloudconvert.com/v2"
        return cls(api_key=api_key, endpoint=endpoint)


class CloudConvertClient(ConversionClient):
    """CloudConvert API v2 client for DWF -> DXF conversion workflow."""

    def __init__(
        self,
        config: Optional[CloudConvertConfig] = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._config = config or CloudConvertConfig.from_env()
        if not self._config.api_key:
            raise ValueError("CloudConvert API key is required")
        self._session = session or requests.Session()
        self._active_endpoint = self._config.endpoint
        self._submitted_jobs: Dict[str, Path] = {}
        LOGGER.info("CloudConvertClient initialized with endpoint=%s", self._active_endpoint)

    def create_conversion_job(
        self,
        input_format: str = "dwf",
        output_format: str = "dxf",
    ) -> Dict[str, Any]:
        """Create a CloudConvert job with import/upload -> convert -> export/url tasks."""
        payload = {
            "tasks": {
                "import-file": {
                    "operation": "import/upload",
                },
                "convert-file": {
                    "operation": "convert",
                    "input": "import-file",
                    "input_format": input_format,
                    "output_format": output_format,
                },
                "export-file": {
                    "operation": "export/url",
                    "input": "convert-file",
                },
            }
        }
        primary = self._active_endpoint
        secondary = _alternate_cloudconvert_endpoint(primary)

        response = self._post_create_job(primary, payload)
        if response.status_code == 401 and secondary:
            LOGGER.warning(
                "CloudConvert returned 401 on endpoint=%s; retrying with alternate endpoint=%s",
                primary,
                secondary,
            )
            retry = self._post_create_job(secondary, payload)
            if retry.status_code < 400:
                self._active_endpoint = secondary
                response = retry

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            if response.status_code == 401:
                raise RuntimeError(
                    "CloudConvert authentication failed (401 Unauthorized). "
                    "Tried both live and sandbox endpoints. Verify CLOUDCONVERT_API_KEY is valid and active."
                ) from exc
            raise

        job = response.json().get("data", {})
        if not job:
            raise RuntimeError("CloudConvert create job returned empty data")
        return job

    def upload_file(self, import_task: Dict[str, Any], file_path: Path) -> None:
        """Upload source DWF file to the CloudConvert import/upload task."""
        form = import_task.get("result", {}).get("form", {})
        upload_url = form.get("url")
        parameters = form.get("parameters", {})
        if not upload_url:
            raise RuntimeError("Import task does not contain upload form URL")

        with file_path.open("rb") as src:
            files = {"file": (file_path.name, src)}
            response = self._session.post(
                upload_url,
                data=parameters,
                files=files,
                timeout=self._config.timeout_seconds,
            )
        response.raise_for_status()

    def wait_for_completion(self, job_id: str) -> Dict[str, Any]:
        """Poll CloudConvert job until it is finished or failed."""
        start = time.monotonic()
        while True:
            response = self._session.get(
                f"{self._active_endpoint}/jobs/{job_id}",
                params={"include": "tasks"},
                headers=self._auth_headers(),
                timeout=self._config.timeout_seconds,
            )
            response.raise_for_status()
            job = response.json().get("data", {})
            status = job.get("status")

            if status == "finished":
                return job
            if status in {"error", "failed", "canceled"}:
                raise RuntimeError(f"CloudConvert job failed with status: {status}")

            if (time.monotonic() - start) > self._config.poll_timeout_seconds:
                raise TimeoutError(f"CloudConvert job timed out: {job_id}")

            time.sleep(self._config.poll_interval_seconds)

    def download_result(self, job: Dict[str, Any], output_path: Path) -> Path:
        """Download DXF artifact from CloudConvert export/url task."""
        find_export_task = getattr(self, "_find_export_task", CloudConvertClient._find_export_task)
        export_task = find_export_task(job)
        files = export_task.get("result", {}).get("files", [])
        if not files:
            raise RuntimeError("Export task contains no files")

        file_info = files[0]
        download_url = file_info.get("url")
        filename = file_info.get("filename", "converted.dxf")
        if not download_url:
            raise RuntimeError("Export file URL missing")

        target = output_path
        if output_path.is_dir() or output_path.suffix == "":
            target = output_path / filename
        target.parent.mkdir(parents=True, exist_ok=True)

        response = self._session.get(download_url, stream=True, timeout=self._config.timeout_seconds)
        response.raise_for_status()
        with target.open("wb") as out:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    out.write(chunk)
        return target

    def submit(self, request: ConversionRequest) -> str:
        source_format = request.source_format or request.source_path.suffix.lstrip(".").lower() or "dwf"
        job = self.create_conversion_job(
            input_format=source_format,
            output_format=request.target_format,
        )
        find_task = getattr(self, "_find_task", CloudConvertClient._find_task)
        import_task = find_task(job, "import-file")
        self.upload_file(import_task, request.source_path)
        job_id = str(job.get("id", ""))
        if not job_id:
            raise RuntimeError("CloudConvert job id missing")
        self._submitted_jobs[job_id] = request.source_path
        return job_id

    def get_result(self, job_id: str) -> ConversionResult:
        try:
            job = self.wait_for_completion(job_id)
            source_path = self._submitted_jobs.get(job_id, Path(f"{job_id}.dwf"))
            output_path = self.download_result(job, source_path.with_suffix(".dxf"))
            return ConversionResult(
                status=ConversionStatus.COMPLETED,
                source_path=source_path,
                output_path=output_path,
                provider_job_id=job_id,
                metadata={"provider": "cloudconvert", "job_id": job_id},
            )
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("CloudConvert get_result failed for job_id=%s", job_id)
            source_path = self._submitted_jobs.get(job_id, Path(f"{job_id}.dwf"))
            return ConversionResult(
                status=ConversionStatus.FAILED,
                source_path=source_path,
                provider_job_id=job_id,
                errors=[str(exc)],
            )

    def convert(self, request: ConversionRequest) -> ConversionResult:
        try:
            job_id = self.submit(request)
            result = self.get_result(job_id)
            if result.ok:
                return result
            return ConversionResult(
                status=ConversionStatus.FAILED,
                source_path=request.source_path,
                provider_job_id=job_id,
                errors=list(result.errors),
                warnings=list(result.warnings),
            )
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("CloudConvert convert failed for %s", request.source_path)
            return ConversionResult(
                status=ConversionStatus.FAILED,
                source_path=request.source_path,
                errors=[str(exc)],
            )

    def _auth_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
        }

    def _post_create_job(self, endpoint: str, payload: Dict[str, Any]) -> requests.Response:
        return self._session.post(
            f"{endpoint}/jobs",
            json=payload,
            headers=self._auth_headers(),
            timeout=self._config.timeout_seconds,
        )

    @staticmethod
    def _find_task(job: Dict[str, Any], name: str) -> Dict[str, Any]:
        tasks = job.get("tasks", [])
        for task in tasks:
            if task.get("name") == name:
                return task
        raise RuntimeError(f"Task not found: {name}")

    @staticmethod
    def _find_export_task(job: Dict[str, Any]) -> Dict[str, Any]:
        tasks = job.get("tasks", [])
        for task in tasks:
            if task.get("operation") == "export/url":
                return task
            if task.get("name") == "export-file":
                return task
        raise RuntimeError("Export task not found")


def _normalize_api_key(raw: str) -> str:
    key = str(raw or "").strip().strip('"').strip("'")
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return key


def _alternate_cloudconvert_endpoint(endpoint: str) -> str | None:
    ep = str(endpoint or "").strip().rstrip("/")
    if ep == "https://api.cloudconvert.com/v2":
        return "https://api.sandbox.cloudconvert.com/v2"
    if ep == "https://api.sandbox.cloudconvert.com/v2":
        return "https://api.cloudconvert.com/v2"
    return None
