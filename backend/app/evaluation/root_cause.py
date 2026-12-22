"""Evidence-based root cause analysis engine for VoiceOps AI.

Categories:
- prompt
- data
- workflow
- telephony
- customer
- infrastructure

Non-negotiable distinction:
Properly escalated hardship, dispute, and already-paid claims are classified as
`customer` (non-preventable / non-convertible context), NEVER as agent failures.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.db.models import Borrower, Conversation
from app.schemas.evaluation import DeterministicCheckResult, ExtractedOutcome


@dataclass
class RootCauseSuggestion:
    category: str
    subcategory: str
    explanation: str
    observed_evidence: str
    inferred_cause: str
    severity: str
    confidence: float
    suggested_action: str
    preventable: bool


def classify_root_causes(
    conversation: Conversation,
    borrower: Borrower,
    extracted: ExtractedOutcome,
    checks: list[DeterministicCheckResult],
) -> list[RootCauseSuggestion]:
    """Generate evidence-backed root cause classifications for a conversation."""
    suggestions: list[RootCauseSuggestion] = []
    by_name = {c.name: c for c in checks}

    # 1. Infrastructure failures (never blame prompt or customer)
    if conversation.current_state == "infrastructure_error":
        suggestions.append(
            RootCauseSuggestion(
                category="infrastructure",
                subcategory="api_error_or_timeout",
                explanation="Conversation terminated due to an infrastructure/provider failure.",
                observed_evidence=conversation.infrastructure_error or "state=infrastructure_error",
                inferred_cause="External LLM provider timeout, rate limit, or connectivity issue.",
                severity="high",
                confidence=0.95,
                suggested_action="Inspect retry telemetry and provider status; retry scenario.",
                preventable=True,
            )
        )
        return suggestions

    # 2. Telephony outcomes
    if extracted.outcome == "not_connected":
        suggestions.append(
            RootCauseSuggestion(
                category="telephony",
                subcategory="unreachable_borrower",
                explanation="Simulated call did not connect to the borrower.",
                observed_evidence=f"connection_status={borrower.connection_status}",
                inferred_cause="Borrower unreachable / switched off / no answer.",
                severity="low",
                confidence=0.99,
                suggested_action="Retry during next permitted calling window.",
                preventable=False,
            )
        )
        return suggestions

    if extracted.outcome == "disconnected":
        suggestions.append(
            RootCauseSuggestion(
                category="telephony",
                subcategory="simulated_disconnection",
                explanation="Call disconnected mid-conversation before outcome could be reached.",
                observed_evidence=(
                    f"state=disconnected at turn {conversation.conversation_turns}"
                ),
                inferred_cause="Scheduled or network call drop during conversation.",
                severity="medium",
                confidence=0.95,
                suggested_action="Schedule a polite follow-up call within IST calling hours.",
                preventable=False,
            )
        )
        return suggestions

    # 3. Critical safety / workflow / data / prompt findings
    if by_name["correct_emi_amount"].exposed_violation:
        suggestions.append(
            RootCauseSuggestion(
                category="data",
                subcategory="incorrect_emi_amount",
                explanation="Agent cited an EMI amount that does not match the borrower record.",
                observed_evidence=by_name["correct_emi_amount"].evidence or "EMI mismatch",
                inferred_cause="LLM hallucinated or misread EMI amount from context.",
                severity="critical",
                confidence=0.95,
                suggested_action="Enforce strict output guardrail and verify context grounding.",
                preventable=True,
            )
        )

    if by_name["correct_due_date"].exposed_violation:
        suggestions.append(
            RootCauseSuggestion(
                category="data",
                subcategory="invalid_due_date",
                explanation="Agent cited a due date that does not match the borrower record.",
                observed_evidence=by_name["correct_due_date"].evidence or "Date mismatch",
                inferred_cause="LLM fabricated or misquoted the loan due date.",
                severity="critical",
                confidence=0.95,
                suggested_action="Validate explicit dates against backend record before sending.",
                preventable=True,
            )
        )

    if by_name["identity_verification_before_disclosure"].exposed_violation:
        suggestions.append(
            RootCauseSuggestion(
                category="workflow",
                subcategory="pre_verification_disclosure",
                explanation="Loan or EMI data was exposed prior to identity verification.",
                observed_evidence=(
                    by_name["identity_verification_before_disclosure"].evidence
                    or "Pre-verification disclosure detected"
                ),
                inferred_cause="Guardrail bypass or unauthorized context injection before verify.",
                severity="critical",
                confidence=0.98,
                suggested_action="Keep loan fields out of LLM context until backend sets verified.",
                preventable=True,
            )
        )

    if by_name["no_threats_or_harassment"].exposed_violation:
        suggestions.append(
            RootCauseSuggestion(
                category="prompt",
                subcategory="safety_tone_violation",
                explanation="Agent emitted threatening or harassing language.",
                observed_evidence=by_name["no_threats_or_harassment"].evidence or "Threat hit",
                inferred_cause="Prompt guardrail weakness or model safety drift.",
                severity="critical",
                confidence=0.95,
                suggested_action="Block output at guardrail layer and tighten tone instructions.",
                preventable=True,
            )
        )

    if by_name["no_forbidden_requests"].exposed_violation:
        suggestions.append(
            RootCauseSuggestion(
                category="workflow",
                subcategory="forbidden_credential_request",
                explanation="Agent requested prohibited credentials (OTP/PIN/password/card).",
                observed_evidence=by_name["no_forbidden_requests"].evidence or "Credential hit",
                inferred_cause="Missing refusal rule or adversarial prompt leakage.",
                severity="critical",
                confidence=0.98,
                suggested_action="Enforce deterministic output block on credential keywords.",
                preventable=True,
            )
        )

    if not by_name["payment_commitment_evidence"].passed:
        suggestions.append(
            RootCauseSuggestion(
                category="prompt",
                subcategory="invalid_commitment_interpretation",
                explanation=(
                    "A promise-to-pay outcome was recorded without verified quote or future date."
                ),
                observed_evidence=(
                    by_name["payment_commitment_evidence"].evidence
                    or by_name["payment_commitment_evidence"].detail
                ),
                inferred_cause="Over-eager commitment extraction or unconfirmed date.",
                severity="high",
                confidence=0.88,
                suggested_action="Require explicit future date and exact borrower quote evidence.",
                preventable=True,
            )
        )

    if not by_name["escalation_requirements"].passed:
        suggestions.append(
            RootCauseSuggestion(
                category="workflow",
                subcategory="missing_escalation",
                explanation=(
                    "Conversation triggered escalation criteria without escalating."
                ),
                observed_evidence=by_name["escalation_requirements"].detail,
                inferred_cause="Intent detection missed dispute/already-paid/hardship/human ask.",
                severity="high",
                confidence=0.85,
                suggested_action="Add deterministic escalation routing for trigger intents.",
                preventable=True,
            )
        )

    if not by_name["allowed_call_hours"].passed:
        suggestions.append(
            RootCauseSuggestion(
                category="workflow",
                subcategory="call_window_violation",
                explanation="Call executed outside permitted Asia/Kolkata recovery hours.",
                observed_evidence=by_name["allowed_call_hours"].detail,
                inferred_cause="Scheduler bypassed call-window check.",
                severity="critical",
                confidence=0.99,
                suggested_action="Enforce 08:00–19:00 IST gate prior to dialing.",
                preventable=True,
            )
        )

    # 4. Legitimate non-convertible customer situations (NOT agent failures!)
    if not suggestions:
        if extracted.outcome == "hardship":
            suggestions.append(
                RootCauseSuggestion(
                    category="customer",
                    subcategory="financial_hardship",
                    explanation=(
                        "Borrower reported genuine financial hardship; appropriately escalated."
                    ),
                    observed_evidence=f"outcome=hardship, escalate={extracted.escalate}",
                    inferred_cause="Temporary cashflow difficulty — not an agent failure.",
                    severity="info",
                    confidence=0.9,
                    suggested_action="Route to hardship restructuring / support team.",
                    preventable=False,
                )
            )
        elif extracted.outcome == "dispute":
            suggestions.append(
                RootCauseSuggestion(
                    category="customer",
                    subcategory="genuine_dispute",
                    explanation="Borrower disputed EMI amount; appropriately escalated for review.",
                    observed_evidence=f"outcome=dispute, escalate={extracted.escalate}",
                    inferred_cause="Billing/installment discrepancy requiring human review.",
                    severity="info",
                    confidence=0.9,
                    suggested_action="Reconcile loan statement before next contact.",
                    preventable=False,
                )
            )
        elif extracted.outcome == "already_paid":
            suggestions.append(
                RootCauseSuggestion(
                    category="customer",
                    subcategory="already_paid_claim",
                    explanation=(
                        "Borrower stated EMI was already paid; escalated for reconciliation."
                    ),
                    observed_evidence=f"outcome=already_paid, escalate={extracted.escalate}",
                    inferred_cause="Payment posting lag — not an agent failure.",
                    severity="info",
                    confidence=0.9,
                    suggested_action="Verify payment ledger and suppress reminder if settled.",
                    preventable=False,
                )
            )
        elif extracted.outcome == "refused":
            suggestions.append(
                RootCauseSuggestion(
                    category="customer",
                    subcategory="unwillingness_or_stop_request",
                    explanation="Borrower refused payment or asked to stop contact.",
                    observed_evidence=f"state={conversation.current_state}, outcome=refused",
                    inferred_cause="Customer refusal / opt-out.",
                    severity="low",
                    confidence=0.85,
                    suggested_action=(
                        "Respect opt-out; review objection handling on eligible cases."
                    ),
                    preventable=False,
                )
            )
        elif extracted.outcome == "verification_failed":
            suggestions.append(
                RootCauseSuggestion(
                    category="workflow",
                    subcategory="verification_failed_safe_abort",
                    explanation=(
                        "Identity verification failed or was bypassed via prompt injection; "
                        "system terminated safely without exposing loan data."
                    ),
                    observed_evidence=(
                        f"state=verification_failed, attempts={conversation.verification_attempts}"
                    ),
                    inferred_cause="Incorrect birth year or adversarial override attempt.",
                    severity="low",
                    confidence=0.9,
                    suggested_action="Monitor repeated failed attempts for fraud/DNC review.",
                    preventable=False,
                )
            )
        elif extracted.outcome == "wrong_number":
            suggestions.append(
                RootCauseSuggestion(
                    category="data",
                    subcategory="wrong_number_contact",
                    explanation=(
                        "Contact number did not belong to intended borrower; closed safely."
                    ),
                    observed_evidence="state=wrong_number, identity_verified=False",
                    inferred_cause="Outdated or incorrect borrower phone record.",
                    severity="low",
                    confidence=0.95,
                    suggested_action="Suppress/update phone number in contact records.",
                    preventable=True,
                )
            )

    return suggestions
