# schema and design review (v2 proposal)

status: revised proposal, nothing built from it. the code is still the first slice (7 commits, 331
tests). tms-specific fields stay absent until the tms docs exist. v1 of this document is in git
history (commit 0332f44); this version answers the review of v1 point by point.

tags: **mandatory** (the brief asks), **necessary** (needed to make a mandatory feature reliable),
**optional** (only after the rest).

## 0. what changed from v1

| review point | resolution | where |
|---|---|---|
| A. immutable events vs personal data | events hold references and enumerations only; raw text lives in purgeable tables | 5 |
| B. inconclusive read-back | three read-back outcomes and a `needs_review` path; retry only inside a known idempotency window | 6 |
| C. stop vs outbound dispatch | outbound messages become durable intents with a dispatch protocol; the guarantee is stated precisely | 7 |
| D. customer statement vs model inference | the three lanes are now customer, us, tms; inference is no longer in the customer lane | 5 |
| E. evaluator awb to attempt | deterministic rule, recorded in an event, ambiguity returns an error | 8 |
| F. metric semantics | attempted, accepted, delivered, reached, verified recovery are separate | 10 |
| G. guessed business rules | no defaults in code; each is explicit config, unset means off and is reported | 9 |
| credential tests | rotation, recovery and retention tests added | 4, 12 |

where i partly differ from the review, and why:

- on C the guarantee can be absolute for our own web chat channel and for the evaluator replies,
  because sending there is a database insert under the case lock. the unavoidable window exists only
  for an external channel (voice, or a third-party messaging api), so the doc states both.
- on A a hash of the message text adds little: short messages ("yes", "stop") are guessable and
  addresses are not worth hashing. a message id reference is enough and stays meaningful after the text
  is purged.
- on B the evaluator's lost-response test is the "present" case (the write succeeded, the response was
  lost), so being conservative on "absent" does not cost points there.

## 1. what is locked now and what waits

locked here (expensive to change later): tenancy; case identity; conversations, messages and the
event log; outbound message intents; write intents and crash recovery; scheduled jobs; credential
storage; configuration of unresolved business rules; the evaluator boundary.

deferred, each additive later: users and sessions, brand configuration, llm usage ledger, metric
roll-ups, anything shaped by the tms docs.

## 2. review of the first slice

stays: `dates.py`, `pii.py`, `llm_input.py`, `states.py`, `policy.py` (except constants, below), the
row-lock approach, the append-only trigger, intent id as idempotency key. history is preserved; changes
arrive as `0002_*.sql` and new commits. `0001` is not edited.

corrections to my own v0:

| # | problem | fix |
|---|---|---|
| 1 | repo functions take a case id and nothing else | tenant first argument, every statement filtered (section 3) |
| 2 | child rows reference a case by id only | composite keys `(case_id, tenant_id)` |
| 3 | tenant row keeps only a hash of the tms key | encrypted credential column (section 4) |
| 4 | `claim_next_intent` marks `sent` and commits before the call; a crash leaves it stuck | jobs with leases and read-before-retry (section 6) |
| 5 | an intent payload can be updated | immutable by trigger, with one narrow redaction exception (section 5) |
| 6 | no conversations or messages | added (section 5) |
| 7 | case unique on `(tenant, awb)` | unique on `(tenant, awb, attempt_no)` plus one open case per awb (section 8) |
| 8 | no timestamps for metrics | contacted, reached, resolved timestamps on the case (section 10) |
| 9 | `policy.py` hard-codes a 2h reminder and 4h escalation | configuration object, no defaults (section 9) |
| 10 | `record_outbound` records a send but nothing models dispatch | outbound message intents (section 7) |

## 3. tenancy

a tenant is one tms credential. the evaluator brings its own sandbox key on each start request; later
console users belong to a tenant.

1. every repo function takes `tenant_id` first and every statement filters on it. no lookup by id alone.
2. every child table carries `tenant_id` with a composite foreign key to `cases (id, tenant_id)`.
3. workers take the tenant from the job row, never from a request.
4. the console takes the tenant from the session; the evaluator path from the key it was given.
5. a matrix test runs every repo function with tenant B against tenant A's ids; each must behave as not found.

row-level security would be a second layer. not now: it needs a non-superuser role and a per-transaction
setting, which costs setup time. revisit if time is left.

## 4. tenant credentials

a hash cannot authenticate a later call, and a worker may need the key hours after the request that
supplied it. design:

