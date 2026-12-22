"""Shared Pydantic v2 schemas for Phase 1 foundation endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class BorrowerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    preferred_language: str
    loan_type: str
    emi_amount: int
    due_date: date
    days_overdue: int
    dummy_birth_year: int
    persona: str
    expected_outcome: str
    acceptable_outcomes: list[str]
    eligible_for_ptp: bool
    connection_status: str
    disconnect_turn: int | None
    scheduled_call_at: datetime
    difficulty: str
    dataset_split: str
    seed: int


class ScenarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    borrower_id: str
    title: str
    persona: str
    language: str
    difficulty: str
    dataset_split: str
    expected_behavior: str
    challenge_tags: list[str]
    borrower_instructions: str
    requires_escalation: bool
    is_convertible: bool


class PromptVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    prompt_type: str
    content: str
    content_hash: str
    change_description: str
    parent_version_id: str | None
    is_active: bool
    created_at: datetime
