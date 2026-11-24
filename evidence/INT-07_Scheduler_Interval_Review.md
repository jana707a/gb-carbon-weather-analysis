# INT-07 Scheduler Interval Review

## Scope and original criteria

Combined test deployment: `gb-carbon-day3-qc-test`. Reviewed artifacts: team PowerShell transcripts `نص ملصق(10).txt` and `نص ملصق(20261123-214749).txt`. The excerpts omit prompts and unrelated output.

The original INT-07 objective is “Verify that the configured scheduler executes ingestion at the expected interval.” The expected result is “Scheduled ingestion executes at the configured interval.” The original steps are to confirm the configured interval, observe execution in Docker logs and available ingestion records, compare execution timestamps, and assess consistency with the configured schedule. See [INT-07](../DAY3_TEST_PLAN.md#int-07--scheduled-ingestion) and [run_hourly.py](../run_hourly.py).

`INTERVAL_SECONDS = 3600`. The scheduler uses `time.monotonic()` to measure elapsed cycle time and waits `max(0, 3600 - elapsed)`, aiming for an hourly start-to-start interval when a cycle finishes within the hour. The printed wait is rounded and is not a measurement of actual elapsed sleep.

## Source excerpts

First log: `نص ملصق(10).txt`. Second log: `نص ملصق(20261123-214749).txt`.

```text
First log line 2797: 2026-11-23T18:38:10.374282580Z Starting data ingestion...
First log line 2818: 2026-11-23T18:38:15.230907985Z Waiting 3595 seconds before next run...
First log line 2819: 2026-11-23T19:45:52.705491035Z Starting data ingestion...
Second log line 5: 2026-11-23T20:45:52.688684722Z Starting data ingestion...
Second log line 127: 2026-11-23T21:45:52.696673809Z Starting data ingestion...
```

## Interval comparison

| Starts compared | Seconds | Difference from 3600 s |
|---|---:|---:|
| First to second | 4062.331208455 | +462.331208455 |
| Second to third | 3599.983193687 | -0.016806313 |
| Third to fourth | 3600.007989087 | +0.007989087 |

The last two intervals are consistent with hourly timing in practice. The first interval was approximately 462.331 seconds late. The cause remains UNVERIFIED. The evidence does not establish that the delay has been resolved.

## Disposition and Day 4 handoff

**INT-07: PARTIAL.** The integration and QC lead reported that the team agreed to close Day 3 work and defer this investigation to Day 4. Original team messages were not independently reviewed. This decision records the deferral and leaves the test criterion and result in place.

**Owner:** Jana for scheduler and Python integration, per the Seven-Day Project Plan, Jana task 17 (hourly automatic operation).

**Action and closure:** Investigate the first deviation and verify that scheduling is stable. Review additional timestamped scheduler evidence and any relevant host or container events against the original requirement to execute at the configured 3600-second interval. Close INT-07 only once sufficient new evidence has been evaluated against that criterion. Previously successful Day 3 tests are outside this follow-up.
