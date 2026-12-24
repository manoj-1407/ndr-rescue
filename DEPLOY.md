# deploying

one image, two processes: web (`uvicorn app.main:app`) and worker (`python -m app.runner`), both against the same
postgres 16. migrations run on web start. the console is built into the image and served at `/console/`.

1. create a postgres 16 database and set `DATABASE_URL`.
2. generate the secrets in `.env.example` (encryption key, lookup secret). keep them in the host's secret store.
   losing the encryption key makes stored tms credentials unreadable; they are re-supplied on the next
   evaluator call, so nothing else is lost.
3. set only the client business values the client has actually given (see README, "config the client owns").
4. run web and worker from the image. `GET /healthz` lists any unset client values under `config_incomplete`.
5. create the first operator: `python -m app.make_operator TENANT_ID EMAIL` (tenant ids appear after the
   first evaluator call; the password is typed at a prompt).
6. the evaluator routes are `/api/eval/...` and exist only while `ENABLE_EVAL_ENDPOINTS=1`. that flag name is
   my own, not a confirmed evaluator setting.
7. until the real tms adapter exists the evaluator start route answers 503.

not done: no hosting provider has been chosen, so there is no provider-specific config here, and nothing has been
deployed or health-checked on a public host.
