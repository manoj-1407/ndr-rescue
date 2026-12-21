# schema and design review (v1 proposal)

status: proposal for review. no code has changed since the first slice (7 commits, 331 tests). nothing
here is built until it is approved. tms-specific fields are deliberately absent: they stay behind an
adapter until the tms docs exist.

tags used below: **mandatory** (the brief asks), **necessary** (needed to make a mandatory feature
reliable), **optional** (differentiation, only after the rest).

## 1. what is locked now and what waits

locked in this design (expensive to change later):

1. tenancy and tenant isolation
2. case identity
3. conversations, messages and the append-only event log
4. action intents, supersession and crash recovery
5. scheduled jobs (reminders, escalation, intent execution, reconcile)
6. tenant credential storage
7. the evaluator contract and its boundary to the internals

deferred, because each is additive (a new table or column later, no rewrite):

- users, sessions, roles (auth)
- brand configuration (G2)
- llm usage and cost ledger (G1)
- metric roll-ups
- anything shaped by the tms docs

## 2. review of the first slice

what stays as is: `dates.py`, `pii.py`, `llm_input.py`, `states.py`, `policy.py`, the row-lock approach
in `repo.py`, the append-only events trigger, the intent-id-as-idempotency-key decision. history is
preserved; changes arrive as `0002_*.sql` and new commits, `0001` is not edited.

problems i found in my own v0, and what fixes each:

| # | problem | consequence | fix |
|---|---|---|---|
| 1 | repo functions take a case id and nothing else | a leaked or guessed id reads or writes another tenant's case | every function takes the tenant first and filters on it (section 3) |
| 2 | events and intents point at a case by id only | a row could point at tenant A's case while carrying tenant B's id | composite foreign keys `(case_id, tenant_id)` |
| 3 | the tenant row stores only a hash of the tms key | a hash cannot authenticate the next call, so reminders and retries after a restart cannot reach the tms | encrypted credential column (section 4) |
| 4 | `claim_next_intent` marks an intent `sent` and commits before the http call | a worker crash between the two leaves an intent stuck as `sent` with nothing to recover it | jobs with a lease, and reconcile-before-retry (section 6) |
| 5 | an intent's payload can be updated | a retry with the same idempotency key could carry different parameters | payload immutable by trigger |
| 6 | no conversations or messages | the evaluator's `conversation_id` and the console's conversation view have nothing to read | `conversations` and `messages` tables |
| 7 | case unique on `(tenant, awb)` | a second ndr for the same shipment (attempt 2) collides with the first | unique on `(tenant, awb, attempt_no)` |
| 8 | no `first_contacted_at` or `resolved_at` | every metric needs an event scan | two columns, set under the case lock |

## 3. tenancy

a tenant is one tms credential. the evaluator brings its own sandbox key on each start request, so
tenants appear at runtime. later the console users belong to a tenant too.

rules, each backed by a test:

1. every repo function takes `tenant_id` as its first argument and every statement filters on it. a
   lookup by id alone does not exist.
2. every child table carries `tenant_id` and a composite foreign key to `cases (id, tenant_id)`, so a row
   cannot reference another tenant's case even through a bug.
3. workers take the tenant from the job row, never from a request.
4. the console will take the tenant from the session, never from a query parameter. the evaluator path
   takes it from the key it was given.
5. a matrix test creates two tenants and calls every repo function with tenant B against tenant A's ids;
   each must behave as "not found".

postgres row-level security would be a second layer. i would not add it now: it needs a non-superuser
role and a per-transaction `SET LOCAL`, which costs setup time on the free path and adds failure modes.
the composite keys plus the matrix test give most of the protection. revisit if time is left.

## 4. tenant credentials

problem: the tms key arrives in a request, but a worker may need it hours later (reminder, retry,
reconcile) after a restart. a hash cannot be sent to the tms. options:

| option | verdict |
|---|---|
| do not store it; require it on every call | impossible for background work |
| store it in plain text | a database leak leaks working credentials |
| store it encrypted, key held outside the database | chosen |
| an external secrets manager | right for production, too heavy for this deadline and budget |

design:

- `tenants.key_hash`: HMAC-SHA256 of the key with a server-side secret (`TENANT_LOOKUP_SECRET`). used only to find the tenant when a key arrives. an HMAC rather than a bare hash so the column is useless without the secret.
- `tenants.credential_ciphertext` (bytea) and `credential_key_id` (text): the key encrypted with AES-256-GCM. a fresh random nonce per value, stored with the ciphertext. the tenant id is bound in as associated data, so a ciphertext copied to another tenant's row fails to decrypt.
- the encryption key comes from an environment variable (`CREDENTIAL_ENCRYPTION_KEYS`, a map of key id to key). it is never in the database or the repo. the key id allows rotation: new writes use the newest key, old rows still decrypt.
- decryption happens in one function, at the moment of the outbound call. the plaintext lives in a `Secret` wrapper whose `repr` and `str` are masked, so it cannot reach a log through formatting. the existing log filter is the second line of defence.
- a database dump alone does not reveal keys. a dump plus the environment secrets does. that is the honest limit.
- retention: these are sandbox keys, but still: clear the ciphertext when a tenant has been idle past a configured period, and after the evaluation window.

