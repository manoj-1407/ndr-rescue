# Discovery note: Dellivery NDR rescue pilot

**Client:** Dellivery (2,000 D2C brands)  
**Sponsor:** Ritu Malhotra (Head of Last-Mile Operations, Gurugram)  
**Other stakeholders:** Karan (TMS engineer), Fatima (NDR desk lead), Legal  
**Placement:** Forward Deployed Engineer (5-day build)

---

## 1. Users and today's process

Today, about 18% of Dellivery's cash-on-delivery (COD) shipments fail on the first delivery attempt and raise a Non-Delivery Report (NDR). A 40-person NDR desk in Gurugram works through spreadsheets and calls customers manually.

- Reach rate is roughly 35%, often after the courier has already marked the shipment for Return-to-Origin (RTO).
- Each RTO costs the brand INR 150–200 in two-way freight, causing brand churn.
- Customers reply in English, Hinglish (Roman script), Hindi (Devanagari), and Tamil, and some are angry or abusive.

## 2. Goals and success metrics (4-week pilot)

Client targets from the brief:
- **Reach:** Contact every NDR customer within 30 minutes of the failed attempt, in their language.
- **RTO rate (pilot brands):** Down from 31% to below 24%.
- **Re-attempt success:** Above 70%.
- **Median time to resolve:** Under 2 hours.
- **Unit cost (kick-off call):** AI + messaging cost per rescued shipment under INR 10 for finance sign-off.

Operational safety metrics tracked in `app/metrics.py` and `/api/ops/metrics`:
- **Verified rescue rate:** Reschedule, address update, or prepaid conversion confirmed by TMS read-back (kept separate from RTO confirmations and manual operator resolutions).
- **Duplicate writes:** Strictly 0.
- **STOP compliance:** 100% of post-opt-out outbound messages withheld or cancelled.

## 3. Scope and non-scope

### In scope (5-day pilot)
- Automated outbound first contact and multi-turn conversation (English, Hinglish, Hindi, Tamil) via evaluator/web-chat channel.
- Structured outcomes: delivery reschedule (today to +3 days IST, no Sundays, slots `morning` / `afternoon` / `evening`), address update (`line1`, `landmark`, `pincode` with serviceability check), COD-to-prepaid conversion, and explicit-confirmation RTO.
- Idempotent TMS integration (`Idempotency-Key` header, 30 req/min per-key rate limiting, 5xx/429 handling, paginated NDR feed, read-back reconciliation when write responses are lost).
- One reminder on silence, then escalation to the ops desk.
- Ops console (`/console/`): live case list with filters, conversation + separated event timeline, human takeover, human messaging through the release door, manual resolution of `needs_review` intents, and metrics.
- Safety controls: PII masking before LLM calls and in logs, zero discount/refund promises, deterministic STOP opt-out.

### Out of scope (for this 5-day placement)
- Live WhatsApp Business / Twilio / Gupshup transport integration (modeled via `outbound` queue/dispatch; evaluator routes use synchronous HTTP chat).
- Outbound voice calls for non-responders (listed as a future/bonus channel).
- Self-serve brand onboarding or operator signup UI (operators are provisioned via CLI `app.make_operator`).
- Multi-region or Redis-backed distributed queues (volume of ~2,000 NDR events fits a modular monolith on PostgreSQL 16).

## 4. Constraints and risks

- **Flaky TMS & lost responses:** The TMS drops responses, returns 5xx errors, and enforces 30 req/min per key. Retrying a write without an idempotency key previously caused duplicate courier runs. *Mitigation:* persist intent UUID before sending, send `Idempotency-Key`, never re-write after `sent` without a read-back, and escalate unconfirmed writes to `needs_review`.
- **Legal / PII:** No customer phone numbers or addresses in third-party AI logs. *Mitigation:* `app/pii.py` + `app/llm_input.py` tokenise phones, names, emails, pincodes, and known addresses before any LLM call and fail closed (`PIILeak`). Residual risk: customer-typed *new* street text still reaches the model for span extraction (documented in `ARCHITECTURE.md`).
- **Consent (STOP):** *Mitigation:* `policy.is_opt_out` runs before the model, `outbound.stop` + `outbound.release` enforce opt-out under the row lock, and `POST /v1/shipments/{awb}/opt-out` syncs opt-out to the TMS.
- **Unreviewed Hindi/Tamil copy:** Templates in `app/replies.py` should be reviewed by native speakers before production rollout.
- **Unset client parameters:** Max attempts, same-day slots, retention periods, and reminder/escalation waits are configurable in `app/config.py` and fail closed or degrade visibly in `/healthz` rather than guessing defaults.