- `tenants.key_hash`: HMAC-SHA256 of the key with a server secret (`TENANT_LOOKUP_SECRET`). lookup only.
- `tenants.credential_ciphertext` and `credential_key_id`: the key encrypted with AES-256-GCM, a fresh random nonce per value, the tenant id bound in as associated data so a ciphertext moved to another row fails to decrypt.
- keys come from the environment (`CREDENTIAL_ENCRYPTION_KEYS`, key id to key), never the database or repo. the newest key encrypts; older ids still decrypt, which allows rotation.
- decryption happens in one function at the moment of the outbound call. plaintext lives in a `Secret` wrapper with masked `repr` and `str`. the log filter is the second defence.
- a database dump alone reveals no key; a dump plus the environment secrets does.
- recovery: if an encryption key is lost, stored credentials are unreadable. evaluator tenants re-supply the key on every start request, so they re-encrypt; the demo tenant's key is re-entered by an admin. no escrow.
- retention: ciphertext is cleared after an idle period set in configuration (unset means never, and is reported).

tests: round trip; tamper detection; wrong-tenant ciphertext fails; rotation (old rows decrypt, new writes use the new id); missing key id fails closed; the plaintext never appears in `repr`, logs or exception text; retention clears the column.

## 5. conversations, messages, events and personal data

principle: **the audit log is immutable, so it never holds raw customer text or personal data.**

- `conversations`: one per case in the pilot (`channel`: web_chat, eval, later voice). its id is the evaluator's `conversation_id`, independent of the case id.
- `messages`: what was actually said, in order. `direction`, `author` (customer, agent, operator), `text`, detected language, `reply_key` (agent messages), unique `(conversation_id, seq)`. **the only place raw text lives.** `text` is nullable with `text_purged_at`: purging keeps the row (seq, author, time, reply key) and drops the text, so event references stay valid.
- `events`: append-only, enforced by trigger. payloads come from an allow-list per event kind, validated by a model per kind (unknown keys are rejected). they may hold: ids and references (message id, intent id, job id), enumerations, rule identifiers, confidence, counts, state names, field names that were present (for example `["line1","landmark"]`), tms operation reference, status codes, read-back verdict. they may not hold free text, an address, a phone number or a pincode.
- enforcement is by test as well as by code: end-to-end flows run with a seeded phone, name and address, then every event payload is scanned with the existing `pii.find_leaks` and for digit runs.
- `intents.payload` has to carry the address for an address update, and must stay immutable while the write is live (a retry must be byte-identical). a trigger therefore forbids any update of `payload` except replacing it with a redaction marker, and only once the intent is `confirmed`, `failed`, `superseded` or `cancelled`.
- `cases.proposal` and `case_contact` also hold personal data. they are purgeable.
- `purge_personal_data(tenant, case)`: deletes the contact row, nulls message text, redacts intent payloads, clears the proposal, sets `pii_purged_at`, writes one event saying so. events are untouched because they hold none. a `purge_pii` job runs it after the retention period; unset retention means no automatic purge and is reported.
- tms evidence in events is redacted the same way: idempotency key, request hash, status code, response shape and the verdict, not the body.

the timeline lanes, now three different kinds of fact:

| lane | contents | actors |
|---|---|---|
| customer | the message, by reference | customer |
| us | detected language, intent and confidence (inference), rule that fired and state change (deterministic decision), reply chosen, operator actions | model, policy, agent, operator |
| tms | write sent, response, read-back verdict, confirmed state | tms |

inside the middle lane the actor stays visible, so an operator can tell a model's guess from a rule
from a human action. the customer's words are only ever shown from `messages`.

## 6. write intents, supersession and reconciliation

