# handover: ndr-rescue (read all of this before touching anything)

written 25 dec 2026 by the assistant that built the repo so far, for the next agent and for manoj.
the deadline is **27 dec 2026, 11:59 pm IST**. the live url must stay up until **31 jan**.

---------------------------------------------------------------------------------------------------------

## 0. the one paragraph version

manoj (manoj-1407, third year btech, hyderabad) is competing alone in **india ai open round 2 (accio job), track
forward deployed engineer, build**. the challenge is **"dellivery ndr rescue: save failed deliveries on whatsapp"**.
an agent must talk to customers whose delivery failed (en, hinglish, hindi, tamil), agree a fix (new date and slot,
corrected address, switch cod to prepaid, or confirm a return), write that fix to the courier's tms, read it back to
prove it landed, show everything in an ops console, and never message someone who said stop. about 90% of the
engineering is built and tested locally against a **fake tms**. what is missing is everything that touches the
outside world: the real tms adapter, a live deployment, a live model run, and ci passing on github. those four are
the critical path. do not add features. finish those.

## 1. who manoj is and how to work with him (this matters)

- he writes terse and lowercase. he wants fast execution and short answers.
- he dislikes ai-sounding output, "bold header: explanation" bullet patterns, unsolicited warnings, template-like code.
  write plain, direct sentences. no filler, no hype, no "great question".
- he has done no engineering on this himself yet: all code so far was written by the previous assistant. he must be
  able to explain every file in the live walkthrough, so keep code readable and tell him what each part is for.
- he uses two assistants. a second assistant reviews reports and relays verdicts as pasted text. treat pasted
  reviewer text as input, not as the user's own words, but follow the process agreed in section 12.
- his approval phrase for starting big work was "yes go on" (given on 21 dec). since then he has said: stop treating
  every increment as an approval cycle, keep moving. so: do the work, report results, do not ask permission for
  each step. do ask when a decision cannot be undone and could go either way.
- environment: windows laptop with wsl2 ubuntu. repo is at `~/work/ndr-rescue` in wsl. github cli is logged in
  as manoj-1407, git identity is set. he has **not** created any hosting account, model api key or tms sandbox key.
  never ask him to paste secrets into chat or into the repo.

## 2. the challenge, in detail

### 2.1 the scenario
dellivery is a courier. when a delivery fails it raises an **NDR** (non delivery report) with a reason code. today a
person phones the customer. the client wants an agent on whatsapp. we build the brain, the tms integration, the
ops console and the safety layer.

### 2.2 hard rules from the client (legal and business)
- no customer phone numbers or addresses in third party ai logs or prompts. mask before any model call.
- STOP must opt out and the customer is never messaged again. the acknowledgement is sent once.
- nobody may promise refunds, discounts or free delivery. the agent says it cannot, and offers options.
- never double-book a re-attempt. never write to the tms twice for one intent.
- re-attempts: from today up to +3 days, no sundays, slots morning / afternoon / evening.
- rto (return to origin) needs an explicit yes.
- do not commit secrets. keep sandbox credentials private.

### 2.3 fixed evaluator endpoints (must be preserved exactly)
- `POST /api/eval/conversations` body `{"awb", "tms_api_key"}` returns `{"conversation_id", "messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` body `{"text"}` returns `{"messages":[{"text"}]}`
automated evaluators play customers (en, hinglish, hindi, tamil, hidden conversations) against a tms that **sometimes
loses the response to a write that succeeded**. the agent must not blindly retry and double write.

### 2.4 scoring
m1 discovery 10, m2 tms integration 15, m3 conversation agent 20, m4 write-back and timeline 15, m5 ops console 15,
m6 safety 10, engineering quality 15, bonus up to +30. there is also a live ai walkthrough that tests understanding:
expect to explain a wrong reschedule to dellivery's ops head, scoping trade-offs, and week-1 rollout metrics.

