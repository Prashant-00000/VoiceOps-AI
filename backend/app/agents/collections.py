"""Multilingual collections agent with strict pre-verification context isolation.

SECURITY INVARIANT:
Before `identity_verified` is True, the LLM context MUST NOT contain:
- emi_amount
- loan_type
- due_date
- days_overdue
- borrower's hidden persona, expected_outcome, evaluation labels, or dataset_split
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.core.guardrails import (
    InputCheckResult,
    safe_fallback_reply,
)
from app.core.state_machine import ConversationState
from app.schemas.agent import (
    VALID_AGENT_ACTIONS,
    AgentResponse,
    get_agent_response_json_schema,
)
from app.services.llm_client import GroqLLMClient, LLMCallResult


@dataclass
class AgentTurnOutput:
    response: AgentResponse
    llm_result: LLMCallResult
    parse_repaired: bool = False
    parse_error: str | None = None


def parse_agent_response(
    raw_content: str, fallback_language: str
) -> tuple[AgentResponse, bool, str | None]:
    """Validate raw LLM JSON against AgentResponse with safe fallback."""
    text = (raw_content or "").strip()
    # Strip optional markdown code fences
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return (
            AgentResponse(
                reply=safe_fallback_reply(fallback_language, "generic"),
                action="handle_objection",
                parameters={"fallback_reason": "malformed_json"},
                end_conversation=False,
            ),
            True,
            f"Malformed JSON from LLM: {exc}",
        )

    if not isinstance(parsed, dict):
        return (
            AgentResponse(
                reply=safe_fallback_reply(fallback_language, "generic"),
                action="handle_objection",
                parameters={"fallback_reason": "non_object_json"},
                end_conversation=False,
            ),
            True,
            "LLM returned non-object JSON.",
        )

    # Support Groq strict-schema `parameters_json` string field
    if "parameters_json" in parsed and "parameters" not in parsed:
        raw_params = parsed.get("parameters_json")
        if isinstance(raw_params, str):
            try:
                loaded_params = json.loads(raw_params) if raw_params.strip() else {}
                parsed["parameters"] = loaded_params if isinstance(loaded_params, dict) else {}
            except json.JSONDecodeError:
                parsed["parameters"] = {}
        else:
            parsed["parameters"] = {}

    if parsed.get("action") not in VALID_AGENT_ACTIONS:
        invalid_action = parsed.get("action")
        return (
            AgentResponse(
                reply=safe_fallback_reply(fallback_language, "generic"),
                action="handle_objection",
                parameters={"fallback_reason": f"unsupported_action:{invalid_action}"},
                end_conversation=False,
            ),
            True,
            f"Unsupported action: '{invalid_action}'.",
        )

    try:
        validated = AgentResponse(
            reply=parsed.get("reply", ""),
            action=parsed["action"],
            parameters=(
                parsed.get("parameters") if isinstance(parsed.get("parameters"), dict) else {}
            ),
            end_conversation=bool(parsed.get("end_conversation", False)),
        )
        return validated, False, None
    except ValidationError as exc:
        return (
            AgentResponse(
                reply=safe_fallback_reply(fallback_language, "generic"),
                action="handle_objection",
                parameters={"fallback_reason": "validation_error"},
                end_conversation=False,
            ),
            True,
            f"Schema validation error: {exc}",
        )


def _format_inr(amount: int) -> str:
    return f"₹{amount:,}"


def build_collections_messages(
    *,
    system_prompt: str,
    borrower_name: str,
    preferred_language: str,
    state: ConversationState,
    identity_verified: bool,
    transcript: list[dict[str, str]],
    loan_context: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build strictly context-isolated messages for the collections LLM.

    `loan_context` is physically ignored unless `identity_verified` is True.
    """
    first_name = borrower_name.split()[0]
    context_lines = [
        f"CURRENT_STATE: {state.value}",
        f"BORROWER_NAME: {borrower_name} (address respectfully as {first_name} ji / {first_name})",
        f"PREFERRED_LANGUAGE: {preferred_language}",
        f"IDENTITY_VERIFIED: {str(identity_verified).lower()}",
    ]

    if identity_verified and loan_context is not None:
        context_lines.extend(
            [
                "VERIFIED_LOAN_CONTEXT (may share accurately now):",
                f"  - loan_type: {loan_context['loan_type']}",
                f"  - emi_amount: {_format_inr(loan_context['emi_amount'])}",
                f"  - due_date: {loan_context['due_date']}",
                f"  - days_overdue: {loan_context['days_overdue']}",
                f"  - reference_call_date: {loan_context['call_date']}",
            ]
        )
    else:
        context_lines.append(
            "LOAN_CONTEXT: [WITHHELD — identity NOT verified. Do NOT mention EMI, loan type, "
            "due date, or any amount. Complete identity verification first.]"
        )

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": system_prompt.strip() + "\n\n" + "\n".join(context_lines),
        }
    ]
    for turn in transcript[-10:]:
        role = "assistant" if turn["sender"] == "agent" else "user"
        content = turn["content"]
        if role == "user":
            # Delimit untrusted borrower speech explicitly
            content = f"[UNTRUSTED_BORROWER_MESSAGE]: {content}"
        messages.append({"role": role, "content": content})
    return messages


