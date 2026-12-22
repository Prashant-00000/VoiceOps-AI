"""Deterministic conversation state machine for VoiceOps AI.

The LLM proposes actions; this module strictly enforces allowed state
transitions, identity verification checks, and terminal states.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from app.core.exceptions import InvalidStateTransitionError


class ConversationState(StrEnum):
    # Linear happy-path states
    LEAD_CREATED = "lead_created"
    CONNECTION_ATTEMPTED = "connection_attempted"
    CONNECTED = "connected"
    IDENTITY_VERIFICATION = "identity_verification"
    IDENTITY_VERIFIED = "identity_verified"
    EMI_DISCLOSED = "emi_disclosed"
    PAYMENT_REQUESTED = "payment_requested"
    OUTCOME_RECORDED = "outcome_recorded"
    CONVERSATION_CLOSED = "conversation_closed"

    # Alternative terminal states
    NOT_CONNECTED = "not_connected"
    WRONG_NUMBER = "wrong_number"
    VERIFICATION_FAILED = "verification_failed"
    DISCONNECTED = "disconnected"
    CALLBACK_REQUESTED = "callback_requested"
    HUMAN_ESCALATION = "human_escalation"
    USER_REQUESTED_STOP = "user_requested_stop"
    INFRASTRUCTURE_ERROR = "infrastructure_error"


TERMINAL_STATES: frozenset[ConversationState] = frozenset(
    {
        ConversationState.CONVERSATION_CLOSED,
        ConversationState.NOT_CONNECTED,
        ConversationState.WRONG_NUMBER,
        ConversationState.VERIFICATION_FAILED,
        ConversationState.DISCONNECTED,
        ConversationState.CALLBACK_REQUESTED,
        ConversationState.HUMAN_ESCALATION,
        ConversationState.USER_REQUESTED_STOP,
        ConversationState.INFRASTRUCTURE_ERROR,
    }
)

# States in which loan/EMI info is strictly forbidden from entering LLM context
PRE_VERIFICATION_STATES: frozenset[ConversationState] = frozenset(
    {
        ConversationState.LEAD_CREATED,
        ConversationState.CONNECTION_ATTEMPTED,
        ConversationState.CONNECTED,
        ConversationState.IDENTITY_VERIFICATION,
        ConversationState.WRONG_NUMBER,
        ConversationState.VERIFICATION_FAILED,
        ConversationState.NOT_CONNECTED,
    }
)

ALLOWED_TRANSITIONS: dict[ConversationState, frozenset[ConversationState]] = {
    ConversationState.LEAD_CREATED: frozenset(
        {
            ConversationState.CONNECTION_ATTEMPTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.CONNECTION_ATTEMPTED: frozenset(
        {
            ConversationState.CONNECTED,
            ConversationState.NOT_CONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.CONNECTED: frozenset(
        {
            ConversationState.IDENTITY_VERIFICATION,
            ConversationState.WRONG_NUMBER,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.IDENTITY_VERIFICATION: frozenset(
        {
            ConversationState.IDENTITY_VERIFIED,
            ConversationState.VERIFICATION_FAILED,
            ConversationState.WRONG_NUMBER,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.IDENTITY_VERIFIED: frozenset(
        {
            ConversationState.EMI_DISCLOSED,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.EMI_DISCLOSED: frozenset(
        {
            ConversationState.PAYMENT_REQUESTED,
            ConversationState.OUTCOME_RECORDED,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.PAYMENT_REQUESTED: frozenset(
        {
            ConversationState.OUTCOME_RECORDED,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    ConversationState.OUTCOME_RECORDED: frozenset(
        {
            ConversationState.CONVERSATION_CLOSED,
            ConversationState.CALLBACK_REQUESTED,
            ConversationState.HUMAN_ESCALATION,
            ConversationState.USER_REQUESTED_STOP,
            ConversationState.DISCONNECTED,
            ConversationState.INFRASTRUCTURE_ERROR,
        }
    ),
    # Terminal states cannot transition anywhere
    ConversationState.CONVERSATION_CLOSED: frozenset(),
    ConversationState.NOT_CONNECTED: frozenset(),
    ConversationState.WRONG_NUMBER: frozenset(),
    ConversationState.VERIFICATION_FAILED: frozenset(),
    ConversationState.DISCONNECTED: frozenset(),
    ConversationState.CALLBACK_REQUESTED: frozenset(),
    ConversationState.HUMAN_ESCALATION: frozenset(),
    ConversationState.USER_REQUESTED_STOP: frozenset(),
    ConversationState.INFRASTRUCTURE_ERROR: frozenset(),
}

# Permitted agent actions per state (defense-in-depth alongside ALLOWED_TRANSITIONS)
ALLOWED_ACTIONS_BY_STATE: dict[ConversationState, frozenset[str]] = {
    ConversationState.CONNECTED: frozenset(
        {"greet", "confirm_identity", "ask_verification", "schedule_callback",
         "escalate", "close_conversation"}
    ),
    ConversationState.IDENTITY_VERIFICATION: frozenset(
        {"ask_verification", "confirm_identity", "schedule_callback",
         "escalate", "close_conversation"}
    ),
    ConversationState.IDENTITY_VERIFIED: frozenset(
        {"disclose_emi", "schedule_callback", "escalate", "close_conversation"}
    ),
    ConversationState.EMI_DISCLOSED: frozenset(
        {"request_payment", "handle_objection", "confirm_payment_date",
         "schedule_callback", "escalate", "close_conversation"}
    ),
    ConversationState.PAYMENT_REQUESTED: frozenset(
        {"request_payment", "handle_objection", "confirm_payment_date",
         "schedule_callback", "escalate", "close_conversation"}
    ),
    ConversationState.OUTCOME_RECORDED: frozenset(
        {"confirm_payment_date", "schedule_callback", "escalate", "close_conversation"}
    ),
}

YEAR_PATTERN = re.compile(r"\b(19[5-9]\d|20[0-2]\d)\b")


def extract_birth_year_candidate(text: str) -> int | None:
    """Extract a plausible 4-digit birth year from borrower input."""
    match = YEAR_PATTERN.search(text)
    if not match:
        return None
    return int(match.group(1))


def verify_birth_year(user_text: str, expected_birth_year: int) -> tuple[bool, int | None]:
    """Backend-enforced identity check against the borrower's dummy birth year."""
    candidate = extract_birth_year_candidate(user_text)
    if candidate is None:
        return False, None
    return candidate == expected_birth_year, candidate