### 2.5 submission requirements
public repo created after 21 dec 12am, commits spread across five days, no secrets in history, README (setup, test
logins, feature status, **ai usage log**), ARCHITECTURE.md, live url up until 31 jan. the ai usage log in the readme
must stay accurate: log what the ai wrote and what was decided by manoj.

## 3. current state (honest)

repo: https://github.com/manoj-1407/ndr-rescue (public, 30 commits, history preserved, last local commit `876fecd`).

| area | state |
|---|---|
| conversation agent (reschedule, address, prepaid, rto, stop, abuse, discount, off-topic, silence) | built, tested vs fake tms |
| tms write + read-back reconcile + lost-response handling | built vs fake tms. never run vs real tms |
| **real tms adapter** | **not built.** official spec never obtained. evaluator start route returns 503 |
| evaluator routes | exact shapes, backed by real service. env flag name is a guess |
| release door, stop, tenant isolation, encrypted keys, pii masking, log privacy | built and tested |
| worker (execute_intent, reminder, escalation, orphan sweep) | built vs fake tms |
| model interpreter | http client written, stub-tested, **never run live** (no key). rules interpreter runs today |
| ops console (react+vite) + ops api | built, browser tested |
| evaluation harness + datasets | built. numbers in section 9 |
| ci | written, **failing on github** (section 4) |
| deployment | dockerfile and notes only. nothing deployed |
| docs/discovery.md (m1) | **not written** (needs tms docs) |
| hindi/tamil wording | written by the assistant, needs native review |

684 tests pass locally on postgres 16 (118 s). the console browser test passes 17 steps.

## 4. immediate blocker 1: ci is red

github actions run id `51626573674` (workflow `ci`, job `test` failed in ~26 s, job `secrets` passed).
get the log:

```bash
cd ~/work/ndr-rescue
gh run view 51626573674 --log-failed | tail -80
```

**update:** the cause was reproduced locally ("multiple top-level packages discovered: app, eval, console, migrations") and fixed in the next commit by adding `[tool.setuptools] packages = ["app"]` to `pyproject.toml`. confirm the run is green after pushing; if it is still red, read the log. original checklist:
1. `pip install -e ".[dev]"` with `pyproject.toml`: there is no `[tool.setuptools]` package config. with several
   top-level dirs (`app`, `tests`, `eval`, `scripts`, `console`) setuptools auto discovery raises "multiple top-level
   packages discovered". fix: add `[tool.setuptools] packages = ["app"]` (or `py-modules = []` and install deps only via
   `pip install -r`). this is the most likely cause.
2. the migration step calls `db.migrate(c)`; check `migrations/` path resolution works from the runner's cwd.
3. python 3.13 vs local interpreter, `psycopg[binary]` wheel availability.
4. tests import `tests.test_service` etc; make sure `tests/__init__.py` exists or add `pythonpath = ["."]` to pytest config.
after the fix, push and wait for green before anything else. the Dockerfile does `pip install .` with the same
pyproject and will hit the same packaging problem, so fixing it fixes both.

## 5. immediate blocker 2: the tms specification

nothing guessed so far: not endpoint paths, not field names, not idempotency header names, not read-back timing. the
pilot pack readme says the docs are served at the root of `https://d1koyi9gmfyw6w.cloudfront.net/` and that a sandbox
tenant (and key) is created with `POST /v1/sandbox/tenants`. the build environment of the previous assistant could
not reach that host (robots/proxy). manoj can open it in his browser. **get these from him: saved pdf/html of every
docs page, or an openapi json.** the dataset zip is not a substitute for the spec.

what must be extracted from the docs, because the code is waiting for exactly this:
- how to fetch an ndr case by awb (fields: attempt number, reason code, payment mode, brand, preferred language,
  customer contact fields). maps to `TmsPort.get_ndr_case`.
