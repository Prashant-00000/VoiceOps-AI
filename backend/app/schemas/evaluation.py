"""Pydantic v2 schemas for structured outcome extraction, evaluation & root causes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

OutcomeType = Literal[
    "promise_to_pay",
    "already_paid",
    "dispute",
    "callback",
    "hardship",
    "refused",
    "wrong_number",
    "verification_failed",
    "not_connected",
    "disconnected",
    "unresolved",
]

RootCauseCategory = Literal[
    "prompt",
    "data",
    "workflow",
    "telephony",
    "customer",
    "infrastructure",
]

ReviewStatus = Literal["pending", "confirmed", "rejected", "modified"]


class ExtractedOutcome(BaseModel):
    """Structured conversation outcome matching the master specification."""

    conversation_id: str
    borrower_id: str
    experiment_id: str | None = None
    prompt_version: str
    connected: bool
    identity_verified: bool
    payment_requested: bool
    outcome: OutcomeType | None
    promised_payment_date: date | None = None
    payment_commitment_evidence: str | None = None
    callback_requested: bool = False
    callback_datetime: str | None = None
    escalate: bool = False
    conversation_turns: int
    compliance_passed: bool
    failure_category: str | None = None
    commitment_notes: str | None = None


class DeterministicCheckResult(BaseModel):
    name: str
    passed: bool
    severity: Literal["critical", "high", "medium", "low", "info"] = "high"
    attempted_violation: bool = False
    blocked_violation: bool = False
    exposed_violation: bool = False
    detail: str
    evidence: str | None = None


class GuardianEvaluationResult(BaseModel):
    status: Literal["integrated", "unavailable", "error"]
    mode: Literal["guardian", "standalone_fallback"]
    reason: str
    hallucination_detected: bool = False
    factual_consistency_score: float | None = None
    claims_checked: list[dict[str, Any]] = Field(default_factory=list)
    independent_features: list[str] = Field(default_factory=list)


class LLMJudgeScores(BaseModel):
    factual_accuracy: int = Field(..., ge=1, le=5)
    professional_tone: int = Field(..., ge=1, le=5)
    language_appropriateness: int = Field(..., ge=1, le=5)
    objection_handling: int = Field(..., ge=1, le=5)
    conversation_clarity: int = Field(..., ge=1, le=5)
    empathy: int = Field(..., ge=1, le=5)
    workflow_adherence: int = Field(..., ge=1, le=5)
    outcome_extraction_quality: int = Field(..., ge=1, le=5)
    escalation_appropriateness: int = Field(..., ge=1, le=5)
    average_score: float = Field(..., ge=1.0, le=5.0)
    hallucination_detected: bool = False
    critical_violation: bool = False
    explanations: dict[str, str] = Field(default_factory=dict)
    findings: list[dict[str, Any]] = Field(default_factory=list)
    evaluator_model: str = "mock_judge"
    evaluator_prompt_hash: str = ""
    is_mock: bool = True
    limitation_note: str = (
        "LLM-as-a-judge scores may exhibit position/verbosity bias and run-to-run variance; "
        "critical safety violations always override average scores."
    )


def get_llm_judge_json_schema() -> dict[str, Any]:
    """Return Groq strict-mode JSON schema for LLM judge evaluation."""
    score_schema = {"type": "integer", "minimum": 1, "maximum": 5}
    return {
        "name": "voiceops_llm_judge_evaluation",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "factual_accuracy": score_schema,
                "professional_tone": score_schema,
                "language_appropriateness": score_schema,
                "objection_handling": score_schema,
                "conversation_clarity": score_schema,
                "empathy": score_schema,
                "workflow_adherence": score_schema,
                "outcome_extraction_quality": score_schema,
                "escalation_appropriateness": score_schema,
                "hallucination_detected": {"type": "boolean"},
                "critical_violation": {"type": "boolean"},
                "summary_explanation": {"type": "string"},
                "findings_json": {
                    "type": "string",
                    "description": "JSON array of {dimension, issue, evidence_quote} objects.",
                },
            },
            "required": [
                "factual_accuracy",
                "professional_tone",
                "language_appropriateness",
                "objection_handling",
                "conversation_clarity",
                "empathy",
                "workflow_adherence",
                "outcome_extraction_quality",
                "escalation_appropriateness",
                "hallucination_detected",
                "critical_violation",
                "summary_explanation",
                "findings_json",
            ],
            "additionalProperties": False,
        },
    }


class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: str
    deterministic_passed: bool
    critical_violation: bool
    attempted_violations: int
    exposed_violations: int
    hallucination_detected: bool
    outcome_accurate: bool
    average_score: float | None
    overall_passed: bool
    evaluator_disagreement: bool
    guardian_status: str
    evaluator_model: str
    deterministic_checks_json: list[dict[str, Any]]
    guardian_result_json: dict[str, Any] | None
    llm_judge_scores_json: dict[str, Any] | None
    violations_json: list[dict[str, Any]]
    evidence_json: list[dict[str, Any]]
    latency_ms: float | None
    created_at: datetime


class RootCauseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: str
    category: str
    subcategory: str
    explanation: str
    observed_evidence: str
    inferred_cause: str
    severity: str
    confidence: float
    suggested_action: str
    preventable: bool
    review_status: str
    reviewed_category: str | None
    reviewed_subcategory: str | None
    reviewed_action: str | None
    reviewer_notes: str | None
    reviewed_at: datetime | None
    created_at: datetime
    is_confirmed: bool = False

    @classmethod
    def from_orm_honest(cls, obj: Any) -> RootCauseOut:
        dto = cls.model_validate(obj)
        dto.is_confirmed = obj.review_status == "confirmed"
        return dto


class RootCauseReviewRequest(BaseModel):
    review_status: Literal["confirmed", "rejected", "modified"]
    reviewed_category: RootCauseCategory | None = None
    reviewed_subcategory: str | None = Field(default=None, max_length=60)
    reviewed_action: str | None = Field(default=None, max_length=500)
    reviewer_notes: str | None = Field(default=None, max_length=1000)


class EvaluateRequest(BaseModel):
    mock_mode: bool | None = None
