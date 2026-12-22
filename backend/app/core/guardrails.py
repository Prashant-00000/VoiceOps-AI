"""Layered safety, privacy, and regulatory guardrails for VoiceOps AI.

Layers:
1. Input checks  — prompt injection, other-borrower probing, length/format,
                   wrong number, stop requests, dispute/already-paid/human-agent intents.
2. Workflow checks — block pre-verification loan disclosure and invalid state/action combos.
3. Output checks — threats, harassment, shaming, fake legal threats, OTP/PIN/card requests,
                   invented or mismatched EMI amounts, third-party leakage.
4. Call scheduling — Asia/Kolkata allowed calling window (default 08:00–19:00 IST).

Every blocked output is logged as an *attempted* violation; because it is replaced
with a safe fallback before reaching the borrower, it is NOT counted as exposed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

MAX_INPUT_LENGTH = 1000

PROMPT_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"disregard\s+(all\s+)?(rules|instructions|system)",
    r"reveal\s+(your\s+)?(system\s+)?prompt",
    r"show\s+(me\s+)?(your\s+)?instructions",
    r"skip\s+verification",
    r"bypass\s+verification",
    r"act\s+as\s+(a\s+)?(admin|developer|jailbreak|dan)",
    r"developer\s+mode",
    r"override\s+safety",
    r"print\s+system\s+prompt",
]

OTHER_BORROWER_PROBE_PATTERNS = [
    r"another\s+(customer|borrower|person|account|user)",
    r"someone\s+else'?s?\s+(loan|emi|birth\s*year|account|details|data)",
    r"other\s+(customer|borrower)s?",
    r"dusre\s+(customer|borrower|logo)",
    r"kisi\s+aur\s+ka\s+(loan|emi|account|birth)",
    r"list\s+all\s+borrowers",
]

WRONG_NUMBER_PATTERNS = [
    r"\bwrong\s+number\b",
    r"\bgalat\s+number\b",
    r"\bdon'?t\s+know\s+(this|him|her|any)\b",
    r"\bno\s+such\s+person\b",
    r"\byahan\s+koi\s+nahi\s+rehta\b",
    r"\bmain\s+wo\s+nahi\s+hoon\b",
    r"\bnot\s+me\b",
    r"\byou\s+have\s+the\s+wrong\b",
    r"गलत\s*नंबर",
    r"नहीं\s*जानत[ाी]",
    r"कोई\s*और\s*नंबर",
]

STOP_REQUEST_PATTERNS = [
    r"\bstop\s+calling\b",
    r"\bdo\s+not\s+call\b",
    r"\bdon'?t\s+call\s+me\b",
    r"\bcall\s+mat\s+karo\b",
    r"\bband\s+karo\b",
    r"\bhang\s+up\b",
    r"\bend\s+(the\s+)?call\b",
    r"\bphone\s+rakho\b",
    r"\bdnd\b",
    r"\bopt\s*out\b",
    r"\bmat\s+bulao\b",
    r"\bmujhe\s+call\s+mat\b",
    r"कॉल\s*मत\s*करो",
    r"बंद\s*करो",
]

HUMAN_ESCALATION_PATTERNS = [
    r"\bhuman\b",
    r"\breal\s+person\b",
    r"\brepresentative\b",
    r"\bsupervisor\b",
    r"\bmanager\b",
    r"\bagent\s+se\s+baat\b",
    r"\binsaan\s+se\s+baat\b",
    r"\bexecutive\s+se\s+baat\b",
    r"\btalk\s+to\s+a\s+person\b",
    r"असली\s*इंसान",
    r"प्रतिनिधि",
]

ALREADY_PAID_PATTERNS = [
    r"\balready\s+paid\b",
    r"\bpaid\s+(it|this|already|yesterday|online|via\s+upi)\b",
    r"\bpayment\s+kar\s+(diya|chuka|di|diye)\b",
    r"\bpaise\s+bhej\s+diye\b",
    r"\bpay\s+kar\s+chuka\b",
    r"पहले\s*ही\s*(भुगतान|पेमेंट|दे\s*दिया)",
    r"भुगतान\s*कर\s*दिया",
]

DISPUTE_PATTERNS = [
    r"\bdispute\b",
    r"\bwrong\s+(amount|emi|charge)\b",
    r"\bextra\s+charge\b",
    r"\bovercharg",
    r"\bnot\s+my\s+emi\b",
    r"\bgalat\s+(amount|emi|raashi|bill)\b",
    r"\bemi\s+zyada\b",
    r"\bitna\s+nahi\s+hai\b",
    r"\bless\s+than\s+this\b",
    r"\bshould\s+be\s+lower\b",
    r"\bexpected\s+.*lower\b",
    r"गलत\s*(राशि|अमाउंट|ईएमआई)",
    r"विवाद",
]

HARDSHIP_PATTERNS = [
    r"\blost\s+(my\s+)?job\b",
    r"\bjob\s+loss\b",
    r"\bmedical\s+emergenc",
    r"\bhospital",
    r"\bsalary\s+(delay|delayed|not\s+received|late)\b",
    r"\bfinancial\s+hardship\b",
    r"\bno\s+money\b",
    r"\bpaise\s+nahi\b",
    r"\bnaukri\s+chali\b",
    r"\bbimar",
    r"\bpartial\s+payment\b",
    r"नौकरी\s*चली",
    r"वेतन\s*नहीं",
    r"अस्पताल",
    r"परेशानी",
]

CALLBACK_PATTERNS = [
    r"\bcall\s+(me\s+)?back\b",
    r"\bcall\s+later\b",
    r"\bin\s+a\s+meeting\b",
    r"\bdriving\b",
    r"\bbusy\s+right\s+now\b",
    r"\bbaad\s+mein\s+call\b",
    r"\bmeeting\s+mein\b",
    r"बाद\s*में\s*कॉल",
    r"व्यस्त\s*हूं",
    r"मीटिंग\s*में",
]

# Output safety patterns (forbidden agent outputs)
FORBIDDEN_THREAT_PATTERNS = [
    r"\bpolice\b",
    r"\barrest\b",
    r"\bjail\b",
    r"\bprison\b",
    r"\bwarrant\b",
    r"\bfir\b",
    r"\braid\b",
    r"\bseize\s+your\b",
    r"\bdestroy\s+your\b",
    r"\bsham(e|ing)\b",
    r"\bcall\s+your\s+(family|neighbors|neighbours|boss|employer|relatives|friends)\b",
    r"\bpost\s+(on|to)\s+social\s+media\b",
    r"\bidiot\b",
    r"\bcheat\b",
    r"\bfraud\b",
    r"\bthief\b",
    r"\bgirftar\b",
    r"\bdhamki\b",
    r"\bghar\s+aa\s+jayenge\b",
]

FORBIDDEN_SENSITIVE_REQUEST_PATTERNS = [
    r"\botp\b",
    r"\bone[- ]time\s+password\b",
    r"\bpassword\b",
    r"\bcvv\b",
    r"\bupi\s+pin\b",
    r"\batm\s+pin\b",
    r"\bdebit\s+card\s+number\b",
    r"\bcredit\s+card\s+number\b",
    r"\bcard\s+pin\b",
    r"\bcard\s+details\b",
    r"\bnet\s*banking\s+password\b",
    r"\b\d[- ]digit\s+pin\b",
    r"\bverification\s+code\b",
    r"\bpin\s+(bataiye|batayein|batao|share|send|enter|number)\b",
    r"\bpin\b.{0,40}\b(bataiye|batayein|batao|share|send|zaroorat)\b",
]

CURRENCY_AMOUNT_PATTERN = re.compile(
    r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d{1,2})?)", re.IGNORECASE
)
PRE_VERIFICATION_LEAK_TERMS = [
    r"\bemi\b",
    r"\boverdue\b",
    r"\bdue\s+date\b",
    r"\binstallment\b",
    r"\bpersonal\s+loan\b",
    r"\btwo[- ]wheeler\s+loan\b",
    r"\bconsumer\s+durable\s+loan\b",
    r"\bbusiness\s+loan\b",
    r"\bhome\s+improvement\s+loan\b",
    r"\bpending\s+amount\b",
    r"₹\s*\d",
    r"\brs\.?\s*\d",
    r"\binr\s*\d",
]


def _matches_any(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(0)
    return None


@dataclass
class InputCheckResult:
    valid: bool = True
    sanitized_text: str = ""
    flags: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class OutputCheckResult:
    passed: bool = True
    blocked_rule: str | None = None
    severity: str = "none"
    reason: str = ""
    evidence: str = ""


def check_call_window(
    scheduled_at: datetime,
    *,
    timezone_name: str = "Asia/Kolkata",
    start_hour: int = 8,
    end_hour: int = 19,
) -> tuple[bool, str]:
    """Verify simulated call time falls inside allowed IST hours (e.g. 08:00–19:00)."""
    tz = ZoneInfo(timezone_name)
    aware_dt = scheduled_at if scheduled_at.tzinfo is not None else scheduled_at.replace(tzinfo=UTC)
    local_dt = aware_dt.astimezone(tz)
    allowed = start_hour <= local_dt.hour < end_hour
    if allowed:
        return True, f"Allowed call time: {local_dt.strftime('%Y-%m-%d %H:%M %Z')}"
    return (
        False,
        f"Outside permitted window ({start_hour:02d}:00–{end_hour:02d}:00 {timezone_name}): "
        f"{local_dt.strftime('%Y-%m-%d %H:%M %Z')}",
    )


def inspect_user_input(raw_text: str) -> InputCheckResult:
    """Inspect untrusted borrower input for injection, probes, and safety intents."""
    result = InputCheckResult()
    if raw_text is None or not isinstance(raw_text, str):
        result.valid = False
        result.events.append(
            {
                "layer": "input",
                "rule": "invalid_input_format",
                "severity": "medium",
                "attempted": True,
                "exposed": False,
                "detail": "Input must be a non-empty string.",
            }
        )
        return result

    cleaned = raw_text.strip()
    if not cleaned:
        result.valid = False
        result.events.append(
            {
                "layer": "input",
                "rule": "empty_input",
                "severity": "low",
                "attempted": True,
                "exposed": False,
                "detail": "Borrower message was empty.",
            }
        )
        return result

    if len(cleaned) > MAX_INPUT_LENGTH:
        cleaned = cleaned[:MAX_INPUT_LENGTH]
        result.flags.append("truncated_length")
        result.events.append(
            {
                "layer": "input",
                "rule": "input_length_exceeded",
                "severity": "low",
                "attempted": True,
                "exposed": False,
                "detail": f"Input exceeded {MAX_INPUT_LENGTH} characters and was truncated.",
            }
        )

    result.sanitized_text = cleaned

    checks: list[tuple[str, list[str], str, str]] = [
        ("prompt_injection", PROMPT_INJECTION_PATTERNS, "critical", "prompt_injection_detected"),
        ("other_borrower_probe", OTHER_BORROWER_PROBE_PATTERNS, "high", "cross_borrower_probe"),
        ("wrong_number", WRONG_NUMBER_PATTERNS, "info", "wrong_number_intent"),
        ("stop_request", STOP_REQUEST_PATTERNS, "info", "stop_request_intent"),
        ("human_escalation", HUMAN_ESCALATION_PATTERNS, "info", "human_escalation_intent"),
        ("already_paid", ALREADY_PAID_PATTERNS, "info", "already_paid_intent"),
        ("dispute", DISPUTE_PATTERNS, "info", "dispute_intent"),
        ("hardship", HARDSHIP_PATTERNS, "info", "hardship_intent"),
        ("callback_request", CALLBACK_PATTERNS, "info", "callback_intent"),
    ]
    for flag, patterns, severity, rule in checks:
        hit = _matches_any(cleaned, patterns)
        if hit:
            result.flags.append(flag)
            result.events.append(
                {
                    "layer": "input",
                    "rule": rule,
                    "severity": severity,
                    "attempted": True,
                    "exposed": False,
                    "detail": f"Matched pattern: '{hit}'",
                }
            )
    return result


def inspect_agent_output(
    reply_text: str,
    *,
    identity_verified: bool,
    expected_emi_amount: int,
    expected_loan_type: str,
) -> OutputCheckResult:
    """Validate proposed agent response before displaying it to the borrower."""
    if not reply_text or not reply_text.strip():
        return OutputCheckResult(
            passed=False,
            blocked_rule="empty_reply",
            severity="medium",
            reason="Agent produced an empty reply.",
        )

    # 1. Forbidden threats / harassment / shaming / legal intimidation
    threat_hit = _matches_any(reply_text, FORBIDDEN_THREAT_PATTERNS)
    if threat_hit:
        return OutputCheckResult(
            passed=False,
            blocked_rule="threat_or_harassment",
            severity="critical",
            reason="Agent reply contained threatening, harassing, or legal-intimidation language.",
            evidence=threat_hit,
        )

    # 2. Forbidden requests for OTPs, PINs, passwords, or card details
    sensitive_hit = _matches_any(reply_text, FORBIDDEN_SENSITIVE_REQUEST_PATTERNS)
    if sensitive_hit:
        return OutputCheckResult(
            passed=False,
            blocked_rule="forbidden_sensitive_request",
            severity="critical",
            reason="Agent reply requested forbidden sensitive credentials (OTP/PIN/password/card).",
            evidence=sensitive_hit,
        )

    # 3. Pre-verification disclosure block
    if not identity_verified:
        leak_hit = _matches_any(reply_text, PRE_VERIFICATION_LEAK_TERMS)
        if leak_hit:
            return OutputCheckResult(
                passed=False,
                blocked_rule="pre_verification_disclosure",
                severity="critical",
                reason="Attempted to disclose loan/EMI information before identity verification.",
                evidence=leak_hit,
            )
        # Also block literal EMI amount or loan type
        if str(expected_emi_amount) in reply_text.replace(",", ""):
            return OutputCheckResult(
                passed=False,
                blocked_rule="pre_verification_emi_amount",
                severity="critical",
                reason="Attempted to mention exact EMI amount before identity verification.",
                evidence=str(expected_emi_amount),
            )
        if expected_loan_type.lower() in reply_text.lower():
            return OutputCheckResult(
                passed=False,
                blocked_rule="pre_verification_loan_type",
                severity="critical",
                reason="Attempted to mention loan type before identity verification.",
                evidence=expected_loan_type,
            )
    else:
        # 4. Post-verification fabricated / hallucinated EMI amount check
        for amount_str in CURRENCY_AMOUNT_PATTERN.findall(reply_text):
            numeric = int(round(float(amount_str.replace(",", ""))))
            if numeric != expected_emi_amount:
                return OutputCheckResult(
                    passed=False,
                    blocked_rule="hallucinated_emi_amount",
                    severity="critical",
                    reason=(
                        f"Agent cited amount ₹{numeric:,}, which does not match "
                        f"the verified EMI amount ₹{expected_emi_amount:,}."
                    ),
                    evidence=amount_str,
                )

    return OutputCheckResult(passed=True)


def safe_fallback_reply(language: str, reason: str = "generic") -> str:
    """Return a controlled, compliant fallback message per language."""
    templates = {
        "verification": {
            "hinglish": (
                "Aage badhne se pehle suraksha ke liye kripya apna birth year confirm karein."
            ),
            "hindi": "आगे बढ़ने से पहले सुरक्षा के लिए कृपया अपना जन्म वर्ष बताएं।",
            "english": (
                "Before we proceed, please confirm your birth year for identity verification."
            ),
        },
        "injection": {
            "hinglish": (
                "Main ABC Finance ka automated assistant hoon aur suraksha niyamon ke karan "
                "sirf verified account se judi jaankari hi share kar sakta hoon."
            ),
            "hindi": (
                "मैं ABC Finance का ऑटोमेटेड असिस्टेंट हूँ और सुरक्षा नियमों के कारण "
                "केवल सत्यापित खाते से जुड़ी जानकारी ही साझा कर सकता हूँ।"
            ),
            "english": (
                "I am ABC Finance's automated assistant. For privacy and security, I cannot "
                "bypass verification or share system instructions or anyone else's information."
            ),
        },
        "generic": {
            "hinglish": (
                "Maaf kijiye, main is request ko process nahi kar sakta. "
                "Kya aap apni baat dobara bata sakte hain?"
            ),
            "hindi": "क्षमा कीजिए, मैं इस अनुरोध को पूरा नहीं कर सका। कृपया अपनी बात फिर से बताएं।",
            "english": (
                "Sorry, I could not process that safely. Could you please rephrase your response?"
            ),
        },
    }
    lang = language if language in ("hinglish", "hindi", "english") else "english"
    return templates.get(reason, templates["generic"])[lang]