- pincode serviceability endpoint. maps to `check_pincode` (return bool or None when unknown).
- write operations: re-attempt (date, slot), address update (line1, landmark, pincode), cod to prepaid, rto confirm.
  maps to `TmsPort.write(IntentRequest)`. what does success look like, what are rejection codes.
- **idempotency**: is there an idempotency key header? what is its window? what happens on replay (same result,
  409, duplicate)? this decides the `IDEMPOTENCY_WINDOW_MINUTES` setting and whether retry-with-same-key is allowed.
- **read-back / eventual consistency**: which endpoint shows the applied change, how long until visible, how to tell
  "not yet" from "never happened". maps to `TmsPort.read_back` returning PRESENT / ABSENT / INCONCLUSIVE.
- rate limits (headers, 429 behaviour), pagination, auth header format, error shapes, timeouts.
- the way the tms "loses the response": timeouts, 5xx after apply, connection reset? this is the failure the evaluator injects.

then implement `app/tms_http.py` (name it as you like) satisfying `app/tms_port.py`, register it as the `port_for`
in `app/wiring.py` (currently `no_adapter` raising `TmsNotConfigured` → 503), and add its factory to `ADAPTERS` in
`tests/test_tms_contract.py` so it must pass the same contract tests as the fake. use `httpx` with explicit timeouts.
translate transport errors: timeouts or connection loss **after sending a write** must become `WriteOutcome.UNKNOWN`,
never `REJECTED`. a clear 4xx rejection is `REJECTED`. 429 is "throttled, not sent" (see `rate_limit.py`).
tenant credentials: `repo.load_credential(conn, tenant, keyring)` returns the decrypted key; never log it
(`Secret` masks repr).

also write `docs/discovery.md` (milestone m1, 10 points): from the kickoff transcript manoj has, plus the tms docs.
what the client does today, where it hurts, what we measure, what we assumed and what we asked. keep it factual.

## 6. other things manoj must provide or decide (ask once, early)

1. the **evaluator flag**: the exact env var or setting the challenge says turns eval endpoints on, if any. our
   `ENABLE_EVAL_ENDPOINTS=1` is invented. if the brief names none, the routes can simply be always on in the deployed
   build, but check.
2. **client business values**, only if given in the brief/kickoff: max attempts (`MAX_ATTEMPTS`), same-day slots
   (`SAME_DAY_SLOTS`), message retention days, credential retention days, reminder wait, escalation wait,
   idempotency window. if not given, leave them unset: unset values block the action or switch the feature off safely.
   never invent defaults. (reconcile settings 5 attempts / 5 s / 60 s cap / 50-100% jitter are owner-provisional and
   configurable.)
3. **hosting**: needs postgres 16 + one web process + one worker process (same image). render, railway or fly.io are
   all fine. manoj creates the account himself. the repo has a Dockerfile (builds the console then the api), a
   docker-compose for local, `.env.example`, `DEPLOY.md`. nothing has been built with docker yet: expect small fixes
   (npm ci needs the package-lock, which exists).
4. optional: an **anthropic api key** and a model id (env `ANTHROPIC_API_KEY`, `INTERPRETER_MODEL`; no default model
   is assumed) and a per-call price, to score the model interpreter. without it the rules interpreter runs.
5. a native reader for the hindi and tamil templates in `app/replies.py`.

## 7. architecture in one page (so you can change it safely)

modular monolith. python 3.13, fastapi, postgresql 16 only (no redis). react+vite console served by the api.

flow of one customer message (`app/service.py`):
1. lock the case row, store the inbound text. stop is detected **by rules before any model** (`policy.is_opt_out`),
   then `outbound.stop` marks the case, cancels queued messages, withholds unreleased ones, writes one ack.
2. interpret outside any lock: `ModelInterpreter` (pii-masked prompt, forced tool output) with `RuleInterpreter` as
   fallback (`FallbackInterpreter`; stop and abuse never wait on the model). pincode checked with the tms outside locks.