## 5. conversations, messages, events

- `conversations`: one per case in the pilot (`channel` = web_chat, eval, later voice). its id is the evaluator's `conversation_id`, so the public id is independent of the case id and of how cases are keyed.
- `messages`: what was actually said, in order. `direction` (in, out), `author` (customer, agent, operator), `text`, detected language, `reply_key` for agent messages (the fixed template used), delivery status, unique `(conversation_id, seq)`. the console's conversation view reads this table.
- `events`: unchanged idea, tighter keys. append-only. `actor` separates the three kinds of fact that the timeline shows as three lanes:
  - said: actor `customer` and `model` (the message, and what the model read from it)
  - decided: actor `policy`, `agent`, `operator` (rule fired, state change, reply chosen, takeover)
  - confirmed: actor `tms` (write sent, response, read-back result)
  a `ref_kind` and `ref_id` pair links an event to a message or an intent, so "why was this rescheduled?" is one join.

raw message text lives in `messages` and in event data. it is personal data, so it needs a retention rule (unresolved, section 10) and restricted access in the console.

## 6. intents, supersession and crash recovery

an intent is one intended tms write. its uuid is created once and sent as the `Idempotency-Key` header on every attempt. random uuids are what stripe recommends for keys ([stripe docs](https://docs.stripe.com/api/idempotent_requests)), and the same page notes the server compares parameters on reuse and rejects a mismatch. that is why the payload is immutable here: a retry must be byte-for-byte the same request.

lifecycle: `pending -> sent -> confirmed | failed | unknown`, `unknown -> sent` (retry, same id) `| confirmed | failed`, `pending -> superseded | cancelled`.

rules:

- at most one open intent per case (partial unique index).
- only a `pending` intent can be superseded. once it has been handed to a worker it is `sent`, and a changed request waits for the outcome.
- "confirmed" comes from a tms read-back, not from a 2xx alone.

crash recovery (replaces the v0 claim):

1. a worker claims an `execute_intent` job, takes a lease, and in a short transaction marks the intent `sent` with the attempt count.
2. it makes the write call outside any database transaction.
3. it records the result in a new transaction.

a crash or a lost response between 2 and 3 leaves the intent `sent` and the lease to expire. the job runs again. the rule is: **an intent already marked sent is never written again before a read-back.** the handler reads the shipment state first. if the change is there, it confirms. if it is not, it retries the write with the same key. this single rule covers both a worker crash and the lost-response scenario the evaluator tests.

this is the transactional outbox idea ([microservices.io](https://microservices.io/patterns/data/transactional-outbox.html)): the job row is written in the same transaction as the intent, so a job exists if and only if the intent committed. the same page lists the drawback that matters here, a relay may deliver twice, so the consumer must be idempotent. ours is, through the idempotency key and the read-before-retry rule.

## 7. scheduled jobs

one table for everything time-driven. **necessary** (reminders are mandatory, and they cannot depend on a live http request).

`scheduled_jobs`: `id`, `tenant_id`, `case_id`, `kind` (send_reminder, escalate_no_reply, execute_intent, reconcile_intent, later poll_feed), `run_at`, `status` (queued, running, done, failed, cancelled), `lease_until`, `attempts`, `max_attempts`, `dedupe_key`, `payload`, `last_error`.

- unique `dedupe_key` while queued or running, so enqueueing the same reminder twice is a no-op.
- claim: due `queued` rows, or `running` rows whose lease has expired, with `FOR UPDATE SKIP LOCKED`. a crashed worker's job returns to the pool when its lease runs out.
- backoff on failure: `run_at` moves forward with jitter, `attempts` counts, `max_attempts` ends in `failed` and an escalation.
- eligibility is checked inside the handler under the case lock, right before acting, so a customer who said stop a second ago is not reminded.
- lock order: case first, then intent. a job row is never held while waiting for a case lock: claiming commits the lease first, and completion updates the job in its own transaction afterwards.
- postgres polling at a few-second interval is enough for 2,000 cases. no broker.

## 8. case identity and shape

identity: `(tenant_id, awb, attempt_no)`. the pilot data has an awb and an attempt number on every event and no repeated awb, so this needs nothing the tms might not give us. a tms ndr id is stored as an optional reference.

the case table adds: `brand`, `cod_amount` (for the cost and value metrics), `language` (preferred or detected), `ndr_detected_at`, `first_contacted_at`, `resolved_at`, `escalation_reason`, `taken_over_by`/`taken_over_at` (human takeover), plus what v0 has.

state machine: unchanged. one open question: should an operator be able to hand an escalated case back to the agent (`escalated -> collecting`)? v0 says no.

## 9. the evaluator boundary

the two routes keep the exact contract. behind them sits a small service layer (`start_conversation(tenant, awb)`, `handle_customer_message(tenant, conversation_id, text)`) that the web-chat channel and the console will call too. the eval router only translates shapes and resolves the tenant from the key. nothing in the contract mentions case ids, states or intents, so the internals can change without touching it.

## 10. metric definitions (so the schema can support them)

proposed, to be confirmed:

- contacted: cases with `first_contacted_at` set.
- resolved: cases in `resolved` or `rto_confirmed`.
- rescued: cases in `resolved` whose confirmed intent kind is reattempt, address update or prepaid. **rto_confirmed is never a rescue.**
- rescued %: rescued / contacted.
- time to resolve: `resolved_at - first_contacted_at`, median and p90.
- false-reschedule rate: rescheduled cases an operator or customer later flagged wrong (needs a flag; optional).

## 11. hosting

the app must be reachable at unknown times by the evaluator until 31 jan, and a sleeping service will fail a timed call. the figures below come from third-party articles dated sept to dec 2026 and must be checked on each provider's pricing page before you pay.

| option | monthly cost | always on | postgres | notes |
|---|---|---|---|---|
| render free web + free postgres | $0 | no: sleeps after 15 min, about 1 min to wake | expires after 30 days | does not meet the requirement ([article](https://actualdatabase.com/render-free-vs-starter-pricing/)) |
| render starter web + paid postgres | $7 + $6 = $13 | yes | managed, 256 MB | least operational work |
| hetzner cloud vm, app and postgres in docker | about €4 | yes | self-run: you handle backups, tls, deploys | cheapest; 2 vcpu, 4 gb ([article](https://bex.co/blog/2026/09/24/no-always-awake-free-paid-floor-vs-hetzner)) |
| fly machines | about $2 for the app, article estimates $8 to 12 with postgres | yes | self-run machine plus volume | card required after the trial |
| railway hobby | $5 minimum, article estimates $10 to 15 with postgres | yes | metered | usage billed per second |
| render starter web + neon free postgres | $7 | yes | free, no expiry, but scales to zero after 5 idle minutes and has a monthly compute cap | a polling worker keeps it awake and can exhaust the cap mid-evaluation ([article](https://dev.to/abhijais1/free-postgres-hosting-in-2026-every-free-tier-and-where-each-one-stops-2490)) |

for roughly 5 to 6 weeks (about 24 dec to 31 jan), render starter plus paid postgres is on the order of
$16 if billing is prorated (to verify), and the hetzner vm about €5. my recommendation: render starter
plus paid postgres if you want the least to babysit, the hetzner vm if cost matters most and you are
comfortable running postgres backups yourself. decide before the first deploy; nothing in the schema
depends on it.

## 12. unresolved assumptions

needs the tms docs or the full brief:

1. does the tms expose current shipment state or an event history we can read back after a write? reconciliation depends on it.
2. how long does the tms remember an idempotency key? (stripe's v1 keeps keys 24 hours; ours is unknown.) we always read before retrying, so this changes the window, not the rule.
3. does the ndr feed give a stable id and a cursor? identity above does not depend on it, polling does.
4. how does the automated test trigger the one reminder? the endpoints are request and response only.
5. the exact name of the env flag that enables the eval endpoints (`ENABLE_EVAL_ENDPOINTS` is my guess).

needs your decision:

6. reminder wait (2h), escalation wait (4h), slot hours, maximum attempts: all assumed or absent.
7. retention for raw message text and encrypted credentials.
8. hand-back from human to agent: allowed or not.
9. hosting choice and budget.
10. how a customer reaches the web chat in the pilot (a signed link per case is the simple answer).

## 13. build order after approval

small increments, each with tests and its own commit. none touches the tms.

1. `0002` tenancy: composite keys, tenant argument on every repo function, cross-tenant matrix test.
2. conversations and messages tables, repo functions, tests.
3. credential encryption module (`Secret`, AES-GCM, key ids), tenant columns, tests including tamper and wrong-tenant failures.
4. scheduled jobs: claim with lease, dedupe, backoff, crash recovery tests; remove `claim_next_intent`.
5. intent payload immutability and the read-before-retry handler, tested against a fake `TmsPort` interface (no real endpoints, no guessed fields).
6. service layer behind the evaluator routes, still with the stub model.
7. ci: tests, migrations on a fresh database, evaluator contract tests, secret scanning.

then, after the tms docs: adapter, model client, the conversation loop. then auth and console per your decisions. auth, ui and infrastructure do not start before the core recovery workflow works.
