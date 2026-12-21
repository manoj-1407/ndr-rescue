# ndr-rescue

Dellivery NDR rescue, India AI Open round 2. Work in progress.

## status

| area | state |
|---|---|
| date resolver | in progress |
| pii tokeniser | in progress |
| state machine, policy | in progress |
| postgres schema, intents | in progress |
| eval endpoints | stubs only, no agent behind them yet |
| tms adapter | blocked, needs the tms docs, nothing guessed |
| discovery doc | blocked, written from the transcript after the tms docs |
| ops console, auth | not started |

## run the tests

needs a local postgres (the concurrency tests use real row locks).

    createdb ndr_test
    DATABASE_URL=postgresql://ndr:ndr@localhost:5432/ndr_test pytest

## ai usage log

claude (anthropic) wrote the first versions of the modules listed in the commit history, from a design
that the repo owner reviewed and approved in conversation. each entry below says what claude produced and
what the owner decided. the owner must read and be able to explain every file before submission.

| date | module | claude's part | owner's part |
|---|---|---|---|