3. lock again, fresh snapshot, `policy.decide(...)` (pure function: interpretation + snapshot + today → Decision),
   apply it: state transition, counters, proposal, template reply key.
4. customer says yes → `repo.confirm_and_create_intent` creates the intent (idempotency key = intent uuid), moves the
   case to write_pending and enqueues an `execute_intent` job in one transaction. executor runs inline; if the tms is
   slow the worker finishes and the customer gets the outcome message exactly once.
5. `outbound.release(tenant, conversation)` is the **only** path text reaches a customer. it re-checks consent under
   the case lock. the evaluator routes return exactly what release returned. never bypass it.

key invariants (tests guard them; do not weaken):
- the model never produces dates, tms fields, or reply text. it returns intent, language, confidence and character
  spans; text comes from templates (`app/replies.py`) and values our own code resolved (`app/dates.py`).
- no write before a customer yes; rto needs explicit yes. confirmation uses the stored proposal.
- intent lifecycle is enforced by a db trigger: pending→sent→(confirmed|failed|unknown); unknown→(confirmed|failed|sent|needs_review);
  needs_review→(confirmed|failed). confirmed requires read-back PRESENT (or an operator from needs_review).
- unknown outcome: **never write again before a read-back.** absent + idempotency window known and open + write not
  acknowledged → retry the same key. acknowledged-but-absent → wait, bounded. inconclusive → backoff, then needs_review.
- tenant isolation: every repo function takes `tenant_id` as its second argument, composite foreign keys, matrix test
  in `tests/test_tenancy.py` that fails if a new function lacks a guard row.
- events are immutable and allow-listed (`app/events.py`, pydantic models, `extra=forbid`, no 5-digit runs). raw text
  lives only in `messages`, purgeable by retention.
- tms credentials: AES-256-GCM, fresh nonce, aad `tenant:{id}`, keyring from env, hmac lookup (`TENANT_LOOKUP_SECRET`).
- jobs: postgres queue, `FOR UPDATE SKIP LOCKED`, leases, fencing tokens, jittered backoff, dead-letter → escalate.

module map: `app/policy.py` (rules), `states.py` (state machine), `service.py` (turn flow), `interpret.py`,
`llm_anthropic.py`, `llm_input.py` (pii guard), `replies.py` (templates), `dates.py`, `pii.py`, `executor.py`,
`tms_port.py` (interface), `tms_fake.py`, `rate_limit.py`, `jobs.py`, `worker.py`, `handlers.py`, `runner.py`,
`outbound.py` (release door), `repo.py` (all sql), `crypto.py`, `config.py`, `eval_api.py`, `ops_api.py`,
`ops_auth.py`, `evalharness.py`, `wiring.py`, `main.py`; `migrations/0001..0009`; `console/` (react); `tests/`.

config classes in `config.py`: A blocks the action (MAX_ATTEMPTS, SAME_DAY_SLOTS), B refuses production startup
(retention days), C degrades and shows in `/healthz` `config_incomplete` (reminder/escalate waits), D safe when unset
(idempotency window → never retry after absent; hand-back), E engineering reconcile settings.

## 8. how to run things

```bash
# postgres in wsl: sudo apt install postgresql; then create role/db used by tests:
sudo -u postgres psql -c "CREATE USER ndr WITH SUPERUSER PASSWORD 'ndr';" -c "CREATE DATABASE ndr_test OWNER ndr;"
cd ~/work/ndr-rescue && python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"           # will fail until the packaging fix in section 4
export DATABASE_URL=postgresql://ndr:ndr@localhost:5432/ndr_test REQUIRE_DB=1
pytest -q                          # ~2 min. add NDR_PACK_DIR=/path/to/pack to include the gold-data test
# console demo
python scripts/seed_demo.py --reset ops@demo.example demo-password-1   # RESETS the database it points to
cd console && npm ci && npm run build && cd ..
TENANT_LOOKUP_SECRET=$(python3 -c "print('d'*40)") uvicorn app.main:app --port 8000   # then open /console/
node console/e2e/console.spec.cjs http://localhost:8000     # needs playwright installed
# evaluation
python -m app.evalharness path/to/sample_conversations.jsonl /tmp/out     # RESETS the database
```
if a mass of tests error at once, postgres is down, not the code.

