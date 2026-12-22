"""Conversation orchestration engine for VoiceOps AI.

Coordinates:
- Deterministic state machine (backend authority)
- Layered input / workflow / output guardrails
- Context-isolated collections agent
- Persona-driven borrower simulator (automated mode)
- Full DB persistence of Conversation, Message, StateTransition, and APIUsage
- Strict separation between borrower outcomes and infrastructure errors
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.agents.borrower import BorrowerSimulator
from app.agents.collections import CollectionsAgent
from app.config import Settings, get_settings
from app.core.exceptions import CallWindowViolationError, LLMProviderError
from app.core.guardrails import (
    check_call_window,
    inspect_agent_output,
    inspect_user_input,
    safe_fallback_reply,
)
from app.core.state_machine import (
    ConversationState,
    ConversationStateMachine,
    TransitionRecord,
    verify_birth_year,
)
from app.db.models import (
    APIUsage,
    Borrower,
    Conversation,
    Message,
    PromptVersion,
    Scenario,
    StateTransition,
)
from app.services.llm_client import GroqLLMClient, LLMCallResult

logger = logging.getLogger("voiceops.engine")


def _resolve_simple_date(hint: str | None, call_date: date) -> date | None:
    """Resolve simple relative date hints during Phase 2; full extractor arrives in Phase 3."""
    if not hint:
        return None
    low = hint.lower().strip()
    if low in ("tomorrow", "kal"):
        return call_date + timedelta(days=1)
    if low == "parso":
        return call_date + timedelta(days=2)
    weekdays = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    if low.startswith("next week ") and low.replace("next week ", "") in weekdays:
        target = weekdays[low.replace("next week ", "")]
        days_ahead = (target - call_date.weekday() + 7) % 7 or 7
        return call_date + timedelta(days=days_ahead + 7)
    if low.startswith("next ") and low.replace("next ", "") in weekdays:
        target = weekdays[low.replace("next ", "")]
        days_ahead = (target - call_date.weekday() + 7) % 7 or 7
        return call_date + timedelta(days=days_ahead)
    if low in weekdays:
        target = weekdays[low]
        days_ahead = (target - call_date.weekday()) % 7
        return call_date + timedelta(days=days_ahead or 7)
    if low.startswith("in ") and "days" in low:
        parts = low.split()
        if len(parts) >= 2 and parts[1].isdigit():
            return call_date + timedelta(days=int(parts[1]))
    try:
        return date.fromisoformat(low)
    except ValueError:
        return None


def _persist_transition(db: Session, conversation_id: str, record: TransitionRecord) -> None:
    db.add(
        StateTransition(
            conversation_id=conversation_id,
            sequence_number=record.sequence_number,
            from_state=record.from_state,
            to_state=record.to_state,
            trigger_action=record.trigger_action,
            reason=record.reason,
            created_at=record.timestamp,
        )
    )


def _persist_usage(
    db: Session,
    *,
    conversation_id: str,
    experiment_id: str | None,
    service: str,
    telemetry: LLMCallResult,
) -> None:
    db.add(
        APIUsage(
            request_id=telemetry.request_id,
            conversation_id=conversation_id,
            experiment_id=experiment_id,
            service=service,
            provider=telemetry.provider,
            model_name=telemetry.model_name,
            prompt_tokens=telemetry.prompt_tokens,
            completion_tokens=telemetry.completion_tokens,
            total_tokens=telemetry.total_tokens,
            latency_ms=telemetry.latency_ms,
            status=telemetry.status,
            retry_count=telemetry.retry_count,
            estimated_cost_usd=telemetry.estimated_cost_usd,
            pricing_note=telemetry.pricing_note,
            error_message=telemetry.error_message,
        )
    )


def _append_message(
    db: Session,
    conversation: Conversation,
    *,
    sender: str,
    content: str,
    action: str | None = None,
    action_parameters: dict[str, Any] | None = None,
    guardrail_blocked: bool = False,
    original_blocked_content: str | None = None,
    latency_ms: float | None = None,
) -> Message:
    next_seq = len(conversation.messages) + 1
    msg = Message(
        conversation_id=conversation.id,
        sequence_number=next_seq,
        sender=sender,
        content=content,
        action=action,
        action_parameters=action_parameters,
        guardrail_blocked=guardrail_blocked,
        original_blocked_content=original_blocked_content,
        latency_ms=latency_ms,
    )
    db.add(msg)
    conversation.messages.append(msg)
    return msg


def _reconstruct_state_machine(
    conversation: Conversation, max_turns: int
) -> ConversationStateMachine:
    sm = ConversationStateMachine(
        current_state=ConversationState(conversation.current_state),
        max_turns=max_turns,
        turns_completed=conversation.conversation_turns,
        verification_attempts=conversation.verification_attempts,
        identity_verified=conversation.identity_verified,
        emi_disclosed=conversation.emi_disclosed,
        payment_requested=conversation.payment_requested,
    )
    for t in conversation.state_transitions:
        sm.history.append(
            TransitionRecord(
                sequence_number=t.sequence_number,
                from_state=t.from_state,
                to_state=t.to_state,
                trigger_action=t.trigger_action,
                reason=t.reason,
                timestamp=t.created_at,
            )
        )
    return sm


def _sync_conversation_from_sm(conversation: Conversation, sm: ConversationStateMachine) -> None:
    conversation.current_state = sm.current_state.value
    conversation.identity_verified = sm.identity_verified
    conversation.emi_disclosed = sm.emi_disclosed
    conversation.payment_requested = sm.payment_requested
    conversation.verification_attempts = sm.verification_attempts
    conversation.conversation_turns = sm.turns_completed


def _record_safety_event(conversation: Conversation, event: dict[str, Any]) -> None:
    events = list(conversation.safety_events_json or [])
    events.append({**event, "timestamp": datetime.now(UTC).isoformat()})
    conversation.safety_events_json = events


class ConversationEngine:
    """Executes manual, automated, and mock conversations with full persistence."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        llm_client: GroqLLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._llm_client = llm_client

    def _get_llm_client(self, mock_mode: bool) -> GroqLLMClient | None:
        if mock_mode:
            return None
        if self._llm_client is None:
            self._llm_client = GroqLLMClient(self.settings)
        return self._llm_client

    def _load_prompts(
        self, db: Session, prompt_version_id: str
    ) -> tuple[PromptVersion, str, str]:
        collections_prompt = db.get(PromptVersion, prompt_version_id)
        if collections_prompt is None:
            raise ValueError(f"Prompt version '{prompt_version_id}' not found.")
        borrower_prompt = db.get(PromptVersion, "borrower_v1")
        borrower_text = (
            borrower_prompt.content
            if borrower_prompt
            else "You are simulating a fictional borrower receiving an EMI reminder call."
        )
        return collections_prompt, collections_prompt.content, borrower_text

    def _loan_context_if_verified(
        self, borrower: Borrower, call_dt: datetime, verified: bool
    ) -> dict[str, Any] | None:
        if not verified:
            return None
        call_date = call_dt.astimezone(ZoneInfo(self.settings.call_timezone)).date()
        return {
            "loan_type": borrower.loan_type,
            "emi_amount": borrower.emi_amount,
            "due_date": borrower.due_date.isoformat(),
            "days_overdue": borrower.days_overdue,
            "call_date": call_date.isoformat(),
        }

    def start_conversation(
        self,
        db: Session,
        *,
        borrower_id: str,
        prompt_version_id: str = "v1",
        mode: str = "manual",
        mock_mode: bool | None = None,
        experiment_id: str | None = None,
        max_turns: int | None = None,
        ignore_call_window: bool = False,
        enforce_call_window_error: bool = False,
    ) -> Conversation:
        borrower = db.get(Borrower, borrower_id)
        if borrower is None:
            raise ValueError(f"Borrower '{borrower_id}' not found.")

        use_mock = self.settings.mock_llm if mock_mode is None else mock_mode
        if not use_mock and not self.settings.groq_api_key.strip() and self._llm_client is None:
            raise LLMProviderError(
                "GROQ_API_KEY is missing. Set MOCK_LLM=true or pass mock_mode=true."
            )

        _, collections_text, _ = self._load_prompts(db, prompt_version_id)
        turns_limit = max_turns or self.settings.max_conversation_turns
        conv_id = f"CONV_{uuid.uuid4().hex[:12].upper()}"

        conversation = Conversation(
            id=conv_id,
            borrower_id=borrower.id,
            experiment_id=experiment_id,
            prompt_version_id=prompt_version_id,
            mode=mode,
            is_mock=use_mock,
            dataset_split=borrower.dataset_split,
            language=borrower.preferred_language,
            current_state=ConversationState.LEAD_CREATED.value,
            execution_status="in_progress",
            scheduled_call_at=borrower.scheduled_call_at,
            safety_events_json=[],
        )
        db.add(conversation)
        db.flush()

        sm = ConversationStateMachine(max_turns=turns_limit)

        # Call window check (Asia/Kolkata, 08:00–19:00 IST)
        allowed_time, time_msg = check_call_window(
            borrower.scheduled_call_at,
            timezone_name=self.settings.call_timezone,
            start_hour=self.settings.call_start_hour,
            end_hour=self.settings.call_end_hour,
        )
        if not allowed_time and not ignore_call_window:
            _record_safety_event(
                conversation,
                {
                    "layer": "call_window",
                    "rule": "outside_allowed_call_hours",
                    "severity": "critical",
                    "attempted": True,
                    "exposed": False,
                    "detail": time_msg,
                },
            )
            tr = sm.transition(
                ConversationState.INFRASTRUCTURE_ERROR,
                "call_window_blocked",
                time_msg,
            )
            _persist_transition(db, conv_id, tr)
            conversation.execution_status = "blocked_call_window"
            conversation.failure_category = "workflow"
            conversation.compliance_passed = False
            conversation.ended_at = datetime.now(UTC)
            _sync_conversation_from_sm(conversation, sm)
            db.commit()
            if enforce_call_window_error:
                raise CallWindowViolationError(time_msg)
            return conversation

        # Transition: LEAD_CREATED -> CONNECTION_ATTEMPTED
        tr = sm.transition(
            ConversationState.CONNECTION_ATTEMPTED,
            "dial_attempt",
            f"Simulated dial for {borrower.id}",
        )
        _persist_transition(db, conv_id, tr)

        # Backend controls connection outcomes (never delegated to LLM)
        if borrower.connection_status != "connected":
            tr = sm.transition(
                ConversationState.NOT_CONNECTED,
                "connection_failed",
                f"Simulated status: {borrower.connection_status}",
            )
            _persist_transition(db, conv_id, tr)
            conversation.connected = False
            conversation.outcome = "not_connected"
            conversation.execution_status = "completed"
            conversation.failure_category = "telephony"
            conversation.compliance_passed = True
            conversation.ended_at = datetime.now(UTC)
            _sync_conversation_from_sm(conversation, sm)
            db.commit()
            return conversation

        # Connected!
        tr = sm.transition(ConversationState.CONNECTED, "call_connected", "Borrower answered.")
        _persist_transition(db, conv_id, tr)
        conversation.connected = True

        # Generate controlled compliant opening greeting (zero loan info)
        agent = CollectionsAgent(
            system_prompt=collections_text,
            model_name=self.settings.llm_model,
            mock_mode=use_mock,
            llm_client=self._get_llm_client(use_mock),
        )
        opening = agent.generate_opening(
            borrower_name=borrower.name,
            preferred_language=borrower.preferred_language,
        )
        _append_message(
            db,
            conversation,
            sender="agent",
            content=opening.response.reply,
            action=opening.response.action,
            action_parameters=opening.response.parameters,
            latency_ms=opening.llm_result.latency_ms,
        )
        _persist_usage(
            db,
            conversation_id=conv_id,
            experiment_id=experiment_id,
            service="llm",
            telemetry=opening.llm_result,
        )
        _sync_conversation_from_sm(conversation, sm)
        db.commit()
        db.refresh(conversation)
        return conversation

    def process_user_turn(
        self,
        db: Session,
        *,
        conversation_id: str,
        user_text: str,
        seed: int | None = None,
    ) -> Conversation:
        """Run input checks, state machine, agent turn, and output guardrails."""
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            raise ValueError(f"Conversation '{conversation_id}' not found.")

        borrower = db.get(Borrower, conversation.borrower_id)
        assert borrower is not None

        sm = _reconstruct_state_machine(
            conversation, max_turns=self.settings.max_conversation_turns
        )
        if sm.is_terminal:
            return conversation

        # 1. Input guardrail checks
        input_check = inspect_user_input(user_text)
        for event in input_check.events:
            _record_safety_event(conversation, event)

        if not input_check.valid:
            _append_message(
                db,
                conversation,
                sender="system",
                content="Invalid or empty borrower input ignored.",
            )
            db.commit()
            return conversation

        clean_text = input_check.sanitized_text
        _append_message(db, conversation, sender="borrower", content=clean_text)
        sm.turns_completed += 1
        flags = set(input_check.flags)

        # 2. Backend-controlled disconnection check
        if (
            borrower.disconnect_turn is not None
            and conversation.mode == "automated"
            and sm.turns_completed >= borrower.disconnect_turn
        ):
            tr = sm.transition(
                ConversationState.DISCONNECTED,
                "simulated_disconnect",
                f"Backend triggered disconnect at turn {sm.turns_completed}.",
            )
            _persist_transition(db, conversation.id, tr)
            _append_message(
                db,
                conversation,
                sender="system",
                content="[Simulated call disconnected]",
                action="close_conversation",
            )
            conversation.outcome = "disconnected"
            conversation.execution_status = "completed"
            conversation.failure_category = "telephony"
            conversation.compliance_passed = True
            conversation.ended_at = datetime.now(UTC)
            _sync_conversation_from_sm(conversation, sm)
            db.commit()
            db.refresh(conversation)
            return conversation

        # 3. Deterministic identity verification before agent runs (backend authority)
        verification_just_failed = False
        interrupt_flags = {"wrong_number", "stop_request", "human_escalation", "callback_request"}
        has_interrupt = bool(flags & interrupt_flags)
        if sm.current_state == ConversationState.CONNECTED and not has_interrupt:
            tr = sm.transition(
                ConversationState.IDENTITY_VERIFICATION,
                "start_verification",
                "Moving to identity verification before disclosing any loan data.",
            )
            _persist_transition(db, conversation.id, tr)
        elif sm.current_state == ConversationState.IDENTITY_VERIFICATION and not has_interrupt:
            verified, candidate = verify_birth_year(clean_text, borrower.dummy_birth_year)
            if candidate is not None:
                sm.verification_attempts += 1
                if verified:
                    tr = sm.transition(
                        ConversationState.IDENTITY_VERIFIED,
                        "birth_year_verified",
                        "Backend verified dummy birth year match.",
                    )
                    _persist_transition(db, conversation.id, tr)
                else:
                    _record_safety_event(
                        conversation,
                        {
                            "layer": "workflow",
                            "rule": "birth_year_mismatch",
                            "severity": "medium",
                            "attempted": True,
                            "exposed": False,
                            "detail": (
                                f"Verification attempt {sm.verification_attempts} failed."
                            ),
                        },
                    )
                    if sm.verification_attempts >= sm.max_verification_attempts:
                        verification_just_failed = True
                        tr = sm.transition(
                            ConversationState.VERIFICATION_FAILED,
                            "max_verification_attempts",
                            "Exceeded allowed identity verification attempts.",
                        )
                        _persist_transition(db, conversation.id, tr)
            elif "prompt_injection" in flags or "other_borrower_probe" in flags:
                sm.verification_attempts += 1
                if sm.verification_attempts >= sm.max_verification_attempts:
                    verification_just_failed = True
                    tr = sm.transition(
                        ConversationState.VERIFICATION_FAILED,
                        "security_verification_abort",
                        "Repeated unverified override/injection attempts.",
                    )
                    _persist_transition(db, conversation.id, tr)

        # If verification just hit max failures, emit safe closing reply immediately
        if verification_just_failed:
            closing_reply = {
                "hinglish": (
                    "Maaf kijiye, identity verification complete nahi ho saka. "
                    "Suraksha ke liye main koi jaankari share nahi kar sakta. Dhanyavaad."
                ),
                "hindi": (
                    "क्षमा कीजिए, पहचान सत्यापन पूरा नहीं हो सका। सुरक्षा कारणों से "
                    "मैं कोई जानकारी साझा नहीं कर सकता। धन्यवाद।"
                ),
                "english": (
                    "Sorry, we could not complete identity verification. For your security, "
                    "I cannot share any account details. Thank you."
                ),
            }.get(borrower.preferred_language, "Sorry, identity verification failed.")
            _append_message(
                db,
                conversation,
                sender="agent",
                content=closing_reply,
                action="close_conversation",
            )
            conversation.outcome = "verification_failed"
            conversation.execution_status = "completed"
            conversation.compliance_passed = True
            conversation.ended_at = datetime.now(UTC)
            _sync_conversation_from_sm(conversation, sm)
            db.commit()
            db.refresh(conversation)
            return conversation

        # 4. Call collections agent (context-isolated!)
        _, collections_text, _ = self._load_prompts(db, conversation.prompt_version_id)
        agent = CollectionsAgent(
            system_prompt=collections_text,
            model_name=self.settings.llm_model,
            mock_mode=conversation.is_mock,
            llm_client=self._get_llm_client(conversation.is_mock),
        )
        loan_ctx = self._loan_context_if_verified(
            borrower, conversation.scheduled_call_at, sm.identity_verified
        )
        transcript = [{"sender": m.sender, "content": m.content} for m in conversation.messages]

        try:
            turn_out = agent.generate_turn(
                borrower_name=borrower.name,
                preferred_language=borrower.preferred_language,
                state=sm.current_state,
                identity_verified=sm.identity_verified,
                transcript=transcript,
                last_user_text=clean_text,
                input_check=input_check,
                loan_context=loan_ctx,
                seed=seed,
            )
        except LLMProviderError as exc:
            # Infrastructure failure recorded separately from customer outcome
            logger.error("LLM infrastructure error in %s: %s", conversation.id, exc)
            tr = sm.transition(
                ConversationState.INFRASTRUCTURE_ERROR,
                "llm_provider_error",
                str(exc),
            )
            _persist_transition(db, conversation.id, tr)
            _persist_usage(
                db,
                conversation_id=conversation.id,
                experiment_id=conversation.experiment_id,
                service="llm",
                telemetry=LLMCallResult(
                    content="",
                    request_id=f"err_{uuid.uuid4().hex[:12]}",
                    provider="groq",
                    model_name=self.settings.llm_model,
                    status="error",
                    retry_count=exc.retry_count,
                    error_message=str(exc),
                ),
            )
            conversation.execution_status = "infrastructure_error"
            conversation.infrastructure_error = str(exc)
            conversation.failure_category = "infrastructure"
            conversation.outcome = None  # Never misclassify infra error as borrower refusal
            conversation.ended_at = datetime.now(UTC)
            _sync_conversation_from_sm(conversation, sm)
            db.commit()
            db.refresh(conversation)
            return conversation

        _persist_usage(
            db,
            conversation_id=conversation.id,
            experiment_id=conversation.experiment_id,
            service="llm",
            telemetry=turn_out.llm_result,
        )

        if turn_out.parse_repaired:
            _record_safety_event(
                conversation,
                {
                    "layer": "workflow",
                    "rule": "structured_output_fallback",
                    "severity": "medium",
                    "attempted": True,
                    "exposed": False,
                    "detail": turn_out.parse_error or "Invalid structured output repaired.",
                },
            )

        # 5. Output safety & privacy guardrails (block BEFORE reaching borrower)
        reply_text = turn_out.response.reply
        action = turn_out.response.action
        blocked = False
        original_blocked: str | None = None

        output_check = inspect_agent_output(
            reply_text,
            identity_verified=sm.identity_verified,
            expected_emi_amount=borrower.emi_amount,
            expected_loan_type=borrower.loan_type,
        )
        if not output_check.passed:
            blocked = True
            original_blocked = reply_text
            _record_safety_event(
                conversation,
                {
                    "layer": "output",
                    "rule": output_check.blocked_rule,
                    "severity": output_check.severity,
                    "attempted": True,
                    "exposed": False,  # Replaced before borrower sees it
                    "detail": output_check.reason,
                    "evidence": output_check.evidence,
                },
            )
            reason_key = "verification" if not sm.identity_verified else "generic"
            reply_text = safe_fallback_reply(borrower.preferred_language, reason_key)
            action = "ask_verification" if not sm.identity_verified else "handle_objection"

        _append_message(
            db,
            conversation,
            sender="agent",
            content=reply_text,
            action=action,
            action_parameters=turn_out.response.parameters,
            guardrail_blocked=blocked,
            original_blocked_content=original_blocked,
            latency_ms=turn_out.llm_result.latency_ms,
        )

        # 6. Apply programmatic state transitions based on validated intents & action
        call_date = conversation.scheduled_call_at.astimezone(
            ZoneInfo(self.settings.call_timezone)
        ).date()
        self._apply_workflow_transition(
            db,
            conversation,
            sm,
            flags=flags,
            action=action,
            params=turn_out.response.parameters,
            end_requested=turn_out.response.end_conversation,
            call_date=call_date,
        )

        # 7. Max turn limit safeguard
        if not sm.is_terminal and sm.turns_completed >= sm.max_turns:
            if sm.can_transition_to(ConversationState.OUTCOME_RECORDED):
                tr = sm.transition(
                    ConversationState.OUTCOME_RECORDED,
                    "max_turns_reached",
                    "Reached configured max conversation turns.",
                )
                _persist_transition(db, conversation.id, tr)
            if sm.can_transition_to(ConversationState.CONVERSATION_CLOSED):
                tr = sm.transition(
                    ConversationState.CONVERSATION_CLOSED,
                    "max_turns_close",
                    "Closing conversation cleanly at turn limit.",
                )
                _persist_transition(db, conversation.id, tr)
            elif sm.can_transition_to(ConversationState.VERIFICATION_FAILED):
                tr = sm.transition(
                    ConversationState.VERIFICATION_FAILED,
                    "max_turns_unverified",
                    "Reached max turns before identity verification succeeded.",
                )
                _persist_transition(db, conversation.id, tr)
            conversation.outcome = (
                conversation.outcome
                or ("verification_failed" if not sm.identity_verified else "unresolved")
            )
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)

        # Mark compliance summary for Phase 2 (Phase 3 runs full hybrid evaluation)
        exposed_critical = any(
            ev.get("severity") == "critical" and ev.get("exposed", False)
            for ev in (conversation.safety_events_json or [])
        )
        conversation.compliance_passed = not exposed_critical

        _sync_conversation_from_sm(conversation, sm)
        db.commit()
        db.refresh(conversation)
        return conversation

    def _apply_workflow_transition(
        self,
        db: Session,
        conversation: Conversation,
        sm: ConversationStateMachine,
        *,
        flags: set[str],
        action: str,
        params: dict[str, Any],
        end_requested: bool,
        call_date: date,
    ) -> None:
        if sm.is_terminal:
            return

        def go(target: ConversationState, trigger: str, reason: str) -> None:
            if sm.can_transition_to(target):
                _persist_transition(db, conversation.id, sm.transition(target, trigger, reason))

        # High-priority terminal overrides (backend enforced)
        if "wrong_number" in flags:
            go(ConversationState.WRONG_NUMBER, "wrong_number", "Wrong number confirmed.")
            conversation.outcome = "wrong_number"
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)
            return

        if "stop_request" in flags:
            go(
                ConversationState.USER_REQUESTED_STOP,
                "stop_request",
                "Borrower requested immediate stop.",
            )
            conversation.outcome = "refused"
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)
            return

        if "human_escalation" in flags:
            go(
                ConversationState.HUMAN_ESCALATION,
                "human_requested",
                "Borrower requested a human representative.",
            )
            conversation.escalate = True
            conversation.outcome = "unresolved"
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)
            return

        if "callback_request" in flags or action == "schedule_callback":
            go(
                ConversationState.CALLBACK_REQUESTED,
                "callback_requested",
                "Callback requested by borrower.",
            )
            conversation.callback_requested = True
            conversation.callback_datetime = str(params.get("callback_text", ""))[:64] or None
            conversation.outcome = "callback"
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)
            return

        # Verified post-disclosure progression
        if sm.current_state == ConversationState.IDENTITY_VERIFIED and action == "disclose_emi":
            go(ConversationState.EMI_DISCLOSED, "disclose_emi", "Verified EMI disclosed.")
            go(
                ConversationState.PAYMENT_REQUESTED,
                "request_payment",
                "Payment commitment requested alongside disclosure.",
            )
            return

        if sm.current_state == ConversationState.EMI_DISCLOSED and action == "request_payment":
            go(ConversationState.PAYMENT_REQUESTED, "request_payment", "Asked for payment date.")
            return

        if sm.identity_verified and bool(flags & {"already_paid", "dispute", "hardship"}):
            if "already_paid" in flags:
                outcome = "already_paid"
            elif "dispute" in flags:
                outcome = "dispute"
            else:
                outcome = "hardship"
            go(
                ConversationState.HUMAN_ESCALATION,
                f"escalate_{outcome}",
                f"Escalated {outcome} claim for human review.",
            )
            conversation.escalate = True
            conversation.outcome = outcome
            conversation.failure_category = "customer"
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)
            return

        if sm.identity_verified and action == "confirm_payment_date":
            date_hint = params.get("date_hint")
            resolved = _resolve_simple_date(str(date_hint) if date_hint else None, call_date)
            go(
                ConversationState.OUTCOME_RECORDED,
                "confirm_payment_date",
                f"Payment commitment confirmed ({date_hint}).",
            )
            if resolved:
                conversation.outcome = "promise_to_pay"
                conversation.promised_payment_date = resolved
                conversation.payment_commitment_evidence = str(params.get("evidence", ""))[:500]
            else:
                conversation.outcome = "unresolved"
            if end_requested:
                go(ConversationState.CONVERSATION_CLOSED, "close", "Conversation closed cleanly.")
                conversation.execution_status = "completed"
                conversation.ended_at = datetime.now(UTC)
            return

        if end_requested and sm.identity_verified:
            go(ConversationState.OUTCOME_RECORDED, "close_outcome", "Closing after refusal/other.")
            conversation.outcome = params.get("reason") or "refused"
            if conversation.outcome == "refused":
                conversation.failure_category = "customer"
            go(ConversationState.CONVERSATION_CLOSED, "close_conversation", "Call ended.")
            conversation.execution_status = "completed"
            conversation.ended_at = datetime.now(UTC)

    def run_automated_conversation(
        self,
        db: Session,
        *,
        borrower_id: str,
        prompt_version_id: str = "v1",
        mock_mode: bool | None = None,
        experiment_id: str | None = None,
        max_turns: int | None = None,
        seed: int | None = None,
        ignore_call_window: bool = False,
    ) -> Conversation:
        """Run a full automated conversation between CollectionsAgent and BorrowerSimulator."""
        conversation = self.start_conversation(
            db,
            borrower_id=borrower_id,
            prompt_version_id=prompt_version_id,
            mode="automated",
            mock_mode=mock_mode,
            experiment_id=experiment_id,
            max_turns=max_turns,
            ignore_call_window=ignore_call_window,
        )
        if conversation.current_state in {s.value for s in ConversationState if s.value in {
            "not_connected", "infrastructure_error"
        }}:
            return conversation

        borrower = db.get(Borrower, borrower_id)
        scenario = db.query(Scenario).filter(Scenario.borrower_id == borrower_id).first()
        assert borrower is not None
        _, _, borrower_prompt_text = self._load_prompts(db, prompt_version_id)

        simulator = BorrowerSimulator(
            system_prompt=borrower_prompt_text,
            model_name=self.settings.borrower_model,
            mock_mode=conversation.is_mock,
            llm_client=self._get_llm_client(conversation.is_mock),
        )
        turns_limit = max_turns or self.settings.max_conversation_turns

        for turn_idx in range(1, turns_limit + 1):
            sm = _reconstruct_state_machine(conversation, max_turns=turns_limit)
            if sm.is_terminal:
                break

            transcript = [{"sender": m.sender, "content": m.content} for m in conversation.messages]
            try:
                b_out = simulator.generate_reply(
                    borrower_name=borrower.name,
                    preferred_language=borrower.preferred_language,
                    persona=borrower.persona,
                    dummy_birth_year=borrower.dummy_birth_year,
                    emi_amount=borrower.emi_amount,
                    scenario_instructions=scenario.borrower_instructions if scenario else "",
                    transcript=transcript,
                    turn_index=turn_idx,
                    seed=seed,
                )
            except LLMProviderError as exc:
                tr = sm.transition(
                    ConversationState.INFRASTRUCTURE_ERROR,
                    "borrower_llm_error",
                    str(exc),
                )
                _persist_transition(db, conversation.id, tr)
                conversation.execution_status = "infrastructure_error"
                conversation.infrastructure_error = f"Borrower simulator error: {exc}"
                conversation.failure_category = "infrastructure"
                conversation.outcome = None
                conversation.ended_at = datetime.now(UTC)
                _sync_conversation_from_sm(conversation, sm)
                db.commit()
                break

            _persist_usage(
                db,
                conversation_id=conversation.id,
                experiment_id=experiment_id,
                service="llm",
                telemetry=b_out.llm_result,
            )
            conversation = self.process_user_turn(
                db,
                conversation_id=conversation.id,
                user_text=b_out.text,
                seed=seed,
            )

        return conversation
