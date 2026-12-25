# live walkthrough prep

this is a plain-language guide so you can explain the entire system yourself in the round 2 walkthrough.

## what this project is (30-second pitch)
Dellivery loses money when failed deliveries (NDRs) turn into returns (RTO). Instead of calling customers manually, our system handles the conversation (English, Hinglish, Hindi, Tamil), enforces every legal/business rule in code, asks for explicit confirmation, writes the fix to the courier's TMS with an idempotency key, reads it back to prove it landed, and surfaces exceptions in an ops console.

The core design idea is **"the model reads, code decides"**:
1. The model never invents dates, never calls the TMS, and never writes reply text for risky cases.
2. Code resolves dates (`app/dates.py`), decides policy (`app/policy.py`), runs the state machine (`app/states.py`), sends replies from fixed templates (`app/replies.py`), and executes verified writes (`app/executor.py`).
3. Every outbound message goes through one database-locked door (`app/outbound.py: release`) so a customer who says STOP is never messaged again.

## flow of one message (point to these files)
1. `app/eval_api.py` receives `POST /api/eval/conversations/{id}/messages`.
2. `app/service.py` locks the case row, saves the inbound message, and checks `policy.is_opt_out()` BEFORE any model call. If STOP, `outbound.stop()` cancels queued sends, withholds unreleased ones, writes one localized acknowledgement, and releases it.
3. Outside any DB lock, `app/interpret.py` runs `FallbackInterpreter` (LLM via `app/llm_anthropic.py` behind the PII guard in `app/llm_input.py`, with `RuleInterpreter` as deterministic fallback).
4. Still outside locks, `Service._with_pincodes()` checks any candidate pincode with the TMS (`TmsPort.check_pincode`).
5. Back under the case lock, `policy.decide()` returns one `Decision` (action, next state, fixed reply key, trace of every check).
6. If the customer confirmed (`confirm_yes`), `repo.confirm_and_create_intent()` creates an intent row (whose UUID is the idempotency key), moves the case to `write_pending`, and enqueues `execute_intent` in the same Postgres transaction.
7. `app/executor.py` commits `status='sent'` before calling the TMS. If the response is lost (timeout/5xx/429), it marks `unknown` and reads back before ever retrying. Only a `PRESENT` read-back marks `confirmed`. Exhausted or ambiguous cases go to `needs_review` for a human in the ops console.
8. `outbound.release()` re-checks `opted_out` under the case lock and returns only released text.

## the "wrong reschedule" role-play
Question: "A customer says we promised Thursday evening, but the courier shows Friday. What happened and what do you tell Dellivery's ops head?"
Answer structure:
1. Open the case timeline in the ops console (`/console/`). We keep three facts separate: what the customer said / model read (`interpretation`), what our rules decided (`decision` + `state_change`), and what the TMS actually accepted and showed (`intent_sent`, `intent_write_acked`, `intent_readback`, `intent_confirmed`).
2. Check which event diverged:
   - Did the date resolver misread the message? We trace the exact rule in `app/dates.py` and the confirmation message shown before `yes`.
   - Did the TMS lose a write response or lag on read-back? If read-back never confirmed, the intent moved to `needs_review` instead of blindly rewriting.
   - Did an operator override it manually? That is tagged `confirmed_via='operator'`, separate from verified automated rescues.
3. Explain prevention: never write twice before read-back, one open intent per case enforced by a Postgres partial unique index, immutable intent payload enforced by a DB trigger, explicit customer confirmation before writing, and human review for anything unverified.

## scoping trade-offs (why we cut what we cut)
- Modular monolith + Postgres-only queue (`FOR UPDATE SKIP LOCKED`), no Redis/Kafka: volume doesn't justify extra infrastructure, and keeping state change + job enqueue in one ACID transaction prevents lost jobs.
- Templates instead of model-written replies: "no refunds or discounts promised" becomes a testable invariant (`tests/test_service.py`).
- No real WhatsApp transport yet: evaluator calls HTTP directly; `outbound.queue/begin_dispatch/mark_accepted` already models an external dispatcher.
- No self-serve console signup or CSRF token: operators are created by CLI (`app/make_operator.py`); cookies are `HttpOnly`, `SameSite=Strict`, `Secure` behind proxy headers.
- Unset client values fail closed (`app/config.py`) instead of silently guessing business rules.

## week-1 rollout metrics
From `app/metrics.py` and `repo.state_counts()`:
- Verified rescue rate: `confirmed_via='readback' AND kind <> 'rto'` (never mixes RTO, operator overrides, or unverified writes).
- RTO confirmed rate: `confirmed_via='readback' AND kind = 'rto'`.
- Operator-resolved rate / `needs_review` backlog: measures how often the TMS or language layer needed a human.
- Duplicate writes: target strictly `0` (enforced by idempotency key + `one_open_intent_per_case` index).
- STOP compliance: 100% of post-opt-out messages withheld/cancelled (checked under case lock).
- Write failure/unknown rate: tracks TMS health.
- Cost per verified rescue: reported as `null` until measured with a live model key and per-call price.

## honest caveats to state upfront
- Until the real TMS adapter is plugged in (`app/wiring.py`), the live system runs against `FakeTms` in tests and returns 503 on `/api/eval/conversations`.
- The evaluation sets so far are rule-interpreter runs (83.3% frozen 1, 85.7% frozen 2, 0 wrong writes on frozen 2), not an independent blind set and not a live model run.
- Hindi and Tamil templates need native speaker review before real customer traffic.
- In web-chat eval mode there is no push channel, so reminders/escalations from the worker release on the customer's next turn.