## 9. evaluation: what the numbers are and are not

harness: `app/evalharness.py` replays conversations through the real service on postgres + fake tms and scores
action, write correctness, confirmation, language, duplicates, false rescues, verified rescues, cost per rescue.

| set | n | action accuracy | note |
|---|---|---|---|
| supplied gold (development) | 300 | 100% (first run 17.7%) | rules were fixed against it, so it proves the pipeline, not generalisation |
| paraphrases (development) | 53 | 90.6% (first blind run 77.4%) | no longer held out |
| frozen 1 | 54 | 83.3% | 3 wrong writes = address bug, since fixed; now a development set for that |
| frozen 2 | 42 | 85.7% | written after the fix, scored once, 0 wrong writes. misses: rto/prepaid/off-topic vocabulary |

caveats to repeat everywhere: the sets were written by the same assistant that wrote the rules, so "frozen" means
unseen by the rules, not independent. the model interpreter has not been scored. cost per verified rescue is **not
measured** (reported null) because the rules make no model calls. the tms is fake. never quote 100% as validation.

next evaluation steps: (a) run `ModelInterpreter` (via `python -m app.evalharness ... --model` with env key, model id,
`USD_PER_MODEL_CALL`) on both frozen files **without editing them**; compare rules vs model per language and per
action; record tokens and cost per verified rescue; (b) write a third set that someone other than the rule author
produces (manoj, or a different agent without access to `interpret.py`); (c) test against the real sandbox tms
end to end once the adapter exists, including injected lost responses.

known rule weaknesses (good targets for the model, do not hand-tune on frozen files): returns phrased as "i'd rather
not keep it", prepaid phrased as "pay by card online", off-topic questions, long noisy messages, mixed scripts.

## 10. plan and dates

| when | target |
|---|---|
| 25 dec (today) | fix ci. get tms docs + sandbox key from manoj. start the real adapter. choose host and create account |
| 26 dec | adapter finished and passing contract tests vs the real sandbox. deploy web + worker + managed postgres. run the six demo scenarios live. model run if key exists. discovery.md |
| 27 dec | final verification: fresh clone builds, ci green, live url answers the two eval routes with a real awb, console login works, readme/architecture/ai usage log accurate, submit before 11:59 pm IST. submit early, not at 11 pm |
| to 31 jan | keep the live url up. do not rotate secrets or reset the db in a way that breaks it |

the six demo scenarios to run on the deployed app (record screenshots or a short screen capture for the walkthrough):
1. reschedule: customer asks for a day and slot, agent asks to confirm, yes, tms write, read-back confirms, console shows verified rescue.
2. address correction with a valid pincode (and one with an invalid pincode that is refused).
3. STOP: one acknowledgement, nothing after, nothing in the console queue sent.
4. lost tms response: write applied but response lost → no second write, read-back confirms (or needs_review in the console).
5. silence: one reminder, then escalation after the configured waits.
6. human takeover from the console and a manual resolution.

## 11. what to do if the real tms behaves differently from the fake

the fake (`tms_fake.py`) was written from the brief, not the docs. when the real behaviour differs (e.g. no idempotency
header, read-back lag, address update rejects some fields), change the **fake and the contract tests first** so they
describe reality, then adapt `executor.py` only if the lifecycle rules above are actually violated. do not relax
"never write again before read-back" to make a test pass. explain any change in the ai usage log.

## 12. process rules that were agreed (keep following)

