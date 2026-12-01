# S4 Fetch retries and execution policy

S4 keeps the S3 synchronous path. Carbon precedes Generation, and Generation precedes Weather. These are execution dependencies. Failure of a task causes the downstream tasks to be recorded as skipped in the same cycle. Generation NOT_DUE is recorded separately and permits Weather. A valid partial Generation response has outcome partial, preserves valid slots and can advance successful observation freshness. Failed, skipped and NOT_DUE outcomes never advance it.

## Retry and request budget

The shared fetch policy permits one additional GET for a timeout, a transient connection failure or interrupted body, or HTTP 408, 429, 500, 502, 503 or 504. TLS and proxy errors, redirects and other permanent HTTP outcomes are terminal. Redirect following is disabled. JSON and Pandera validation, quarantine and fact writes are outside the retry loop. Database writes are never replayed by this policy.

All fetch operations in a task share a 75-second monotonic budget. Each dispatch has a deadline-derived urllib3 timeout, at most 20 seconds total configured and 5 seconds for connection. A valid Retry-After delay or HTTP date takes precedence, with a one-second fallback for missing or invalid headers. A delay that cannot fit is recorded as deferred, with no wait or further request. The ledger records requested wait for a deferral and planned wait for a retry. A response returned after the budget is refused. Requests socket timeouts do not guarantee a hard wall-clock bound on operating-system DNS or every slow transfer. The Docker scheduler bounds the entire child cycle with a separate 300-second subprocess watchdog.

| Scope per eligible 24 hourly cycles, one instance | Normal | Maximum with one extra attempt |
|---|---:|---:|
| NESO Carbon | 24 | 48 |
| NESO Generation | up to 24 | up to 48 |
| NESO combined | up to 48 | up to 96 |
| Open-Meteo (three sites) | up to 72 | up to 144 |
| Combined | up to 120 | up to 240 |

These are theoretical application dispatch budgets. A shared task deadline, deferral, NOT_DUE and dependency skips can reduce dispatches. HTTP redirects are rejected rather than generating an uncounted follow-up. Manual runs, restarts or multiple deployments add traffic outside this single-instance budget. Shared-IP attribution and provider billing units require separate assessment. No numeric NESO quota is assumed.

## Ledger and migration

Migration 003 applies after the S3 schema and grants. New Compose volumes mount the same script after versions 001 and 002. Existing databases require separate verified identity, backup, restore and migration authorization. No historical attempt or outcome is invented. The synthetic migration compares a representative pre-S4 dataset and S3 lineage with their post-migration records, and checks fresh/migrated catalogs and grants.

The collector inserts a fetch-attempt row before dispatch and records its terminal outcome, HTTP status or safe error category, and retry wait where applicable. It links by run ID to task/cycle/dataset and records the provider separately. The initial row is a dispatch intent: a crash or pre-dispatch budget expiry does not prove a network request happened. Neither headers nor URLs are added to the attempt ledger. Task success or partial completion is recorded in the fact transaction. Failure is recorded independently after rollback. Skipped and NOT_DUE outcomes link to the cycle without a fabricated ingestion run. A forced process death, loss of database availability or watchdog termination can leave a running row or an unfinished attempt; no later inference converts such records into success.

## Hourly and operational policy

A single scheduler invocation starts one synchronous child and waits for it to finish or be killed and reaped on timeout. The next wait is max(0, 3600 seconds minus elapsed monotonic time). An overrun therefore starts the next cycle only after the old child is reaped, without a fan-out of missed intervals. An exit failure, startup error or timeout is logged and the next start retains that same wait policy. Host suspension and multiple separately started schedulers are outside the timing guarantee. Use one authorized collector instance and avoid parallel manual runs. This does not implement cross-process or cross-host exclusion.

INT-07 remains PARTIAL and strict J2 remains BLOCKED as historical outcomes. S4 verification uses simulated clocks, provider mocks and newly created internal synthetic PostgreSQL targets. It does not establish live provider usage, sustained scheduling, historical database safety, or academic assessment completion.

Evidence contributes to M17–M19 and M20–M24, R1/R2/R4 and P2 within the S4 scope. No S5, S6 or serving work is included.
