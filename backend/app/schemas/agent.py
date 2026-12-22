"""Pydantic v2 schemas for structured agent actions and conversations API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AgentActionType = Literal[
    "greet",
    "confirm_identity",
    "ask_verification",
    "disclose_emi",
    "request_payment",
    "confirm_payment_date",
    "handle_objection",
    "schedule_callback",
    "escalate",
    "close_conversation",
]

VALID_AGENT_ACTIONS: frozenset[str] = frozenset(
    {
        "greet",
        "confirm_identity",
        "ask_verification",
        "disclose_emi",
        "request_payment",
        "confirm_payment_date",
        "handle_objection",
        "schedule_callback",
        "escalate",
        "close_conversation",
    }
)


class AgentResponse(BaseModel):
    """Validated structured response emitted by the collections agent."""

    reply: str = Field(..., min_length=1, max_length=1200)
    action: AgentActionType
    parameters: dict[str, Any] = Field(default_factory=dict)
    end_conversation: bool = False


def get_agent_response_json_schema() -> dict[str, Any]:
    """Return Groq strict-mode compatible JSON schema for AgentResponse."""
    return {
        "name": "collections_agent_response",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "reply": {
                    "type": "string",
                    "description": (
                        "Natural, respectful spoken response in the borrower's language."
                    ),
                },
                "action": {
                    "type": "string",
                    "enum": sorted(VALID_AGENT_ACTIONS),
                    "description": "Next proposed workflow action.",
                },
                "parameters_json": {
                    "type": "string",
                    "description": "JSON-encoded object of optional parameters, e.g. '{}'.",
                },
                "end_conversation": {
                    "type": "boolean",
                    "description": "True if the agent proposes closing the conversation now.",
                },
            },
            "required": ["reply", "action", "parameters_json", "end_conversation"],
            "additionalProperties": False,
        },
    }


class ConversationCreateRequest(BaseModel):
    borrower_id: str = Field(..., min_length=2, max_length=32)
    prompt_version_id: str = Field(default="v1", min_length=1, max_length=32)
    mode: Literal["manual", "automated"] = "manual"
    mock_mode: bool | None = None
    max_turns: int | None = Field(default=None, ge=2, le=30)
    ignore_call_window: bool = False


class ManualMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sequence_number: int
    sender: str
    content: str
    action: str | None
    action_parameters: dict[str, Any] | None
    guardrail_blocked: bool
    original_blocked_content: str | None
    latency_ms: float | None
    stt_latency_ms: float | None
    tts_latency_ms: float | None
    created_at: datetime


class StateTransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sequence_number: int
    from_state: str
    to_state: str
    trigger_action: str
    reason: str
    created_at: datetime


class APIUsageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: str
    service: str
    provider: str
    model_name: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    status: str
    retry_count: int
    estimated_cost_usd: float | None
    pricing_note: str | None
    error_message: str | None
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    borrower_id: str
    experiment_id: str | None
    prompt_version_id: str
    mode: str
    is_mock: bool
    dataset_split: str
    language: str
    current_state: str
    execution_status: str
    connected: bool
    identity_verified: bool
    emi_disclosed: bool
    payment_requested: bool
    verification_attempts: int
    outcome: str | None
    promised_payment_date: date | None
    callback_requested: bool
    escalate: bool
    compliance_passed: bool | None
    failure_category: str | None
    infrastructure_error: str | None
    conversation_turns: int
    scheduled_call_at: datetime
    started_at: datetime
    ended_at: datetime | None


class ConversationDetailOut(ConversationSummaryOut):
    safety_events_json: list[dict[str, Any]]
    outcome_json: dict[str, Any] | None
    messages: list[MessageOut]
    state_transitions: list[StateTransitionOut]
    api_usage: list[APIUsageOut] = Field(default_factory=list)