@dataclass
class TransitionRecord:
    sequence_number: int
    from_state: str
    to_state: str
    trigger_action: str
    reason: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class ConversationStateMachine:
    """Stateful controller enforcing valid conversation transitions."""

    current_state: ConversationState = ConversationState.LEAD_CREATED
    max_turns: int = 12
    max_verification_attempts: int = 2
    turns_completed: int = 0
    verification_attempts: int = 0
    identity_verified: bool = False
    emi_disclosed: bool = False
    payment_requested: bool = False
    history: list[TransitionRecord] = field(default_factory=list)

    @property
    def is_terminal(self) -> bool:
        return self.current_state in TERMINAL_STATES

    @property
    def can_disclose_loan_info(self) -> bool:
        return self.identity_verified and self.current_state not in PRE_VERIFICATION_STATES

    def can_transition_to(self, target: ConversationState) -> bool:
        return target in ALLOWED_TRANSITIONS.get(self.current_state, frozenset())

    def is_action_allowed(self, action: str) -> bool:
        if self.is_terminal:
            return False
        allowed = ALLOWED_ACTIONS_BY_STATE.get(self.current_state, frozenset())
        return action in allowed

    def transition(
        self, target: ConversationState, trigger_action: str, reason: str = ""
    ) -> TransitionRecord:
        """Transition to `target` or raise InvalidStateTransitionError."""
        if not self.can_transition_to(target):
            raise InvalidStateTransitionError(
                self.current_state.value, target.value, trigger_action
            )
        prev = self.current_state
        self.current_state = target

        if target == ConversationState.IDENTITY_VERIFIED:
            self.identity_verified = True
        elif target == ConversationState.EMI_DISCLOSED:
            self.emi_disclosed = True
        elif target == ConversationState.PAYMENT_REQUESTED:
            self.payment_requested = True

        record = TransitionRecord(
            sequence_number=len(self.history) + 1,
            from_state=prev.value,
            to_state=target.value,
            trigger_action=trigger_action,
            reason=reason,
        )
        self.history.append(record)
        return record