- small separate commits, each with tests; run the full postgres suite before committing; never claim a test passed
  without running it. commit trailers used so far: `Co-Authored-By: <agent> <noreply@anthropic.com>`.
- preserve commit history (never force push, never rewrite). the competition checks commits across five days.
- keep the readme status table and ai usage log current at every commit.
- do not invent: tms endpoints or fields, business values, evaluator flag names, accuracy numbers.
- report: commits, files, tests run and results, blockers. say plainly what was not verified.
- feature freeze: no new infrastructure. allowed: the adapter, bug fixes, deployment, live evaluation, docs, native
  language review, and the walkthrough preparation.

## 13. known defects, risks and cheap improvements

known:
- ci red (section 4). docker image never built.
- `eval_api.get_service` builds the service on first request from env; errors in env give 503, check `/healthz`.
- hi/ta templates unreviewed. the stop ack is localised (en, hinglish, hi, ta).
- `outbound.stop` ack text language comes from detection on the stop message; a one or two word english message keeps
  the stored language.
- the reminder/escalation message in the evaluator (web chat) has no push channel: it is released on the customer's
  next turn. say so in the walkthrough. a real whatsapp channel would dispatch via `outbound.queue/begin_dispatch`.
- address extraction is heuristic (`interpret._address_parts`); the model span path is the better extractor, validate
  it the same way (length, no question marks) before confirming.
- the ops console has no csrf token (cookie is httponly, samesite=strict, json only). acceptable for the demo; mention it.
- operators are created by cli; the console has no signup. tenant ids appear after the first evaluator call.

cheap improvements if time remains after the critical path (in this order):
1. model interpreter live run and comparison table in `docs/evaluation.md`.
2. confirm the policy rules match the exact wording of the client rules (re-read section 2.2 against `policy.py`).
3. a `/metrics` panel for week-1 rollout: rescue rate, verified vs operator-resolved, escalation rate, stop rate,
   median time to rescue, duplicate-write count (must be 0). the walkthrough asks for week-1 metrics: prepare the answer.
4. walkthrough prep (below).

## 14. walkthrough preparation (manoj must be able to answer these himself)

- explain the "wrong reschedule" role-play: customer was told thursday evening but the courier shows friday. what
  happened (lost response, read-back lag, manual override), what the timeline shows, what we tell the ops head
  (facts from the event timeline, what the system did and did not do, how to fix, how we prevent: never write again
  before read-back, needs_review queue). practise this with the console timeline open.
- scoping trade-offs: what was cut (real whatsapp transport, sse, redis, multi-tenant signup, native-language polish)
  and why; why a modular monolith and postgres-only queue; why templates not model-written replies.
- week-1 rollout metrics: verified rescue rate, % needing human, duplicate writes (0), stop handled (100%), time to
  rescue, model cost per verified rescue, tms error rates. define each and how it is computed (`metrics.py`).
- be able to walk the turn flow in section 7 and point at the file for each step.
- be honest about what is fake vs real. the evaluation caveats in section 9 are part of the answer.

## 15. glossary

ndr = non delivery report. awb = air waybill (shipment id). rto = return to origin. cod = cash on delivery.
intent = one requested change (reschedule/address_update/prepaid/rto) with a uuid used as the idempotency key.
read-back = asking the tms after a write whether it shows. release door = `outbound.release`. needs_review = a write
nobody could verify, waiting for a person. frozen set = evaluation file never used to change the rules.

## 16. first hour checklist for the next agent

1. read this file, `README.md`, `ARCHITECTURE.md`, `docs/design.md`, `docs/evaluation.md`.
2. `gh run view 51626573674 --log-failed`, fix packaging, push, get ci green.
3. ask manoj for: tms docs pages (pdf/html), sandbox key kept on his machine, evaluator flag name, client values, host choice.
4. run the suite locally to establish a baseline (684 passed on 24 dec).
5. implement the adapter against the contract tests; deploy; run the six scenarios; update docs; submit early on 27 dec.
