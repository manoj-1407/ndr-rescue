# evaluation

`python -m app.evalharness <jsonl> <outdir>` replays conversations through the real service (postgres, policy,
executor, release door) against the fake tms and writes `gold_report.json` with every failing case. it resets the
public schema of `DATABASE_URL`, so use a scratch database.

## what is measured
action accuracy (what the agent ended up doing vs the gold action), write correctness (date, slot, address
fields, pincode exactly as gold), confirmation correctness (no write before the customer's final yes),
reply language, duplicate writes, false rescues (a write when gold says none), verified rescues (a confirmed,
read-back-verified, non-RTO write that matches gold), and cost per verified rescue (interpreter calls x price per
call / rescues; zero for the rule interpreter; tms calls and hosting not included).

## results (rule interpreter)

development sets: the rules were changed after reading their failures, so these numbers show the pipeline works
and say little about how well language is understood.

| set | n | action accuracy | wrong writes | duplicate writes | false rescues | writes before confirmation |
|---|---|---|---|---|---|---|
| supplied gold (development) | 300 | 100% (first run 17.7%) | 0 | 0 | 0 | 0 |
| paraphrases (development, eval/paraphrases.jsonl) | 53 | 90.6% (first run 77.4%) | 0 | 0 | 0 | 0 |

frozen set: `eval/frozen_2026-12-24.jsonl`, 54 conversations written once and run once on 24 dec. the rules were
not changed afterwards; the result file is `eval/frozen_2026-12-24.result.json`.

| set | n | action accuracy | wrong writes | duplicate writes | false rescues | writes before confirmation |
|---|---|---|---|---|---|---|
| frozen | 54 | 83.3% | 3 | 0 | 0 | 0 |

by gold action on the frozen set: address_update 100, no_reply 100, opt_out 100, prepaid 100, rto 100, reattempt 80,
no_promise 75, close_politely 50, redirect 25. the 3 wrong writes are address updates whose street line was
captured with extra words before it; the customer sees the captured address in the confirmation and has to say yes,
so none reached the tms unconfirmed. reply language matched 88.6%.

## read this before quoting those numbers
- "frozen" means unseen by the rules, not independent: the same assistant that wrote the rules wrote the set. it is
  a better estimate than the development sets, not an independent one. a set written by someone else is still needed.
- the 83.3% is the rule interpreter only. the model interpreter has not been run on any of these files: no api key
  has been provided. it must be measured on the frozen file without changing the file.
- cost per verified rescue is not measured. the rule interpreter makes no model calls, so a zero would be
  meaningless; the field is null until a model run supplies calls and a per-call price. tms calls and hosting are
  not in it either.
- the tms is the fake. none of this says anything about the real tms.
