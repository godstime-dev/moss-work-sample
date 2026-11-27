# Moss Inference & Tasks API: Work Sample Evidence

- **Author:** Godstime Nsungwara
- **Dates:** Nov 25-27, 2026
- **Test location:** Nigeria
- **Environment:** Python 3.14, `moss==1.26.0`, `openai`, `httpx`, `python-dotenv`

Evidence for the one-page write-up: scripts, saved results and notes. No credentials are in this repo. Keys are read from `.env`, which is not committed.

## Repository structure

```text
moss-project/
├── README.md
├── requirements.txt
├── .env.example                      # placeholders only
├── portal/
│   └── portal-notes.md               # timings, offline test, headers, storage, dashboard
├── inference-api/
│   ├── quickstart_and_grounding.py   # MossInference and OpenAI SDK grounding checks
│   ├── latency_and_cache_bench.py    # network baseline, uncached/cached TTFT, server-side header timings
│   ├── errors_and_logs_audit.py      # 7 request cases, then a manual Logs & Traces check
│   └── results/                      # saved JSON from these runs, plus Logs & Traces screenshots
└── tasks-api/
    ├── quotes_structured_task.py     # multi-step navigation + output_schema extraction
    ├── lifecycle_and_break_tests.py  # idempotency, 409, cancel, cost cap, loopback, dead domain
    ├── task_evidence/                # saved task JSON (redacted), traces, runner screenshots
    └── results/                      # saved JSON from the break tests
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then add MOSS_PROJECT_ID and MOSS_PROJECT_KEY
```

The Inference scripts expect the `faq` index from the Quickstart (step 5) to exist. Create it first.

Running both Tasks scripts costs roughly $0.15 in total.

## Claims and where the evidence is

| Area | What I found | File |
| :--- | :--- | :--- |
| Portal | Refresh to first result: 46-66 s cold, 41-42 s warm (stopwatch, 5 runs). Search ~1 ms per query offline (the page's own timer). No COOP/COEP headers. | `portal/portal-notes.md` |
| Inference | With `indexes=["faq"]`, `moss/fastlane-1` and `anthropic/claude-haiku-5.5` both returned the stored fact ("5 to 7 business days"); the ungrounded reply was generic. The OpenAI SDK with the `X-Moss-Indexes` header returned 200 and a grounded reply. | `inference-api/results/grounding_results.json` |
| Inference | Grounded time to first token from Nigeria: p50 379 ms, p95 523 ms (n=20), against a network baseline of p50 279 ms (n=10). A repeated request (reply cache) had p50 274 ms. | `inference-api/results/latency_results.json` |
| Inference | Server-side timings from response headers (n=20): `x-envoy-upstream-service-time` p50 109 ms, max 126 ms; `x-moss-retrieve-ms` p50 10.4 ms, max 29.6 ms. | `inference-api/results/latency_results.json` |
| Inference | Moss's logs show first token 54-95 ms on `moss/fastlane-1` and 413 ms on `anthropic/claude-haiku-5.5` for the same question (one call each). Repeated identical requests are logged as "Cache hit" at 0 ms. | Logs & Traces screenshot in `inference-api/results/` |
| Inference | A valid control request appears in Logs & Traces. Five requests sent with a valid key that returned errors (three 400s, two 403s) do not appear, and the error rate stayed 0%. A wrong-key 401 also does not appear, but it cannot be tied to a project. | `inference-api/results/error_audit.json` + screenshots |
| Inference | A mistyped index name and a malformed `X-Moss-Indexes` header both return the same 403 "names an index outside this project". | `inference-api/results/error_audit.json` |
| Tasks | quotes.toscrape.com extraction (click the "inspirational" tag, return both quotes as JSON), two saved runs: 29.5 s / $0.0596 total and 28.1 s / $0.0580 total. Each used 5 model calls and 4 steps. The second run read 44,072 input tokens (27,433 cached) and wrote 516 output tokens. Both returned the same schema-valid output, and `verification` passed. `traffic_usd` was null in both. | `tasks-api/task_evidence/*/run_summary.json` |
| Tasks | Idempotency: the replay returned 202 with the same task id and an `idempotent-replayed: true` header. Reusing the key with a changed body returned 422 `idempotency_key_reused`. | `tasks-api/results/break_tests.json` |
| Tasks | Lifecycle: listing files mid-run returned 409 `task_not_finished`. Cancel moved the task to `cancelled`, but it still billed $0.0063 (3 model calls, 18 browser-seconds) for a task cancelled about 2 s after creation. | `tasks-api/results/break_tests.json` |
| Tasks | The SDK's typed `TaskUsage` (1.26.0) has five fields. Browser seconds and the cost split are only in the raw response and `task.raw`. `client.tasks` also has `retrieve()`, which I did not find in the Tasks guide. | `tasks-api/task_evidence/` |
| Tasks | Cost caps: a `max_cost_usd` of $0.01 ended in `budget_exceeded` at $0.0238 model spend ($0.0241 total). With a $0.05 cap, both quotes runs spent $0.0577 and $0.0593 on model calls (15-19% over) and still ended `completed` with no error. The cap is only checked between model calls. The failed task's error message said "Spent $0.02" without the cap. | `tasks-api/results/break_tests.json`, `task_evidence/*/run_summary.json` |
| Tasks | Start URLs: a loopback URL (`127.0.0.1:8080`) and an unresolvable `.invalid` domain were both accepted at creation. Both finished as `completed` with `error: null`; the failure appears only in the text output (`ERR_CONNECTION_REFUSED`, `ERR_SOCKS_CONNECTION_FAILED`). They were billed for 3 and 6 model calls ($0.0058 and $0.0067). | `tasks-api/results/break_tests.json` |

## Limits of this evidence

- One network (Nigeria), a few hours on one day. The network baseline varied a lot between runs, so latency numbers shift from run to run. The server-side header timings were much steadier than the client-side ones.
- Portal timings are by stopwatch and approximate. The dashboard's first-token figures are Moss's own measurements.
- Tasks: one run per scenario (two for the quotes task), no load testing. `traffic_usd` was null in every task I ran.
- The loopback test was a single saved request, and nothing was listening on that port, so it shows only that the URL is accepted and billed. No other internal addresses were tested. An earlier unsaved run of the same URL ended in `runner_error` instead of `completed`. I could not reproduce that in the saved run, so it is not counted as a finding.
- Model replies vary between runs; the grounded replies shown are from one run each.
- Raw task JSON in `task_evidence/` has `live_url`, token and credential-like fields redacted. Usage token counts are left in.