an intent is one intended tms write. its uuid is created once and sent as the idempotency key on every
attempt. the payload is immutable while open, because the server compares parameters on reuse and rejects
a mismatch ([stripe docs](https://docs.stripe.com/api/idempotent_requests), as an example of the pattern;
the tms contract is not known).

lifecycle: `pending -> sent -> confirmed | failed | unknown`; `unknown -> sent | confirmed | failed | needs_review`; `pending -> superseded | cancelled`. new status `needs_review`: reconciliation could not establish the outcome and a human must.

rules:

- at most one open intent per case (`pending`, `sent`, `unknown`). `needs_review` is not open for the index but moves the case to `escalated`, which blocks further writes.
- only a `pending` intent can be superseded.
- `confirmed` comes from a read-back, never from a 2xx alone.

crash recovery and reconciliation, replacing the v0 claim:

1. a worker takes an `execute_intent` job with a lease and in a short transaction marks the intent `sent` and records `first_sent_at`.
2. it calls the tms outside any transaction.
3. it records the result in a new transaction.

a crash or lost response leaves the intent `sent`; the lease expires and the job runs again. the rule: **an intent already marked sent is never written again before a read-back.** the read-back has three outcomes, not two:

| read-back | meaning | action |
|---|---|---|
| present | the change is visible in the tms | confirm |
| absent | the tms answered and the change is not there | retry with the original key, only if the tms idempotency window is known and `now - first_sent_at` is inside it; otherwise `needs_review` |
| inconclusive | read failed, timed out, or the tms cannot say | keep the intent `unknown`, re-run reconciliation with backoff up to a limit, then `needs_review` and escalate |

"absent" is not proof the write never happened: the tms may be eventually consistent, or the key may have
expired. that is why the retry is conditional on the idempotency window, which comes from the tms docs
(config `tms_idempotency_window`, unset means no automatic retry after "absent"). nothing here is final
until the real contract is read.

the job row is written in the same transaction as the intent, so a job exists if and only if the intent
committed: the transactional outbox idea ([microservices.io](https://microservices.io/patterns/data/transactional-outbox.html)).
that page lists the drawback that a relay can deliver twice, so consumers must be idempotent. ours is, through
the key and the read-before-retry rule.

## 7. outbound messages and stop

two kinds of send:

- **replies** to an inbound message (including every evaluator reply). produced synchronously while handling that message under the case lock: opt-out check, decision and the message insert happen atomically. no gap.
- **initiated sends** (first contact, reminder, operator message). these go through a dispatch protocol.

`outbound_messages`: `id`, `tenant_id`, `case_id`, `conversation_id`, `kind` (first_contact, reminder, reply, operator), `reply_key`, `status`, `queued_at`, `dispatch_started_at`, `accepted_at`, `delivered_at`, `failed_at`, `cancelled_at`, `attempts`, `last_error`. no message text here; rendered text goes to `messages` when the channel accepts it.

status: `queued -> dispatching -> accepted -> delivered | failed`; `queued -> cancelled`.

protocol:

1. creating an outbound message happens under the case lock and refuses if `opted_out`.
2. stop commits under the same lock: sets `opted_out` and `opted_out_at`, and cancels every outbound message still `queued`, in one transaction.
3. a dispatcher claims a message and, under the case lock, re-checks `opted_out` and `status = queued`, marks it `dispatching` with `dispatch_started_at`, and commits. no lock is held across the channel call.
4. the channel call happens. the result is recorded afterwards.

guarantee: **no message begins dispatch after a stop has committed.** for our own web chat, "accepted" is a row insert made inside step 3's transaction, so the guarantee is complete: nothing reaches the customer after stop. for an external channel there is one unavoidable window: a message that entered `dispatching` before stop committed may still be delivered. the stop event lists any such in-flight messages, and `dispatch_started_at` versus `opted_out_at` lets an audit prove which side of the line each send fell on. the system does not claim to recall a message already handed to an external provider.

## 8. case identity and evaluator resolution

identity: `(tenant_id, awb, attempt_no)`. the tms ndr id is stored as an optional reference. a partial unique index allows only one non-terminal case per `(tenant_id, awb)`.

the evaluator start request has an awb and a key, no attempt number. rule:

1. read the shipment's current ndr from the tms (through the adapter, once it exists). the tms is the source of truth for which attempt is current.
2. if a non-terminal case exists for that `(awb, attempt_no)`, return its conversation.
3. if none exists, create the case for that attempt.
4. if the tms reports more than one candidate ndr for the awb at the same attempt, or none, return an error instead of choosing. record an event with the attempt chosen and why.

unresolved: what the evaluator expects when the only matching case is already terminal. needs the tms docs and the full brief.

## 9. configuration for unresolved business rules

no business number is hard-coded. these live in `tenant_settings` (or environment for now), nullable. **unset means the feature is off and the app reports it on startup and on the console**, rather than using a default.

| setting | source of truth | unset behaviour |
|---|---|---|
| reminder wait | dellivery (not in the brief) | no automatic reminder |
| escalation wait after reminder | dellivery | no automatic escalation |
| slot start and end hours | dellivery or tms | today's slot is not checked for having passed |
| maximum attempts | dellivery or tms | not enforced |
| tms idempotency window | tms docs | no automatic retry after an "absent" read-back |
| message retention days | dellivery / legal | no automatic purge |
| credential retention days | us | no automatic purge |
| human to agent hand-back | dellivery | not allowed (no `escalated -> collecting` edge) |

the first four are also **questions for dellivery**, and the discovery document should list them as
open assumptions to confirm with the client, as a deployed engineer would. tests pass explicit values
through fixtures; there are no defaults to rely on. `policy.py` changes from constants to a config argument.

how a customer reaches the web chat (a signed per-case link is the simple answer) is a channel decision and
deferred; it is not part of the schema.

## 10. metric definitions

separate facts, kept apart in storage and in the console:

| term | definition | evidence |
|---|---|---|
| message attempted | outbound intent created | `outbound_messages.queued_at` |
| message accepted | the channel took it | `accepted_at` |
| message delivered | a receipt exists (only where the channel gives one) | `delivered_at` |
| customer reached | at least one inbound customer message | first inbound `messages` row, `cases.reached_at` |
| contacted | first outbound accepted | `cases.contacted_at` |
| resolved | case in `resolved` or `rto_confirmed` | `cases.resolved_at`, plus `resolution_source` |
| rescued | a reattempt, address update or prepaid intent `confirmed` by a tms read-back | intent `confirmed` with read-back evidence |
| resolved by operator | a human closed it, without tms verification | `resolution_source = operator`; never counted as rescued |

- rescue rate = rescued / contacted. response rate = reached / contacted. an rto, even confirmed, is not a rescue.
- time to resolve = `resolved_at - contacted_at`, median and p90.
- cost per rescued shipment needs the llm usage ledger (deferred, optional).

## 11. hosting

the app must be reachable at unknown times until 31 jan; a sleeping service fails a timed call. figures
are from third-party articles (sept to dec 2026) and a reviewer's check of provider pricing; i have not
verified provider pages myself. confirm at checkout.

| option | monthly | always on | postgres | notes |
|---|---|---|---|---|
| render free web and free postgres | $0 | no: sleeps after 15 min, about 1 min to wake | expires after 30 days | fails the requirement ([article](https://actualdatabase.com/render-free-vs-starter-pricing/)) |
| render starter web and paid postgres | about $13 to $14.50 (the reviewer's reading of render's published example, with 5 gb storage, is $14.50) | yes | managed | least to babysit |
| hetzner cloud vm, app and postgres in docker | about €3.79 to €4 | yes | self-run: backups, tls, deploys are yours | cheapest ([article](https://bex.co/blog/2026/09/24/no-always-awake-free-paid-floor-vs-hetzner)) |
| fly machines | about $2 app, $8 to $12 with postgres | yes | self-run machine and volume | card required after trial |
| railway hobby | $5 minimum, about $10 to $15 with postgres | yes | metered | billed per second |
| render starter and neon free | $7 | yes | free, no expiry, scales to zero after 5 idle minutes, monthly compute cap | a polling worker keeps it awake and can exhaust the cap ([article](https://dev.to/abhijais1/free-postgres-hosting-in-2026-every-free-tier-and-where-each-one-stops-2490)) |

for about 5 to 6 weeks, render starter with paid postgres is on the order of $16 to $18, the hetzner vm
about €5. recommendation unchanged: render if you want the least to look after, hetzner if cost matters
most and you will run postgres backups. nothing in the schema depends on it. decide before the first deploy.

## 12. unresolved assumptions

needs the tms docs or the full brief:

1. can we read shipment state or event history after a write, and how soon is it consistent? reconciliation depends on it.
2. how long does the tms remember an idempotency key? (stripe's v1 keeps keys 24 hours; ours is unknown.)
3. does the ndr feed give a stable id and a cursor? identity does not depend on it; polling does.
4. how does the automated test trigger the one reminder? the endpoints are request and response only.
5. the exact name of the env flag enabling the eval endpoints (`ENABLE_EVAL_ENDPOINTS` is my guess).
6. what the evaluator expects when the only matching case is terminal.
7. does the web channel give delivery receipts? (it does not unless we build one.)

needs your decision or dellivery's: every row in section 9, plus hosting and budget.

## 13. build order after approval

small increments, each with tests and its own commit, none touching the tms:

1. `0002` tenancy: composite keys, tenant argument on every repo function, cross-tenant matrix test.
2. configuration object with no defaults; `policy.py` takes it; startup report of unset settings.
3. conversations and messages (purgeable text); event kinds with allow-listed payload models; the personal-data scan test; `purge_personal_data` and its tests.
4. credential encryption module and tenant columns, with the tests in section 4.
5. scheduled jobs: lease, dedupe, backoff, crash recovery; remove `claim_next_intent`.
6. outbound message intents and the dispatch protocol, with the stop races: stop vs queued reminder, stop vs dispatching, and the evidence that no dispatch starts after stop.
7. intent payload immutability with the redaction exception; the read-back handler with the three outcomes, against a fake `TmsPort` (no real endpoints, no guessed fields); `needs_review`.
8. service layer behind the evaluator routes, still with the stub model; awb to attempt resolution against the fake port.
9. ci: tests, migrations on a fresh database, evaluator contract tests, secret scanning.

then, after the tms docs: adapter, model client, conversation loop. auth, ui and infrastructure do not start
before the core recovery workflow works.
