# Regulatory & Provider Policy Notes

> **Disclaimer:** VoiceOps AI is a synthetic-data portfolio and engineering evaluation platform. It does **not** claim regulatory certification, legal compliance, or real-world collections effectiveness. All borrower data is fictional, and no real outbound calls or payment collections occur.

## 1. RBI Recovery-Agent Calling Window Policy

- **Configured Window:** `08:00` to `19:00` in `Asia/Kolkata` (IST).
- **Source Reviewed:**
  - Reserve Bank of India (RBI) circular `RBI/2022-23/108` (*Outsourcing of Financial Services – Responsibilities of regulated entities employing Recovery Agents*, dated August 12, 2022), plus subsequent RBI Responsible Business Conduct directions reinforcing the `08:00`–`19:00` contact window.
  - Official domain: `https://www.rbi.org.in`
- **Review Date:** December 22, 2026.
- **Applicability & Rules Enforced in Simulation:**
  - Recovery-call simulation checks block/flag calls scheduled outside `08:00`–`19:00` IST unless explicitly authorized.
  - No harassment, intimidation, threats, public shaming, or fabricated legal consequences.
  - No disclosure of borrower loan details before identity verification or to unrelated third parties (wrong numbers).
  - No requests for OTPs, passwords, PINs, or card details.
- **Limitations:**
  - Real-world compliance requires legal review, licensed telephony, verified consent records, call recording retention governance, DND/TRAI scrubbing, grievance redressal workflows, and ongoing monitoring of RBI amendments (including directions taking effect in 2027).

## 2. Groq API Model & Pricing Verification

- **Verified Date:** December 22, 2026 (against Groq official docs).
- **Active Self-Serve Developer Plan Models Configured:**
  - `openai/gpt-oss-20b`: Supports strict `json_schema` structured outputs (`strict: true`). Listed pricing: `$0.075` / 1M input tokens, `$0.30` / 1M output tokens.
  - `openai/gpt-oss-120b`: Supports strict `json_schema` structured outputs (`strict: true`). Listed pricing: `$0.33` / 1M input tokens, `$0.71` / 1M output tokens.
  - `whisper-large-v3-turbo`: Multilingual transcription only (`$0.04` / hour of audio, 100 MB max file size).
  - `whisper-large-v3`: Multilingual transcription & translation (`$0.111` / hour of audio, 100 MB max file size).
- **Note on Legacy Models:** Older aliases such as `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` are noted as shifted to Enterprise-only / custom pricing tiers on Groq's current catalog, so defaults use verified Developer Plan models.
- **Strict Structured Output Rules on Groq:**
  - Every object must set `"additionalProperties": false`.
  - Every property must appear in `"required"`.
- **Cost Estimates:** Any USD costs displayed in VoiceOps AI are clearly labelled estimates derived only from verified pricing above; unknown/unlisted models display `N/A`.
