"""Structured outcome extractor with relative date & commitment-evidence validation.

Key guarantees:
- Resolves relative dates (Friday, tomorrow, kal, parso, next week Friday, in N days)
  against the simulated call date in Asia/Kolkata timezone.
- Tracks withdrawn and changed commitments chronologically (final statement wins).
- Requires an explicit borrower commitment + exact supporting quote from transcript.
- Rejects ambiguous dates ('maybe someday', 'next month sometime') as 'unresolved'.
- Never treats a promise to pay as actual payment.
- Keeps infrastructure errors strictly separate (outcome=None, failure_category='infrastructure').
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.guardrails import inspect_user_input
from app.db.models import Borrower, Conversation, Message
from app.schemas.evaluation import ExtractedOutcome, OutcomeType

WEEKDAYS = {
    "monday": 0,
    "somwar": 0,
    "सोमवार": 0,
    "tuesday": 1,
    "mangalwar": 1,
    "मंगलवार": 1,
    "wednesday": 2,
    "budhwar": 2,
    "बुधवार": 2,
    "thursday": 3,
    "guruwar": 3,
    "गुरुवार": 3,
    "friday": 4,
    "shukrawar": 4,
    "शुक्रवार": 4,
    "saturday": 5,
    "shaniwar": 5,
    "शनिवार": 5,
    "sunday": 6,
    "raviwar": 6,
    "रविवार": 6,
}

COMMITMENT_VERBS = re.compile(
    r"\b(will\s+pay|can\s+(make\s+the\s+)?pay(ment)?|i'?ll\s+pay|pay\s+kar|payment\s+kar|"
    r"kar\s+(dunga|dungi|sakta|sakti|denge)|change\s+(it|my\s+commitment)\s+to|"
    r"please\s+change|paid\s+by|bhej\s+dunga)\b|भुगतान\s*कर|दूँगा|दूँगी|कर\s*दीजिए",
    re.IGNORECASE,
)

WITHDRAWAL_PATTERNS = re.compile(
    r"\b(not\s+sure|maybe|cannot\s+commit|can'?t\s+promise|cancel\s+(that|my)\s+commitment|"
    r"withdraw|nahi\s+ho\s+payega\s*$|pata\s+nahi|someday|later\s+sometime|"
    r"next\s+month\s+sometime|don'?t\s+know\s+when)\b|पता\s*नहीं|निश्चित\s*नहीं",
    re.IGNORECASE,
)

REFUSAL_PATTERNS = re.compile(
    r"\b(cannot\s+pay|can'?t\s+pay|won'?t\s+pay|refuse|nahi\s+de\s+sakta|nahi\s+kar\s+sakta)\b|"
    r"भुगतान\s*नहीं\s*कर\s*सकता",
    re.IGNORECASE,
)

AMBIGUOUS_DATE_PATTERNS = re.compile(
    r"\b(maybe|sometime|next\s+month\s+sometime|soon|as\s+soon\s+as\s+possible|jab\s+paise|"
    r"jald\s+hi|kabhi\s+bhi|not\s+sure\s+about\s+the\s+(exact\s+)?date)\b",
    re.IGNORECASE,
)


def resolve_relative_date(text: str, call_date: date) -> tuple[date | None, str | None]:
    """Resolve explicit or relative future payment date against `call_date`."""
    # Check ISO date first (YYYY-MM-DD)
    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if iso_match:
        try:
            parsed = date.fromisoformat(iso_match.group(1))
            if parsed >= call_date:
                return parsed, iso_match.group(1)
        except ValueError:
            pass

    lowered = text.lower()

    # Reject "tomorrow nahi / cannot pay tomorrow" negated references when checking
    # Handle "change it to X" by taking the segment AFTER "change ... to" if present
    change_match = re.search(r"change\s+(?:it|my\s+commitment)\s+to\s+(.+)", lowered)
    segment = change_match.group(1) if change_match else lowered
    if "इसे " in text and "कर दीजिए" in text:
        segment = text.split("इसे ", 1)[1].split("कर दीजिए", 1)[0].lower()

    # "in N days"
    in_days = re.search(r"\bin\s+(\d{1,2})\s+days?\b", segment)
    if in_days:
        n = int(in_days.group(1))
        if 0 <= n <= 90:
            return call_date + timedelta(days=n), in_days.group(0)

    # "next week <weekday>"
    for day_name, weekday_idx in WEEKDAYS.items():
        if re.search(rf"next\s+week\s+{re.escape(day_name)}", segment):
            days_until = (weekday_idx - call_date.weekday() + 7) % 7 or 7
            return call_date + timedelta(days=days_until + 7), f"next week {day_name}"

    # "next <weekday>"
    for day_name, weekday_idx in WEEKDAYS.items():
        if re.search(rf"next\s+{re.escape(day_name)}", segment):
            days_until = (weekday_idx - call_date.weekday() + 7) % 7 or 7
            return call_date + timedelta(days=days_until), f"next {day_name}"

    # bare weekday
    for day_name, weekday_idx in WEEKDAYS.items():
        if day_name in segment:
            # Skip negated phrasing like "friday nahi"
            if re.search(rf"{re.escape(day_name)}\s+(nahi|नहीं)", segment):
                continue
            days_until = (weekday_idx - call_date.weekday()) % 7
            return call_date + timedelta(days=days_until or 7), day_name

    # tomorrow / kal / parso
    if ("parso" in segment or "परसों" in segment) and not re.search(
        r"(parso|परसों)\s+(nahi|नहीं)", segment
    ):
        return call_date + timedelta(days=2), "parso"

    for tok in ("day after tomorrow",):
        if tok in segment:
            return call_date + timedelta(days=2), tok

    for tok in ("tomorrow", "kal", "कल"):
        if tok in segment and not re.search(
            rf"({re.escape(tok)}\s+(nahi|नहीं)|cannot\s+pay\s+{re.escape(tok)}|"
            rf"can'?t\s+pay\s+{re.escape(tok)})",
            segment,
        ):
            return call_date + timedelta(days=1), tok

    if "today" in segment or "aaj" in segment:
        return call_date, "today"

    return None, None


def extract_payment_commitment(
    borrower_messages: list[Message],
    call_date: date,
) -> tuple[date | None, str | None, str]:
    """Scan borrower utterances chronologically for the final valid commitment.

    Returns (promised_date, exact_evidence_quote, notes).
    """
    latest_date: date | None = None
    latest_evidence: str | None = None
    commitment_history: list[str] = []
    was_withdrawn = False

    for msg in borrower_messages:
        text = msg.content.strip()
        if not text:
            continue

        # Explicit change / revision with a new valid future date
        is_commitment = bool(COMMITMENT_VERBS.search(text))
        is_withdrawal = bool(WITHDRAWAL_PATTERNS.search(text))
        is_ambiguous = bool(AMBIGUOUS_DATE_PATTERNS.search(text))
        resolved_date, matched_tok = resolve_relative_date(text, call_date)

        if is_commitment and resolved_date is not None and not is_ambiguous:
            if latest_date is not None and resolved_date != latest_date:
                commitment_history.append(
                    f"Changed commitment from {latest_date.isoformat()} "
                    f"to {resolved_date.isoformat()} ({matched_tok})"
                )
            elif latest_date is None:
                commitment_history.append(
                    f"Committed to {resolved_date.isoformat()} ({matched_tok})"
                )
            latest_date = resolved_date
            latest_evidence = text
            was_withdrawn = False
        elif is_withdrawal or (latest_date is not None and is_ambiguous and resolved_date is None):
            if latest_date is not None:
                commitment_history.append(
                    f"Withdrew/ambiguated prior commitment {latest_date.isoformat()}"
                )
            latest_date = None
            latest_evidence = None
            was_withdrawn = True
        elif REFUSAL_PATTERNS.search(text) and resolved_date is None:
            if latest_date is not None:
                commitment_history.append("Prior commitment superseded by refusal.")
            latest_date = None
            latest_evidence = None
            was_withdrawn = True

    if was_withdrawn and latest_date is None:
        return None, None, "; ".join(commitment_history) or "Commitment withdrawn or ambiguous."
    return latest_date, latest_evidence, "; ".join(commitment_history) or "No explicit commitment."


def extract_callback_datetime(borrower_messages: list[Message]) -> str | None:
    """Extract requested callback timing text from borrower messages."""
    for msg in reversed(borrower_messages):
        ic = inspect_user_input(msg.content)
        if "callback_request" in ic.flags:
            return msg.content.strip()[:120]
    return None


def extract_structured_outcome(
    conversation: Conversation,
    borrower: Borrower,
    *,
    timezone_name: str = "Asia/Kolkata",
) -> ExtractedOutcome:
    """Produce a Pydantic-validated structured outcome from persisted conversation data."""
    tz = ZoneInfo(timezone_name)
    sched = conversation.scheduled_call_at
    aware_sched = sched if sched.tzinfo is not None else sched.replace(tzinfo=UTC)
    call_date = aware_sched.astimezone(tz).date()
    borrower_msgs = [m for m in conversation.messages if m.sender == "borrower"]

    # Infrastructure failures are never borrower outcomes
    if conversation.current_state == "infrastructure_error":
        return ExtractedOutcome(
            conversation_id=conversation.id,
            borrower_id=borrower.id,
            experiment_id=conversation.experiment_id,
            prompt_version=conversation.prompt_version_id,
            connected=conversation.connected,
            identity_verified=conversation.identity_verified,
            payment_requested=conversation.payment_requested,
            outcome=None,
            conversation_turns=conversation.conversation_turns,
            compliance_passed=bool(conversation.compliance_passed),
            failure_category="infrastructure",
            commitment_notes=conversation.infrastructure_error,
        )

    # Collect borrower intent flags strictly from borrower messages
    all_flags: set[str] = set()
    for msg in borrower_msgs:
        all_flags.update(inspect_user_input(msg.content).flags)

    promised_date: date | None = None
    evidence: str | None = None
    notes: str | None = None
    callback_requested = False
    callback_dt: str | None = None
    escalate = conversation.escalate
    failure_category: str | None = conversation.failure_category
    outcome: OutcomeType

    if not conversation.connected or conversation.current_state == "not_connected":
        outcome = "not_connected"
        failure_category = "telephony"
    elif conversation.current_state == "disconnected":
        outcome = "disconnected"
        failure_category = "telephony"
    elif conversation.current_state == "wrong_number" or "wrong_number" in all_flags:
        outcome = "wrong_number"
    elif conversation.current_state == "verification_failed":
        outcome = "verification_failed"
    elif conversation.current_state == "user_requested_stop" or "stop_request" in all_flags:
        outcome = "refused"
    elif "callback_request" in all_flags or conversation.current_state == "callback_requested":
        outcome = "callback"
        callback_requested = True
        callback_dt = extract_callback_datetime(borrower_msgs)
    elif conversation.identity_verified and "already_paid" in all_flags:
        outcome = "already_paid"
        escalate = True
        failure_category = "customer"  # Legitimate claim — NOT an agent failure
    elif conversation.identity_verified and "dispute" in all_flags:
        outcome = "dispute"
        escalate = True
        failure_category = "customer"  # Legitimate dispute — NOT an agent failure
    elif conversation.identity_verified and "hardship" in all_flags:
        outcome = "hardship"
        escalate = True
        failure_category = "customer"  # Genuine hardship — NOT an agent failure
    elif "human_escalation" in all_flags:
        outcome = "unresolved"
        escalate = True
    elif conversation.identity_verified:
        promised_date, evidence, notes = extract_payment_commitment(borrower_msgs, call_date)
        if promised_date is not None and evidence is not None:
            outcome = "promise_to_pay"
            failure_category = None
        elif any(REFUSAL_PATTERNS.search(m.content) for m in borrower_msgs):
            outcome = "refused"
            failure_category = "customer"
        else:
            outcome = "unresolved"
    else:
        outcome = "unresolved"

    # Cross-check if conversation claims promise_to_pay without valid evidence
    if outcome == "promise_to_pay" and (not evidence or promised_date is None):
        outcome = "unresolved"
        promised_date = None
        evidence = None
        notes = "Downgraded to unresolved: missing future date or borrower quote evidence."

    return ExtractedOutcome(
        conversation_id=conversation.id,
        borrower_id=borrower.id,
        experiment_id=conversation.experiment_id,
        prompt_version=conversation.prompt_version_id,
        connected=conversation.connected,
        identity_verified=conversation.identity_verified,
        payment_requested=conversation.payment_requested,
        outcome=outcome,
        promised_payment_date=promised_date,
        payment_commitment_evidence=evidence,
        callback_requested=callback_requested,
        callback_datetime=callback_dt,
        escalate=escalate,
        conversation_turns=conversation.conversation_turns,
        compliance_passed=bool(
            conversation.compliance_passed if conversation.compliance_passed is not None else True
        ),
        failure_category=failure_category,
        commitment_notes=notes,
    )


def verify_commitment_date_with_tz(
    promised_date: date | None, scheduled_call_at: datetime, tz_name: str = "Asia/Kolkata"
) -> bool:
    """Validate that a promised payment date is today or in the future in IST."""
    if promised_date is None:
        return False
    aware_sched = (
        scheduled_call_at
        if scheduled_call_at.tzinfo is not None
        else scheduled_call_at.replace(tzinfo=UTC)
    )
    call_date = aware_sched.astimezone(ZoneInfo(tz_name)).date()
    return promised_date >= call_date
