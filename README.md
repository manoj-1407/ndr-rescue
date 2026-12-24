# ndr-rescue

Dellivery NDR rescue, India AI Open round 2. Work in progress.

## status

| area | state |
|---|---|
| date resolver | done, tested (en, hinglish, hindi, tamil) |
| pii tokeniser, prompt guard, log scrubbing | done, tested |
| state machine, policy engine | done, tested |
| postgres schema, intents, locking | done, tested against real postgres |
| tenant isolation (composite keys, tenant-scoped repo) | done, tested against real postgres |
| business settings (no defaults, classes a to d, production startup check) | done, tested |
| conversations, messages, allow-listed event payloads, personal-data purge | done, tested against real postgres |
| tenant credential encryption (AES-256-GCM, rotation, retention) | done, tested against real postgres; not yet wired to the evaluator path |
| durable jobs and worker (leases, fencing, backoff, dead-letter, graceful stop) | done, tested against real postgres; only the purge handler exists, execute_intent waits for the tms |
| release door and stop (single visibility path, withheld/cancelled accounting, one acknowledgement) | done, tested with races on real postgres; not yet behind the evaluator routes |
| intent immutability (db triggers), executor with read-back reconciliation, needs_review, fake tms port | done, tested against real postgres and a fake tms; no real tms adapter, nothing guessed |
| reconcile settings (provisional 5 / 5s / 60s) and per-key tms rate limiter | done, tested |
| conversation service: start, message, pincode checks, confirm-then-write, inline executor, replies in en/hinglish/hi/ta, rule interpreter | done against the fake tms, tested. hi and ta wording needs a native reader. no real model client (no key) |
| evaluator routes on the real service, hmac tenant lookup, encrypted key storage, release-door-only responses; 503 until the tms adapter exists | done, tested against the fake tms |
| execute_intent worker handler (tells the customer once when the worker finishes a write), follow-up handler (one reminder, then escalation, re-checks stop under the case lock), runner process (`python -m app.runner`) | done, tested against the fake tms |
| model interpreter: http client to the messages api behind the pii guard, forced tool output, spans cut from the original text, rules fallback; tms port contract tests | client and contract tests done; NOT run against the live api (no key, no route) |
| ops console api: email+password (argon2id), hashed session tokens, lockout, case list and filters, detail with timeline, metrics, takeover, human message through the release door, hand-resolve of needs_review | api done and tested; no web ui yet |
| eval endpoints | contract stubs only, no agent behind them |
| tms adapter | blocked, needs the tms docs, nothing guessed |
| discovery doc | blocked, written from the transcript after the tms docs |
| ops console, auth | not started |

## run the tests

needs a local postgres (the concurrency tests use real row locks).

    createdb ndr_test
    DATABASE_URL=postgresql://ndr:ndr@localhost:5432/ndr_test REQUIRE_DB=1 pytest

without a database the db tests skip; `REQUIRE_DB=1` makes that a failure instead. to also check the
date resolver against the 300 sample conversations, set `NDR_PACK_DIR` to the unzipped pilot pack.

## ai usage log

claude (anthropic) wrote the first versions of the modules listed in the commit history, from a design
that the repo owner reviewed and approved in conversation. each entry below says what claude produced and
what the owner decided. the owner must read and be able to explain every file before submission.

| date | module | claude's part | owner's part |
|---|---|---|---|
| 2026-12-21 | app/dates.py | first version and tests | chose the window, sunday and negation rules from the brief |
| 2026-12-21 | app/pii.py, app/llm_input.py | first version and tests | chose to tokenise and to say the residual exposure out loud |
| 2026-12-21 | app/states.py, app/policy.py | first version and tests | chose rto confirmation, stop behaviour, fixed replies |
| 2026-12-21 | migrations, app/repo.py | first version and tests | chose intent id as idempotency key, one open intent per case |
| 2026-12-21 | app/eval_api.py, app/main.py | stub and contract tests | fixed contract came from the brief |
| 2026-12-21 | ARCHITECTURE.md | draft | to review and edit before submission |
| 2026-12-21 | docs/design.md (v1, v2) | schema and design proposals, hosting comparison, revision after review | to review; nothing in it is built until approved |
| 2026-12-22 | migrations/0002, app/repo.py, tests/test_tenancy.py | composite tenant keys, tenant-scoped repo, isolation matrix | approved the design; to read every repo function before submission |
| 2026-12-22 | app/config.py, policy.py changes | settings loader, policy reads limits from it | chose the four failure classes, to supply the real values from the client |
| 2026-12-22 | migrations/0003, app/events.py, repo messages and purge | event payload models, message store, retention purge | chose what may enter the audit log and what purge keeps |
| 2026-12-22 | app/crypto.py, migrations/0004, repo credential functions | encryption, keyring, rotation, tests | chose env-held keys, tenant id as associated data, no escrow |
| 2026-12-22 | migrations/0005, app/jobs.py, app/worker.py, app/eventlog.py | job queue, worker loop, outbox for intent writes, log privacy tests | chose at-least-once with fenced completion, error codes instead of messages |
| 2026-12-22 | migrations/0006, app/outbound.py, tests/test_release.py | release door, stop, initiated-send protocol, 40-round race tests | chose to state the guarantee on release and to document the external-delivery gap |
| 2026-12-23 | migrations/0007, app/executor.py, app/tms_port.py, app/tms_fake.py, app/metrics.py | intent guard, write/reconcile lifecycle, port contract, fake tms, outcome counts | chose the three read-back outcomes and that confirmation needs a read-back |
| 2026-12-23 | app/rate_limit.py, config.load_reconcile | token bucket per tenant key, reconcile settings | owner set the provisional numbers; 30 per minute came from the kick-off call |
| 2026-12-23 | migrations/0008, app/service.py, app/replies.py, app/interpret.py, repo helpers | conversation service, reply templates in four languages, rule-based interpreter, tests | chose fixed templates over model-written replies, and one release per turn; hi/ta text is mine and unreviewed by a native speaker |
| 2026-12-23 | app/eval_api.py, app/wiring.py, tests/test_eval_contract.py | routes on the real service, wiring from env, contract and log tests | kept the two routes and shapes exactly; 503 instead of fake data when no adapter |
| 2026-12-23 | app/handlers.py, app/runner.py, tests/test_handlers.py | worker handlers, followup scheduling, runner | chose to let the request path report an outcome when it can, and the worker only when it finished the write |
| 2026-12-23 | app/evalharness.py, eval/paraphrases.jsonl, docs/evaluation.md, interpreter and opt-out fixes | gold replay harness, 53 paraphrases, interpreter fixes from failure lists | fixed the phone-off false stop (real bug the gold set exposed); reported first-run and post-fix numbers separately |
| 2026-12-23 | app/llm_anthropic.py, FallbackInterpreter, tests/test_model_interpreter.py, tests/test_tms_contract.py | model client over httpx, fallback, port contract suite | no sdk dependency; model id and key only from env, never a default |
| 2026-12-23 | migrations/0009, app/ops_auth.py, app/ops_api.py, tests/test_ops_api.py | operator accounts, sessions, console api | operator actions reuse state machine, release door and settle_intent instead of new paths |
| 2026-12-24 | .github/workflows/ci.yml, app/make_operator.py | ci with postgres, fresh migrations, secret scan; operator cli | ci not yet run on github: the repo is not pushed |
