# architecture

status (24 dec): everything below describes code that exists and is tested against a fake tms unless it says
otherwise. the real tms adapter, the live model run, deployment and the discovery doc are not done; see the end.

## how decisions are made here

requirements, then evidence, then design, then tests. each piece is tagged:

- mandatory: the brief asks for it.
- necessary: not asked for, but a mandatory feature is unreliable without it.
- optional: adds value or demo strength, done only after the above.

## the shape

a modular monolith: one fastapi process, one postgres database, a worker loop that is just another
entry point into the same code. no redis, no queue service. the numbers do not justify it: 2,000
events, 30 requests a minute per tms key. a postgres queue (`FOR UPDATE SKIP LOCKED`) keeps the
state change and the follow-up job in one transaction, which a separate broker cannot do.

the model reads, code decides:

    customer message -> pii tokeniser -> model (intent, language, address spans)
                     -> policy (rules, fixed replies) -> state machine -> intent row -> tms write -> read-back

the model never computes a date, never writes a reply for a risky case, and never touches the tms.
a wrong outcome can therefore be traced to a rule and a phrase, not to a prompt.

## modules

| file | what it does | tag |
|---|---|---|
| app/dates.py | resolves "kal", "parso", "परसों", "நாளை", weekdays and explicit dates to a day and slot. window today to +3, no sundays, three slots. ambiguous or negated phrases return needs_clarification | mandatory (M3) |
| app/pii.py | tokenises phones, names, the shipment's existing address and every 5 to 7 digit run before text leaves the process. maps model-returned spans back to the original. scrubs logs | mandatory (M6) |
| app/llm_input.py | the only place a prompt is built. a guard raises if known pii is still present | mandatory (M6) |
| app/states.py | the case lifecycle as one transition table. consent is a flag, not a state | mandatory (M4) |
| app/policy.py | decides action, next state and a fixed reply key for each message, with a trace of every check. also the reminder and escalation rules | mandatory (M3, M6) |
| migrations/0001_core.sql, app/repo.py | cases, append-only events, write intents, locking | necessary |
| app/eval_api.py | the two fixed evaluator endpoints (stub) | mandatory |

## data model

- `cases`: one row per shipment per tenant. holds the lifecycle state, the opt-out flag and counters.
- `case_contact`: raw name, phone and address, kept apart from the case so access can be restricted separately.
- `events`: append-only, enforced by a trigger (update, delete and truncate all raise). every row has an actor (customer, model, policy, agent, tms, operator, system). three kinds of fact stay separate on the timeline: what the customer said and the model read, what policy decided, and what the tms confirmed.
- `intents`: one row per intended tms write. its id is created once and is the idempotency key for every retry. a partial unique index allows at most one open intent (pending, sent, unknown) per case.

## decisions and why

| decision | reason | rejected |
|---|---|---|
| intent id as idempotency key, created once | the kickoff call says the tms dedupes only when an `Idempotency-Key` header is sent, and a retried reschedule once put the same shipment on a courier's run twice. a hash of the request body would change when a customer edits a slot back and forth | derive the key from the payload |
| one open intent per case, across kinds | two writes for one awb must never race at the courier. stricter than one per kind on purpose | one open per kind |
| lock the case row first, then the intent | a stop and a confirmation arriving together must see one consistent state. the race tests fail without the lock | optimistic version checks |
| only an unsent intent can be superseded | once a write has left for the tms we cannot recall it, so a changed request waits for the outcome | cancel in flight |
| stop is detected before the model runs | legal is explicit. a model that misreads "STOP" must not decide consent | model-only intent |
| stop during an in-flight write sets the flag and lets the lifecycle finish | the customer already confirmed that write and the courier may already have it. messages stop at once; the write is still verified | cancel the write |
| rto needs an explicit yes, no persuasion | the transcript says mark rto if they insist, don't argue. a confirm turn is cheap and rto is hard to undo | rto on first refusal |
| dates resolved in code | a wrong reschedule can then be traced to a rule | model computes the date |
| a negation word in the same clause blocks a date | "i won't be home tomorrow" names tomorrow and means not tomorrow | ignore negation |
| every 5 to 7 digit run tokenised | hides new pincodes from the model; format and serviceability are checked in our code | let the model validate |
| replies are fixed template keys | "never promise refunds or discounts" becomes checkable: only one key may mention discounts, and it refuses | model writes replies |

## state machine

detected, contacted, reminded, collecting, confirming, write_pending, uncertain, resolved, rto_confirmed, escalated, closed, opted_out. terminal: resolved, rto_confirmed, closed, opted_out. the table is in app/states.py; the tests check every one of the 144 pairs.

two rules worth knowing:

- a write can only start from confirming. a verified outcome (resolved, rto_confirmed) is only reachable after a write or by a human.
- write_pending to confirming is allowed only so a changed request can replace an intent that has not been sent. the database layer refuses it once the intent is sent or unknown.

## concurrency and failure

tests run on a real postgres (row locks do not exist in sqlite). they cover: eight simultaneous confirmations creating one intent; a stop racing a confirmation (forty times, invariant: opted out, and either no intent or one intent in write_pending); a reminder racing a stop (no outbound row after the opt-out row); six workers claiming twenty intents exactly once; five simultaneous settlements with one winner; the lost-response sequence (sent, unknown, retry with the same id, confirmed). each of these fails when the lock it depends on is removed.

## known limitations and assumptions

- the reminder wait (2h) and escalation wait (4h) are assumptions. the brief says "one reminder" without a time. they should become per-brand config.
- the brief gives no slot hours, so "today" is allowed even if the slot has passed. the tms docs or brand config should decide.
- no maximum attempts is enforced unless config sets one; the brief does not give a number.
- a customer who goes silent while we wait for a yes gets no reminder; the brief only defines one for the first message.
- negation is only understood inside one clause. "not tomorrow, day after" works; a long sentence that negates across clauses can slip through, which is why the confirmation turn stays.
- pii: the customer's new address is free text the model must read to find its parts, so it still reaches the provider. we remove the phone, name, pincode and the existing address, and we do not claim zero exposure. raw text also sits in `events.data` for the console and needs a retention rule.
- the eval stub keeps conversations in memory. a restart loses them. the real version uses postgres.
- the name of the flag that enables the eval endpoints is `ENABLE_EVAL_ENDPOINTS` here. confirm it against the full brief.
- sunday behaviour in hidden tests is unknown. if the evaluator says "tomorrow" and tomorrow is a sunday, we ask for another day rather than book one.

## how a turn flows (added after the service layer)

1. `Service.message`: lock the case, store the inbound text. a stop is decided here by rules, before any model.
2. interpret outside any lock (model behind the pii guard, rules as fallback). the pincode is checked with the tms
   outside any lock.
3. lock again, take a fresh snapshot, `policy.decide`, apply the decision, queue a template reply.
4. customer said yes: the intent row is created with the case move and the execute job in one transaction, the
   executor runs inline, the worker finishes it if the tms is slow. the customer is told the outcome once.
5. `outbound.release` is the only way text reaches the customer, and it re-checks consent under the case lock.
the model only labels intent, language, confidence and address spans. it never produces dates, tms fields or reply text.

## blocked and not done

- tms adapter: needs the official spec (address update, return confirmation, pincode check, idempotency semantics,
  read-back and eventual consistency). `tests/test_tms_contract.py` is what it must pass. nothing is guessed.
- docs/discovery.md: to be written from the kickoff transcript and the tms docs together.
- live model run and its cost per verified rescue; an evaluation set written by someone else.
- deployment, ci run on github, evaluator flag name, client business values, native review of hindi and tamil.
