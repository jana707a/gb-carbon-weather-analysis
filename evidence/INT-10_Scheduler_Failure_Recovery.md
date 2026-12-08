# INT-10 Scheduler Failure Recovery

## Source and scope

Original source: team PowerShell transcript `نص ملصق(20261123-214749).txt`, reviewed directly. Line 4 identifies the source as Docker logs for `gb-carbon-day3-qc-test-hourly` in the `desktop-linux` context. The container belongs to the isolated test project `gb-carbon-day3-qc-test`. The excerpt below retains only the relevant output, with source line numbers.

## Procedure approval

The Day 3 integration and QC lead reported that Jana, Reema, and Retal agreed to accept the naturally occurring Weather SSL failure as the procedural substitute for the controlled failure scenario. This is the lead's report of their approval; the original messages were not independently reviewed. The original controlled scenario was not executed for this INT-10 test. Retal's earlier manual failure simulation and recovery remain separate historical evidence.

## Log excerpts

```text
Line 5: 2026-11-23T20:45:52.688684722Z Starting data ingestion...
Line 123 (error token): UNEXPECTED_EOF_WHILE_READING
Line 124: 2026-11-23T20:45:55.536986191Z Ingestion finished with exit code 1
Line 125: 2026-11-23T20:45:55.537024384Z WARNING: Ingestion cycle failed with exit code 1
Line 126: 2026-11-23T20:45:55.537027131Z Waiting 3597 seconds before next run...
Line 127: 2026-11-23T21:45:52.696673809Z Starting data ingestion...
Line 134: 2026-11-23T21:45:54.887598395Z Carbon ingestion run completed: 17
Line 138: 2026-11-23T21:45:55.444443709Z Generation ingestion run completed: 18
Line 145: 2026-11-23T21:45:56.880224645Z Weather ingestion run completed: 19
Line 146: 2026-11-23T21:45:56.949426338Z Ingestion finished with exit code 0
Line 147: 2026-11-23T21:45:56.949467011Z Ingestion cycle completed successfully
Line 148: 2026-11-23T21:45:56.950010641Z Waiting 3596 seconds before next run...
```

## Acceptance review

| DAY3_TEST_PLAN.md criterion | Evidence and result |
|---|---|
| Docker logs provide identifiable evidence of successful scheduler execution. | Lines 134, 138, and 145 record completed Carbon run 17, Generation run 18, and Weather run 19. Lines 146–148 show exit code 0, the success message, and a return to waiting. |
| Docker logs provide identifiable evidence of a failed scheduler cycle. | Line 123 records the Weather SSL error. Lines 124–125 show exit code 1 and the scheduler warning. |
| A failure in one ingestion cycle does not permanently stop subsequent scheduled executions. | After the third cycle failed, line 126 logs a 3597-second wait and line 127 records the fourth start. The third-to-fourth start interval was approximately 3600.008 seconds. |
| The scheduler executes a later cycle without requiring an unplanned manual restart. | Lines 126–127 show the wait and a later start at the expected time in the same named container's log output. This strongly supports automatic continuation without a manual restart. Continuous container/process identity was not independently verified. |

**INT-10: PASS**, under the accepted natural-failure substitute. INT-07 timing remains PARTIAL; this interval does not explain the earlier +462.331-second deviation. Day 3 closure remains pending.