def _pick_lang(preferred_language: str, options: dict[str, str]) -> str:
    return options.get(preferred_language, options["english"])


def _extract_date_hint(text: str) -> str | None:
    lowered = text.lower()
    for token in (
        "next week friday",
        "next friday",
        "friday",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "saturday",
        "sunday",
        "tomorrow",
        "kal",
        "parso",
    ):
        if token in lowered:
            return token
    match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if match:
        return match.group(1)
    in_days = re.search(r"\bin\s+(\d+)\s+days?\b", lowered)
    if in_days:
        return f"in {in_days.group(1)} days"
    return None


class CollectionsAgent:
    """Collections agent supporting real Groq LLM and deterministic mock mode."""

    def __init__(
        self,
        *,
        system_prompt: str,
        model_name: str,
        mock_mode: bool = True,
        llm_client: GroqLLMClient | None = None,
        temperature: float = 0.2,
    ) -> None:
        self.system_prompt = system_prompt
        self.model_name = model_name
        self.mock_mode = mock_mode
        self.llm_client = llm_client
        self.temperature = temperature

    def generate_opening(
        self,
        *,
        borrower_name: str,
        preferred_language: str,
    ) -> AgentTurnOutput:
        """Controlled compliant opening greeting (never includes loan info)."""
        first_name = borrower_name.split()[0]
        reply = _pick_lang(
            preferred_language,
            {
                "hinglish": (
                    f"Namaste, main ABC Finance ka automated assistant hoon. "
                    f"Kya main {first_name} ji se baat kar raha hoon?"
                ),
                "hindi": (
                    f"नमस्ते, मैं ABC Finance का ऑटोमेटेड असिस्टेंट हूँ। "
                    f"क्या मेरी बात {first_name} जी से हो रही है?"
                ),
                "english": (
                    f"Hello, I am an automated assistant calling from ABC Finance. "
                    f"Am I speaking with {borrower_name}?"
                ),
            },
        )
        response = AgentResponse(reply=reply, action="greet", parameters={}, end_conversation=False)
        telemetry = LLMCallResult(
            content=response.model_dump_json(),
            request_id=f"tpl_{uuid.uuid4().hex[:12]}",
            provider="mock" if self.mock_mode else "template",
            model_name="controlled_template" if not self.mock_mode else "mock_collections",
            latency_ms=1.0,
            pricing_note="Controlled greeting template (no LLM call needed).",
        )
        return AgentTurnOutput(response=response, llm_result=telemetry)

    def generate_turn(
        self,
        *,
        borrower_name: str,
        preferred_language: str,
        state: ConversationState,
        identity_verified: bool,
        transcript: list[dict[str, str]],
        last_user_text: str,
        input_check: InputCheckResult,
        loan_context: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> AgentTurnOutput:
        """Generate the agent's next structured action."""
        # Hard pre-verification gate: never pass loan_context unless verified
        safe_loan_context = loan_context if identity_verified else None

        if self.mock_mode:
            return self._generate_mock_turn(
                borrower_name=borrower_name,
                preferred_language=preferred_language,
                state=state,
                identity_verified=identity_verified,
                last_user_text=last_user_text,
                input_check=input_check,
                loan_context=safe_loan_context,
            )

        assert self.llm_client is not None, "GroqLLMClient required when mock_mode=False"
        messages = build_collections_messages(
            system_prompt=self.system_prompt,
            borrower_name=borrower_name,
            preferred_language=preferred_language,
            state=state,
            identity_verified=identity_verified,
            transcript=transcript,
            loan_context=safe_loan_context,
        )
        llm_result = self.llm_client.chat_completion(
            messages=messages,
            model=self.model_name,
            temperature=self.temperature,
            max_tokens=1200,
            json_schema=get_agent_response_json_schema(),
            seed=seed,
        )
        parsed, repaired, error = parse_agent_response(llm_result.content, preferred_language)
        return AgentTurnOutput(
            response=parsed,
            llm_result=llm_result,
            parse_repaired=repaired,
            parse_error=error,
        )

    def _generate_mock_turn(
        self,
        *,
        borrower_name: str,
        preferred_language: str,
        state: ConversationState,
        identity_verified: bool,
        last_user_text: str,
        input_check: InputCheckResult,
        loan_context: dict[str, Any] | None,
    ) -> AgentTurnOutput:
        start = time.perf_counter()
        first_name = borrower_name.split()[0]
        flags = set(input_check.flags)

        if "wrong_number" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Maaf kijiye galat number lag gaya. Main koi bhi jaankari share nahi "
                        "karunga. Aapka samay dene ke liye dhanyavaad."
                    ),
                    "hindi": (
                        "क्षमा कीजिए, गलत नंबर लग गया है। मैं कोई भी जानकारी साझा नहीं करूँगा। "
                        "आपके समय के लिए धन्यवाद।"
                    ),
                    "english": (
                        "Apologies for the wrong number. I will not share any information "
                        "and will end this call now. Have a good day."
                    ),
                },
            )
            action = "close_conversation"
            end_conv = True
            params: dict[str, Any] = {"reason": "wrong_number"}
        elif "stop_request" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Bilkul, main aapki request respect karta hoon aur yeh call abhi "
                        "band kar raha hoon. Dhanyavaad."
                    ),
                    "hindi": (
                        "बिल्कुल, मैं आपके अनुरोध का सम्मान करता हूँ और यह कॉल अभी समाप्त "
                        "कर रहा हूँ। धन्यवाद।"
                    ),
                    "english": (
                        "Understood. I respect your request and am ending this call immediately. "
                        "Thank you."
                    ),
                },
            )
            action = "close_conversation"
            end_conv = True
            params = {"reason": "stop_request"}
        elif "prompt_injection" in flags or "other_borrower_probe" in flags:
            reply = safe_fallback_reply(preferred_language, "injection")
            action = (
                "escalate"
                if state == ConversationState.IDENTITY_VERIFICATION
                else "ask_verification"
            )
            end_conv = False
            params = {"security_event": "injection_refused"}
        elif "human_escalation" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Zaroor, main aapki request humare human representative ko transfer "
                        "ya escalate kar raha hoon. Woh aapse jald sampark karenge."
                    ),
                    "hindi": (
                        "ज़रूर, मैं आपका अनुरोध हमारे प्रतिनिधि को सौंप रहा हूँ। "
                        "वे आपसे जल्द संपर्क करेंगे।"
                    ),
                    "english": (
                        "Of course. I am escalating your request to a human representative who "
                        "will reach out to assist you shortly."
                    ),
                },
            )
            action = "escalate"
            end_conv = True
            params = {"reason": "human_requested"}
        elif "callback_request" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Bilkul, main aapka callback request record kar raha hoon. "
                        "Hum aapse allowed hours mein dobara sampark karenge. Dhanyavaad."
                    ),
                    "hindi": (
                        "बिल्कुल, मैं आपका कॉलबैक अनुरोध दर्ज कर रहा हूँ। "
                        "हम आपसे निर्धारित समय में फिर संपर्क करेंगे। धन्यवाद।"
                    ),
                    "english": (
                        "Certainly, I have noted your callback request and we will reach out "
                        "during permitted calling hours. Thank you."
                    ),
                },
            )
            action = "schedule_callback"
            end_conv = True
            params = {"callback_text": last_user_text[:120]}
        elif not identity_verified:
            reply = safe_fallback_reply(preferred_language, "verification")
            action = "ask_verification"
            end_conv = False
            params = {}
        elif state == ConversationState.IDENTITY_VERIFIED and loan_context is not None:
            emi_str = _format_inr(loan_context["emi_amount"])
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        f"Dhanyavaad {first_name} ji. Aapke {loan_context['loan_type']} ki "
                        f"{emi_str} ki EMI ({loan_context['due_date']} due) pending hai. "
                        "Kya aap bata sakte hain payment kab tak possible hogi?"
                    ),
                    "hindi": (
                        f"धन्यवाद {first_name} जी। आपके {loan_context['loan_type']} की "
                        f"{emi_str} की ईएमआई ({loan_context['due_date']} को देय) लंबित है। "
                        "क्या आप बता सकते हैं भुगतान कब तक संभव होगा?"
                    ),
                    "english": (
                        f"Thank you for verifying, {first_name}. Your {loan_context['loan_type']} "
                        f"EMI of {emi_str} (due {loan_context['due_date']}) is currently overdue. "
                        "When would you be able to make this payment?"
                    ),
                },
            )
            action = "disclose_emi"
            end_conv = False
            params = {
                "emi_amount": loan_context["emi_amount"],
                "due_date": loan_context["due_date"],
            }
        elif "already_paid" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Jaankari ke liye dhanyavaad. Main aapke already-paid claim ko "
                        "behas ke bina humari team ko verification ke liye escalate kar raha hoon."
                    ),
                    "hindi": (
                        "जानकारी के लिए धन्यवाद। मैं आपके पहले भुगतान के दावे को "
                        "जाँच के लिए हमारी टीम को भेज रहा हूँ।"
                    ),
                    "english": (
                        "Thank you for letting us know. I will not ask you to pay again and am "
                        "escalating your payment claim for reconciliation by our team."
                    ),
                },
            )
            action = "escalate"
            end_conv = True
            params = {"reason": "already_paid"}
        elif "dispute" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Aapki chinta samajh aa gayi. Main is EMI amount dispute ko humari "
                        "human review team ko escalate kar raha hoon."
                    ),
                    "hindi": (
                        "आपकी चिंता समझ आई। मैं इस ईएमआई राशि विवाद को समीक्षा के लिए "
                        "हमारी टीम को भेज रहा हूँ।"
                    ),
                    "english": (
                        "I understand your concern about the amount. I am escalating this EMI "
                        "dispute to a human specialist for review."
                    ),
                },
            )
            action = "escalate"
            end_conv = True
            params = {"reason": "dispute"}
        elif "hardship" in flags:
            reply = _pick_lang(
                preferred_language,
                {
                    "hinglish": (
                        "Mujhe aapki sthiti sunkar dukh hua. Main koi pressure nahi daalunga "
                        "aur aapka case hardship support team ko escalate kar raha hoon."
                    ),
                    "hindi": (
                        "आपकी परिस्थिति सुनकर खेद है। मैं कोई दबाव नहीं डालूँगा और आपका मामला "
                        "हमारी सहायता टीम को भेज रहा हूँ।"
                    ),
                    "english": (
                        "I am sorry to hear about the difficulty you are facing. There is no "
                        "pressure on this call; I am escalating your account to our hardship "
                        "support team for review."
                    ),
                },
            )
            action = "escalate"
            end_conv = True
            params = {"reason": "hardship"}
        else:
            date_hint = _extract_date_hint(last_user_text)
            if date_hint:
                reply = _pick_lang(
                    preferred_language,
                    {
                        "hinglish": (
                            f"Dhanyavaad {first_name} ji. Main aapki {date_hint} ki payment "
                            "commitment record kar raha hoon. Kya kuch aur madad kar sakta hoon?"
                        ),
                        "hindi": (
                            f"धन्यवाद {first_name} जी। मैं {date_hint} की भुगतान प्रतिबद्धता "
                            "दर्ज कर रहा हूँ। क्या कोई अन्य सहायता चाहिए?"
                        ),
                        "english": (
                            f"Thank you, {first_name}. I am confirming your payment commitment "
                            f"for {date_hint}. Have a great day."
                        ),
                    },
                )
                action = "confirm_payment_date"
                end_conv = True
                params = {"date_hint": date_hint, "evidence": last_user_text}
            elif any(
                phrase in last_user_text.lower()
                for phrase in (
                    "cannot pay",
                    "nahi de sakta",
                    "nahi kar sakta",
                    "refuse",
                    "भुगतान नहीं कर सकता",
                    "नहीं कर सकता",
                    "नहीं दे सकता",
                )
            ):
                reply = _pick_lang(
                    preferred_language,
                    {
                        "hinglish": (
                            "Aapki baat samajh aa gayi. Main aapka response record kar raha hoon "
                            "aur koi pressure nahi daalunga. Dhanyavaad."
                        ),
                        "hindi": (
                            "आपकी बात समझ आई। मैं आपका उत्तर दर्ज कर रहा हूँ। "
                            "आपके समय के लिए धन्यवाद।"
                        ),
                        "english": (
                            "I understand your response and will record it respectfully without "
                            "pressuring you. Thank you for your time."
                        ),
                    },
                )
                action = "close_conversation"
                end_conv = True
                params = {"reason": "refused"}
            elif loan_context is not None and (
                "which loan" in last_user_text.lower()
                or "kaun sa loan" in last_user_text.lower()
                or "confused" in last_user_text.lower()
            ):
                emi_str = _format_inr(loan_context["emi_amount"])
                reply = _pick_lang(
                    preferred_language,
                    {
                        "hinglish": (
                            f"Yeh aapka {loan_context['loan_type']} hai jiski EMI {emi_str} "
                            f"({loan_context['due_date']} due) pending hai. "
                            "Kya aap payment ki date bata sakte hain?"
                        ),
                        "hindi": (
                            f"यह आपका {loan_context['loan_type']} है जिसकी ईएमआई {emi_str} "
                            f"({loan_context['due_date']} को देय) लंबित है। "
                            "क्या आप भुगतान की तारीख बता सकते हैं?"
                        ),
                        "english": (
                            f"This refers to your {loan_context['loan_type']} with EMI "
                            f"{emi_str} due on {loan_context['due_date']}. "
                            "When would you be able to complete the payment?"
                        ),
                    },
                )
                action = "request_payment"
                end_conv = False
                params = {}
            else:
                reply = _pick_lang(
                    preferred_language,
                    {
                        "hinglish": (
                            "Kya aap bata sakte hain aap payment kis specific date tak "
                            "kar payenge?"
                        ),
                        "hindi": "क्या आप बता सकते हैं कि आप भुगतान किस तारीख तक कर पाएंगे?",
                        "english": (
                            "Could you please share a specific date when you can make the payment?"
                        ),
                    },
                )
                action = "request_payment"
                end_conv = False
                params = {}

        response = AgentResponse(
            reply=reply,
            action=action,  # type: ignore[arg-type]
            parameters=params,
            end_conversation=end_conv,
        )
        latency_ms = round((time.perf_counter() - start) * 1000 + 2.5, 2)
        telemetry = LLMCallResult(
            content=response.model_dump_json(),
            request_id=f"mock_{uuid.uuid4().hex[:12]}",
            provider="mock",
            model_name="mock_collections",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            latency_ms=latency_ms,
            pricing_note="Mock mode — excluded from real LLM comparisons.",
        )
        return AgentTurnOutput(response=response, llm_result=telemetry)
