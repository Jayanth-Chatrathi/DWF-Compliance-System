from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

JobState = Literal[
    "uploaded",
    "processing",
    "completed",
    "failed",
]


class UploadResponse(BaseModel):
    job_id: str
    status: JobState = "uploaded"


class ProcessResponse(BaseModel):
    job_id: str
    status: JobState = "processing"


class StatusResponse(BaseModel):
    job_id: str
    status: JobState
    progress: int = Field(ge=0, le=100)
    stage: Optional[str] = None
    errors: List[str] = Field(default_factory=list)


class ResultsResponse(BaseModel):
    job_id: str
    dxf_semantic: Dict[str, Any]
    cad_model: Dict[str, Any]
    processing_report: Dict[str, Any]
    extracted_info: Dict[str, Any]
    run_manifest: Optional[Dict[str, Any]] = None  # Reproducibility metadata if available


class EventLogEntry(BaseModel):
    seq: int
    timestamp: str
    level: Literal["info", "warning", "error"]
    message: str
    status: Optional[JobState] = None
    progress: Optional[int] = Field(default=None, ge=0, le=100)
    stage: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)


class EventLogResponse(BaseModel):
    job_id: str
    events: List[EventLogEntry] = Field(default_factory=list)


class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class QueryResponse(BaseModel):
    job_id: str
    query: str
    plan: Dict[str, Any] = Field(default_factory=dict)
    count: int = Field(ge=0)
    results: List[Dict[str, Any]] = Field(default_factory=list)
    stats: Dict[str, Any] = Field(default_factory=dict)
