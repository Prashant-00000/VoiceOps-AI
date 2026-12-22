"""Pydantic v2 schemas for experiments, background jobs, retries, and SSE events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ExperimentCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)
    prompt_version_id: str = Field(default="v1", min_length=1, max_length=32)
    dataset_split: Literal["dev", "holdout"] = "dev"
    personas: list[str] | None = None
    languages: list[Literal["hinglish", "hindi", "english"]] | None = None
    sample_size: int | None = Field(default=None, ge=1, le=120)
    seed: int = 42
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_turns: int = Field(default=12, ge=2, le=30)
    mock_mode: bool | None = None
    max_api_requests: int | None = Field(default=None, ge=1, le=5000)
    max_tokens: int | None = Field(default=None, ge=100, le=5_000_000)
    run_evaluation: bool = True


class ExperimentStartRequest(BaseModel):
    dispatch_mode: Literal["celery", "local_sync"] = "celery"


class ExperimentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    experiment_id: str
    borrower_id: str
    conversation_id: str | None
    attempt_number: int
    status: str
    error_message: str | None
    execution_ms: float | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class ExperimentSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    prompt_version_id: str
    prompt_hash: str
    collections_model: str
    borrower_model: str
    evaluator_model: str
    dataset_split: str
    seed: int
    temperature: float
    max_turns: int
    is_mock: bool
    status: str
    config_json: dict[str, Any]
    total_scenarios: int
    completed_scenarios: int
    failed_scenarios: int
    retry_count: int
    job_id: str | None
    error_details: str | None
    cancel_requested: bool
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    progress_percent: float = 0.0

    @classmethod
    def from_orm_with_progress(cls, exp: Any) -> ExperimentSummaryOut:
        dto = cls.model_validate(exp)
        total = max(0, exp.total_scenarios)
        done = exp.completed_scenarios + exp.failed_scenarios
        dto.progress_percent = round((done / total) * 100, 1) if total > 0 else 0.0
        return dto


class ExperimentDetailOut(ExperimentSummaryOut):
    runs: list[ExperimentRunOut] = Field(default_factory=list)


class JobStatusOut(BaseModel):
    job_id: str
    experiment_id: str
    status: str
    dispatch_mode: str
    is_mock: bool
    progress_percent: float
    total_scenarios: int
    completed_scenarios: int
    failed_scenarios: int
    retry_count: int
    requests_used: int
    tokens_used: int
    error_details: str | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: float | None
