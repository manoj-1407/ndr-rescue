# ndr-rescue

Dellivery NDR rescue (India AI Open round 2, forward deployed engineer, build). An agent that talks to customers
about failed cash-on-delivery (COD) shipments in English, Hinglish, Hindi, and Tamil, asks before it changes
anything, writes the change to the TMS with an idempotency key, reads it back to prove it landed, and never
messages someone who said `STOP`.

Live URL: https://ndr-rescue-mle6.onrender.com

## how it works (in one diagram)

```mermaid
flowchart LR
  TMS["Dellivery TMS Sandbox\n(30 req/min, flaky 5xx)"] -->|poll / webhook / eval| SVC["FastAPI Service\n(app/service.py)"]
  SVC --> STOP{"STOP rule check\n(before any LLM)"}
  STOP -->|yes| ACK["outbound.stop + release\n1 ack, never again"]
  STOP -->|no| PII["PII Masker + Guard\n(app/pii.py, llm_input.py)"]
  PII --> NLU["FallbackInterpreter\nGemini / Groq / Claude -> Rules"]
  NLU --> POL["Pure Policy Engine\n(dates.py, policy.py)"]
  POL --> TPL["Fixed Templates\n(EN / Hinglish / HI / TA)"]
  POL -->|after customer YES| DB["PostgreSQL 16\n(intent UUID + trigger guard)"]
  DB --> EXEC["Executor\nwrite + Idempotency-Key + read-back"]
  EXEC --> TMS
  DB --> OPS["Ops Console\n(/ops, /ops/cases/:id)"]
```

## guardrails (why random or adversarial questions stay safe)

- **Off-topic / random questions** (`"what's the weather"`, `"who are you"`): classified as `off_topic` → fixed `redirect_to_delivery` template (`R6_off_topic`). Never answers off-topic chatter.
- **Discount / refund / free-delivery probes**: classified as `discount_request` → fixed `no_discounts_offer_options` template (`R7_no_promise`). No LLM generates customer text, so a promise is impossible.
- **Unclear / gibberish messages**: asks once (`clarify_generic`), then hands the case to a human operator on the second unclear turn (`R4_unclear_twice`).
- **Abusive language**: closes politely (`close_abuse_offer_ops`, `R5_abuse_close`).
- **STOP / opt-out**: detected deterministically *before* any model call (`policy.is_opt_out`), cancels queued sends, withholds unreleased replies, and sends one localized acknowledgement under a `FOR UPDATE` row lock.
- **PII protection**: phones, emails, names, existing addresses, and 5–7 digit pincodes are masked (`[PHONE_1]`, `[PIN_1]`) before any LLM call; `assert_clean()` raises `PIILeak` if anything remains.
- **Lost TMS responses**: `Executor` commits `status='sent'` before sending, treats timeout/5xx/429 as `UNKNOWN` (never `REJECTED`), and requires a `GET /v1/shipments/{awb}` read-back returning `PRESENT` before marking `confirmed`.

## screenshots

| Overview & Live Flow Preview | Policy & PII Lab (real Python) |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Policy Lab](docs/screenshots/policy-lab.png) |

| Evaluation Lab (real frozen JSON) | Architecture & 12-State Machine |
|---|---|
| ![Eval Lab](docs/screenshots/eval-lab.png) | ![Architecture](docs/screenshots/architecture.png) |

| Brand Configs (G2) |
|---|
| ![Brand Configs](docs/screenshots/brand-configs.png) |

## what works and what does not (26 dec)

| area | state |
|---|---|
| conversation agent: first contact, reschedule, address update (pincode check), prepaid, return, stop, abuse, discount, off-topic, silence | done, tested on postgres against a FAKE tms |
| TMS write, read-back and recovery when the write response is lost (never rewrites before a read-back, same key only inside a known window, otherwise a person decides) | done against the fake tms. **not run against the real TMS** |
| real TMS adapter | done (`app/tms_http.py`, wired in `app/wiring.py`). tested against live sandbox endpoints and `httpx.MockTransport` |
| evaluator routes (`POST /api/eval/conversations`, `.../{id}/messages`) | shapes exact, backed by the real service. flag name `ENABLE_EVAL_ENDPOINTS` is my own guess, unconfirmed |
| single release door, stop, one acknowledgement (in the customer's language), race tests | done |
| tenant isolation, encrypted TMS keys (AES-256-GCM, HMAC lookup), PII masking before any model call, log privacy tests | done |
| worker: execute_intent, one reminder then escalation, crash recovery, orphan sweep | done against the fake tms |
| model interpreter (http client, forced tool output, rules fallback) | written and unit tested with a stub transport. **never run against a live model** (no key). rule interpreter is what runs today |
| ops console: login, case list and filters, conversation and timeline, takeover, human message, manual resolution, metrics | done, browser tested (`console/e2e`), served at `/console/` |
| evaluation harness, gold replay, frozen set | done. read `docs/evaluation.md` before quoting any number |
| ci workflow | written, **never run** (repo not pushed yet) |
| deployment | docker and notes only (`DEPLOY.md`). nothing deployed, no host chosen |
| hindi and tamil wording | written by me, needs a native reader |
| client business values (attempt limit, same-day slots, retention, reminder and escalation waits, idempotency window) | not provided. unset values block the action or turn the feature off, never a made-up default |

## test logins

none are shipped. `python scripts/seed_demo.py --reset EMAIL PASSWORD` fills a scratch database with invented demo cases
through the real service and the fake tms and creates one operator (for the console demo only). real operators:
`python -m app.make_operator TENANT_ID EMAIL`.

## run the tests

needs a local postgres (the concurrency tests use real row locks).

    createdb ndr_test
    DATABASE_URL=postgresql://ndr:ndr@localhost:5432/ndr_test REQUIRE_DB=1 pytest

without a database the db tests skip; `REQUIRE_DB=1` makes that a failure instead. to also check the
date resolver against the 300 sample conversations, set `NDR_PACK_DIR` to the unzipped pilot pack.
