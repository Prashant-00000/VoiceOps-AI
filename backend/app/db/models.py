"""SQLAlchemy 2.0 ORM models for VoiceOps AI.

Uses JSON().with_variant(JSONB(), "postgresql") so the exact same schema runs
with native JSONB on PostgreSQL in production/Docker and cleanly on SQLite for
credential-free local unit testing.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


class Borrower(Base):
    """Synthetic borrower profile (fictional data only)."""

    __tablename__ = "borrowers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    loan_type: Mapped[str] = mapped_column(String(60), nullable=False)
    emi_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    days_overdue: Mapped[int] = mapped_column(Integer, nullable=False)
    dummy_birth_year: Mapped[int] = mapped_column(Integer, nullable=False)
    persona: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    expected_outcome: Mapped[str] = mapped_column(String(40), nullable=False)
    acceptable_outcomes: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    eligible_for_ptp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connection_status: Mapped[str] = mapped_column(String(30), nullable=False, default="connected")
    disconnect_turn: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_call_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    dataset_split: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    scenarios: Mapped[list[Scenario]] = relationship(back_populates="borrower")
    conversations: Mapped[list[Conversation]] = relationship(back_populates="borrower")


class Scenario(Base):
    """Scenario definition linked to a synthetic borrower."""

    __tablename__ = "scenarios"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    borrower_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    persona: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    dataset_split: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    expected_behavior: Mapped[str] = mapped_column(Text, nullable=False)
    challenge_tags: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    borrower_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    requires_escalation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_convertible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    borrower: Mapped[Borrower] = relationship(back_populates="scenarios")


class PromptVersion(Base):
    """Immutable-hashed prompt version registry."""

    __tablename__ = "prompt_versions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_type: Mapped[str] = mapped_column(String(30), nullable=False, default="collections")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    change_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parent_version_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("prompt_versions.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        UniqueConstraint("prompt_type", "content_hash", name="uq_prompt_type_hash"),
    )


class Experiment(Base):
    """Simulation / prompt comparison experiment definition and job state."""

    __tablename__ = "experiments"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prompt_version_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("prompt_versions.id", ondelete="RESTRICT"), nullable=False
    )
    prompt_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    collections_model: Mapped[str] = mapped_column(String(100), nullable=False)
    borrower_model: Mapped[str] = mapped_column(String(100), nullable=False)
    evaluator_model: Mapped[str] = mapped_column(String(100), nullable=False)
    dataset_split: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    max_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="created", index=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    total_scenarios: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_scenarios: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_scenarios: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    runs: Mapped[list[ExperimentRun]] = relationship(back_populates="experiment")
    conversations: Mapped[list[Conversation]] = relationship(back_populates="experiment")


class Conversation(Base):
    """Single conversation record with workflow state and extracted outcome."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    borrower_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("borrowers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    experiment_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    prompt_version_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("prompt_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="automated")
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    dataset_split: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    current_state: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    execution_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="in_progress"
    )
    connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    identity_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    emi_disclosed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payment_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    promised_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_commitment_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    callback_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    callback_datetime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    escalate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    compliance_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True, index=True)
    failure_category: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    infrastructure_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    conversation_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scheduled_call_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    safety_events_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    borrower: Mapped[Borrower] = relationship(back_populates="conversations")
    experiment: Mapped[Experiment | None] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", order_by="Message.sequence_number"
    )
    state_transitions: Mapped[list[StateTransition]] = relationship(
        back_populates="conversation", order_by="StateTransition.sequence_number"
    )
    evaluation: Mapped[Evaluation | None] = relationship(
        back_populates="conversation", uselist=False
    )
    root_causes: Mapped[list[RootCause]] = relationship(back_populates="conversation")


class Message(Base):
    """Individual utterance in a conversation."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sender: Mapped[str] = mapped_column(String(20), nullable=False)  # agent | borrower | system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str | None] = mapped_column(String(40), nullable=True)
    action_parameters: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    guardrail_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    original_blocked_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    stt_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    tts_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_number", name="uq_conv_msg_seq"),
    )


class StateTransition(Base):
    """Persisted state-machine transition audit log."""

    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    from_state: Mapped[str] = mapped_column(String(40), nullable=False)
    to_state: Mapped[str] = mapped_column(String(40), nullable=False)
    trigger_action: Mapped[str] = mapped_column(String(60), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    conversation: Mapped[Conversation] = relationship(back_populates="state_transitions")

    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_number", name="uq_conv_transition_seq"),
    )


class Evaluation(Base):
    """Hybrid evaluation result (deterministic + Guardian + LLM-as-judge)."""

    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    deterministic_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    critical_violation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    attempted_violations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exposed_violations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hallucination_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outcome_accurate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    average_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    evaluator_disagreement: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    guardian_status: Mapped[str] = mapped_column(String(30), nullable=False, default="unavailable")
    evaluator_model: Mapped[str] = mapped_column(String(100), nullable=False, default="mock")
    deterministic_checks_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    guardian_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    llm_judge_scores_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    violations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    evidence_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    conversation: Mapped[Conversation] = relationship(back_populates="evaluation")


class RootCause(Base):
    """Evidence-based root cause analysis with human review override."""

    __tablename__ = "root_causes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    subcategory: Mapped[str] = mapped_column(String(60), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    observed_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    inferred_cause: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    suggested_action: Mapped[str] = mapped_column(Text, nullable=False)
    preventable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    review_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )  # pending | confirmed | rejected | modified
    reviewed_category: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reviewed_subcategory: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reviewed_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    conversation: Mapped[Conversation] = relationship(back_populates="root_causes")


class ExperimentRun(Base):
    """Per-scenario execution record inside an experiment (idempotent)."""

    __tablename__ = "experiment_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    borrower_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("borrowers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(48), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", index=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    experiment: Mapped[Experiment] = relationship(back_populates="runs")

    __table_args__ = (
        UniqueConstraint(
            "experiment_id", "borrower_id", "attempt_number", name="uq_exp_borrower_attempt"
        ),
    )


class APIUsage(Base):
    """Observability log for LLM, STT, and TTS API calls."""

    __tablename__ = "api_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str | None] = mapped_column(
        String(48), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    experiment_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    service: Mapped[str] = mapped_column(String(20), nullable=False)  # llm | stt | tts
    provider: Mapped[str] = mapped_column(String(30), nullable=False)  # groq | gtts | mock
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    audio_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="success")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    pricing_note: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )


class Report(Base):
    """Generated business-facing client reports."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    experiment_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    comparison_experiment_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True
    )
    markdown_content: Mapped[str] = mapped_column(Text, nullable=False)
    metrics_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    pdf_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


# Composite indexes for common analytical queries
Index(
    "ix_conv_split_prompt_outcome",
    Conversation.dataset_split,
    Conversation.prompt_version_id,
    Conversation.outcome,
)
Index(
    "ix_borrower_split_persona_lang",
    Borrower.dataset_split,
    Borrower.persona,
    Borrower.preferred_language,
)
