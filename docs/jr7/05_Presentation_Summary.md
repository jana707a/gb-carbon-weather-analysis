# J-R7 presentation summary

Use these statements and figures in the course presentation's storage and verification discussion. The original detailed format is 10 minutes for the talk, 5 minutes for live demonstration, then Q&A.

## Real collection and database growth

- One bounded live cycle on 30 November 2026 recorded five first-attempt HTTP 200 responses totaling **20,213 B of decoded bodies**. Its whole-database size increased **622,592 B (608 KiB)**. The four observed fact/snapshot relations including indexes accounted for **155,648 B (152 KiB)** of that change.
- State the residual explicitly. **466,944 B (456 KiB)** falls outside the four measured relation totals. Individual response durations describe HTTP responses. The cycle had history disabled and the persisted counts are scoped readbacks.
- Use [live response sizes](figures/01_live_response_sizes.png) for the volume story and the upper panel of [storage growth](figures/02_storage_growth.png) for allocation.

## One synthetic insert pilot

- **30.150592 ms, n = 1, zero warm-ups** for transaction context entry through successful COMMIT acknowledgement. The timed path includes the protected writes and lineage. The storage snapshots bracket a wider interval.
- The 5,722 B fixture produced **48 fact inserts, 48 snapshot inserts and 144 field origins**, with zero updates/no-ops and expected PARTIAL coverage **48/96**. B01 database growth was **303,104 B (296 KiB)**. Tables including TOAST accounted for **136 KiB**, indexes for **152 KiB**, and **8 KiB** remained unattributed. Use the lower panel of the storage figure.

## Synthetic A14 SELECT

- One sequential read-only session, **3 recorded warm-up durations excluded**, **20 measured attempts**. All 23 returned four rows and matched the Oracle. Client execute-through-fetch had a **3.320152 ms median**, **4.100720 ms nearest-rank P95** and **1.964201–8.659225 ms** range. Measured attempt **19** remains included.
- Use [the latency sequence](figures/03_select_latency.png). The separate **0.981 ms planning / 0.354 ms execution** EXPLAIN diagnostic describes a separate instrumented run.
- For fixture correctness, **2/4 (50%)** overall and **2/3 (66.67%)** selected-snapshot cohort coverage. Forecast and fixture baseline MAE were both **10.00 gCO₂/kWh** over the two eligible synthetic pairs.

## Defending the interpretation

The three observations answer volume and storage, committed writer timing, and client SELECT latency questions. Availability of a matched comparative reference remains open for academic determination. Joori deferred additional measurements within current scope. Discuss correct outputs, provenance, measurement boundaries and storage trade-offs. The supplied evidence supports neither a real forecast accuracy estimate nor long-run database performance or superiority.
