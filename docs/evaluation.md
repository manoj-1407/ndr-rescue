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

## results (rule interpreter, 23 dec)
| set | n | action accuracy | wrong writes | duplicate writes | false rescues | writes before confirmation |
|---|---|---|---|---|---|---|
| supplied gold | 300 | 100% (first run 17.7%) | 0 | 0 | 0 | 0 |
| held-out paraphrases (eval/paraphrases.jsonl) | 53 | 90.6% (first run 77.4%) | 0 | 0 | 0 | 0 |

## read this before quoting those numbers
- the gold set is templated: 156 distinct customer turns across 300 conversations. the 100% is the rule
  interpreter after it was fixed against the first-run failure list, so it measures that the pipeline works,
  not that the language understanding generalises.
- the paraphrases were written by the assistant after reading the gold set, in four languages. the 77.4% was
  the blind first run; the 90.6% is after generic fixes made from that run, so it is no longer held out.
  the remaining misses are phrasings the rules do not cover (refusal and off-topic worded differently).
- no real model has been run through this harness yet: no api key has been provided. the model interpreter
  must be measured on these same two files before anyone claims it is better.
- the tms is the fake. results say nothing about the real tms.
