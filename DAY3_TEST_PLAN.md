# Day 3 – Testing and Validation Plan

**Project:** Great Britain Carbon Intensity and Weather Data Analysis

**Day:** 3

**Document Purpose:** Define the tests required to validate the PostgreSQL database, data ingestion pipeline, Docker deployment, scheduled execution, scheduler reliability, and data persistence.

## 1. Testing Objectives

The objectives of Day 3 testing are to:

1. Verify that the PostgreSQL database contains the eight required tables and seven expected foreign key relationships.
2. Validate carbon intensity, generation mix, weather, and forecast snapshot data.
3. Detect duplicate records, invalid values, and missing measurements.
4. Verify ingestion execution logs and completion statuses.
5. Test Docker container startup and database connectivity.
6. Verify data persistence after Docker container recreation.
7. Verify scheduled ingestion execution and confirm that repeated runs do not create duplicate business keys.
8. Verify that only one active `run_hourly.py` scheduler instance runs in the Docker deployment.
9. Verify that Docker logs record scheduler success and failure events.
10. Verify that the scheduler continues executing subsequent cycles after a controlled ingestion failure.

## 2. Testing Environment

- **Database:** PostgreSQL
- **Data Collection:** Python
- **Containerization:** Docker and Docker Compose
- **Data Sources:** Carbon Intensity API and Open-Meteo API
- **SQL Validation File:** `validation_queries.sql`
- **Database Schema File:** `schema.sql`
- **Scheduler:** `run_hourly.py`
- **Project Repository:** `gb-carbon-weather-analysis`

**Execution Status:** Day 3 Closed — INT-07 Follow-up Deferred to Day 4. See §5.1 for results and §5.5 for the closure decision and follow-up.

Tests will be executed after the team's Docker environment and scheduled ingestion pipeline are integrated.

### 2.1 Known Logging Limitation

Carbon Intensity and Generation Mix ingestion use the same `source_name = carbon_intensity` in the `ingestion_runs` table.

This means that `source_name` alone does not distinguish Carbon Intensity ingestion from Generation Mix ingestion.

During testing:

- Review the relevant execution logs and pipeline behavior when identifying which ingestion operation was performed.
- Do not assume that a successful `carbon_intensity` entry independently proves that both Carbon Intensity and Generation Mix ingestion succeeded.
- Verify the corresponding records in the `carbon_intensity` and `generation_mix` tables.
- Document any ambiguity caused by the shared source name.
- Do not modify `schema.sql` or the database structure to address this known limitation.

## 3. SQL Validation Test Cases

The following test cases are defined in `validation_queries.sql`.

All SQL validation queries are read-only and must be executed against the PostgreSQL database after integration.

| Test ID | Test Case | Expected Result | Status |
|---|---|---|---|
| SQL-00 | Verify PostgreSQL connection | Connection succeeds and database name is displayed | PASS |
| SQL-01 | Verify required database tables | All 8 required tables exist | PASS |
| SQL-02 | Validate carbon intensity records | No invalid periods or negative values; nullable fields are reviewed | PASS |
| SQL-03 | Validate generation mix records | No invalid percentages or periods | PASS |
| SQL-04 | Validate hourly weather records | No invalid weather measurements; missing measurements are reviewed | PASS |
| SQL-05 | Review pipeline ingestion runs | Run statuses, counts, and errors can be inspected | PASS |
| SQL-06 | Validate carbon forecast snapshots | No missing or negative required values | PASS |
| SQL-07 | Check duplicate business keys | 4 rows; all `duplicate_groups = 0` | PASS |
| SQL-08 | Verify foreign key relationships | 7 expected relationships return PASS | PASS |
| SQL-09 | Check database persistence | Record counts and selected record identifiers are compared before and after container recreation | PASS |
| SQL-10 | Verify weather coverage | Exactly 3 rows; London, Manchester, and Edinburgh each return PASS | PASS |
| SQL-11 | Validate ingestion run completion | Completed runs have valid finish times; running and failed runs are reviewed | PASS |
| SQL-12 | Check orphan records | All seven orphan-record checks return zero orphan records | PASS |

### 3.1 SQL Test Execution

1. Start the integrated PostgreSQL environment.
2. Connect to the project database.
3. Open `validation_queries.sql`.
4. Execute the SQL validation queries.
5. Compare the actual results with the expected results.
6. Record the results and capture supporting evidence.
7. Mark each test as Pass, Fail, Pending, Blocked, or Review based on the observed results and execution conditions.

**Important Notes:**

- Missing forecast or actual values may be allowed by the database schema and should be reviewed rather than automatically treated as failures.
- Missing weather measurements should be documented and reviewed because the corresponding fields are nullable.
- SQL-05 is an inspection query; successful execution does not mean all ingestion runs succeeded.
- SQL-05 results must be interpreted with the known shared `source_name` limitation.
- SQL-09 includes a record-count query and a separate record-identity query. Selected record identifiers must be captured and compared before and after container recreation.
- The repository SQL-11 checks consistency between run status and the presence of `finished_at`. The team's supplemental PowerShell query also checked whether `finished_at` preceded `started_at`; see §5.1 for the result and evidence source.
- SQL-08 checks the seven expected foreign key relationships. It does not independently establish that no additional relationships exist.
- No SQL test is marked as Pass until its actual result has been verified.
- SQL validation alone does not verify scheduler process uniqueness or Docker log behavior. These are covered by integration tests.

## 4. Docker and Pipeline Integration Test Cases

The following tests will be performed after integrating the team's Python ingestion pipeline and Docker environment.

| Test ID | Test Case | Expected Result | Status |
|---|---|---|---|
| INT-01 | Docker Compose startup | Required services start successfully and remain operational | PASS |
| INT-02 | PostgreSQL initialization | All 8 tables and required reference data are created in a fresh database | PASS |
| INT-03 | Python-to-PostgreSQL connection | The Python ingestion service connects successfully to PostgreSQL | PASS |
| INT-04 | Live API ingestion | Carbon Intensity, Generation Mix, and Weather data are retrieved from the configured APIs and stored successfully | PASS |
| INT-05 | Ingestion logging | Pipeline executions are recorded in `ingestion_runs` with appropriate statuses, timestamps, and counts | PASS |
| INT-06 | Repeated ingestion and UPSERT | Reprocessing the same source records does not create duplicate business keys | PASS |
| INT-07 | Scheduled ingestion | The configured scheduler triggers ingestion at the expected interval | PARTIAL |
| INT-08 | Data persistence | Previously stored records remain available after container recreation without deleting the database volume | PASS |
| INT-09 | Prevent duplicate scheduler instances | Only one active `run_hourly.py` scheduler instance is running in the intended Docker deployment | PASS |
| INT-10 | Scheduler logging and failure recovery | Docker logs show scheduler success and failure events, and a subsequent scheduled cycle executes after a controlled failure or an accepted substitute | PASS |

### 4.1 Integration Test Execution

1. Confirm that the approved `schema.sql` and integrated Python ingestion code are used.
2. Start the Docker environment using the team's Docker Compose configuration.
3. Check the required services and review their container logs.
4. Verify PostgreSQL initialization, including the eight tables and reference data.
5. Confirm that Python connects to PostgreSQL using the configured environment variables.
6. Execute or observe live API ingestion and inspect the resulting database records.
7. Verify Carbon Intensity, Generation Mix, and Weather ingestion separately using their corresponding database records and available logs.
8. Verify ingestion logs and repeat ingestion using the same source records to check UPSERT behavior.
9. Observe scheduled executions and compare their timestamps with the configured interval.
10. Inspect the running Docker services and processes to verify that only one intended `run_hourly.py` scheduler instance is active.
11. Review Docker logs to confirm that successful scheduler cycles are recorded.
12. Coordinate a controlled ingestion failure test with the team without modifying the approved database schema or deleting existing data.
13. Verify that the failure is visible in Docker logs.
14. Verify that the scheduler remains operational and executes a subsequent scheduled cycle after the controlled failure.
15. Record table counts and identifiers of selected existing records before container recreation.
16. Stop and recreate the containers without deleting the PostgreSQL volume.
17. Confirm that the selected records and their identifiers remain available after recreation.
18. Recheck the active scheduler instance count after container recreation.
19. Document the actual results and supporting evidence.

### 4.2 Scheduler-Specific Validation

#### INT-07 – Scheduled Ingestion

**Objective:** Verify that the configured scheduler executes ingestion at the expected interval.

**Test Steps:**

1. Confirm the configured scheduling interval.
2. Observe scheduler execution through Docker logs and available ingestion records.
3. Compare execution timestamps across scheduled cycles.
4. Confirm that the observed execution timing is consistent with the configured schedule.

**Expected Result:** Scheduled ingestion executes at the configured interval.

**Status:** PARTIAL

**Combined result:** Four automatic starts were recorded. The three start-to-start intervals were 4062.331208455, 3599.983193687, and 3600.007989087 seconds. The last two are consistent with hourly timing in practice. The first was late by approximately 462.331 seconds, and its cause remains UNVERIFIED. Timing acceptance remains open for Day 4.

**Evidence:** [Archived combined scheduler timing review](evidence/INT-07_Scheduler_Interval_Review.md). The earlier main-collector result remains in the historical results under §5.1.


#### INT-09 – Prevent Duplicate Scheduler Instances

**Objective:** Verify that the Docker deployment does not run multiple unintended scheduler instances.

**Test Steps:**

1. Inspect the active Docker services and containers.
2. Check the running processes associated with `run_hourly.py`.
3. Confirm that only one intended scheduler instance is active.
4. Recheck the scheduler instance count after container recreation.
5. Record the observed process or container information as evidence.

**Expected Result:** Only one intended `run_hourly.py` scheduler instance is active in the Docker deployment.

**Status:** PASS within the observed deployment

**Combined result:** The team reports that `db-test` was recreated with its existing volume before the current scheduler was started. Subsequent `docker ps` and `docker top` observations in `gb-carbon-day3-qc-test` showed one scheduler container and one `python run_hourly.py` process (PID 31579).

**Evidence:** Team-provided PowerShell output — not yet archived in repository. The [earlier process screenshot](evidence/07_Active_Scheduler_Process.png) records a separate observation.

**Scope:** Step 4 says “after container recreation” without identifying a container or requiring recreation of the entire Compose deployment. The reported observation followed recreation of `db-test` and meets the expected single-instance count at inspection time. Recreation of the scheduler container or the entire deployment is unverified. This point-in-time result leaves concurrency throughout the test, cross-process locking, and other deployments unverified.

**Chronology evidence to retain:** The before/after `db-test` container IDs, retained volume identity, recreation time, scheduler container start time, and `docker ps`/`docker top` timestamps have not been supplied with the current evidence. The team-reported event order and observed PID are recorded above.


**Important:** Finding only one scheduler script in the repository does not prove that only one scheduler process is running.

#### INT-10 – Scheduler Logging and Failure Recovery

**Objective:** Verify that scheduler success and failure events are visible in Docker logs and that scheduling continues after an ingestion failure.

**Test Steps:**

1. Observe a successful scheduled ingestion cycle.
2. Check Docker logs for evidence of the successful execution.
3. Coordinate a safe, controlled failure scenario with the team.
4. Confirm that the failure is visible in Docker logs.
5. Verify that the scheduler process remains operational or recovers as designed.
6. Observe a subsequent scheduled execution after the failed cycle.
7. Confirm that the subsequent execution is recorded in Docker logs.
8. Record the observed behavior and supporting evidence.

**Expected Result:**

- Docker logs provide identifiable evidence of successful scheduler execution.
- Docker logs provide identifiable evidence of a failed scheduler cycle.
- A failure in one ingestion cycle does not permanently stop subsequent scheduled executions.
- The scheduler executes a later cycle without requiring an unplanned manual restart.

**Status:** PASS

**Observed result:** The third scheduled cycle failed on Weather SSL and exited 1. The scheduler recorded the warning and waited 3597 seconds. The fourth cycle started about 3600.008 seconds after the third started, completed Carbon run 17, Generation run 18, and Weather run 19, exited 0, and returned to its waiting phase.

**Procedure and evidence:** The Day 3 integration and QC lead reported that Jana, Reema, and Retal agreed to accept the natural failure as the substitute for the controlled scenario. The reviewers did not inspect their original messages, and the original controlled scenario was not executed for this test. See the [archived scheduler recovery evidence](evidence/INT-10_Scheduler_Failure_Recovery.md) for the criteria, excerpts, and limits on proving process identity. Retal's [earlier failure and manual recovery](evidence/06_Failure_Recovery_Run_History.png) are historical evidence.


**Important Notes:**

- The failure scenario must be coordinated with the team.
- Do not intentionally damage the database, delete records, or remove the PostgreSQL volume.
- Do not assume that the scheduler recovers automatically until the behavior has been observed.
- A failed ingestion attempt may be correctly recorded as failed without indicating a database defect.
- A subsequent scheduled execution must be observed; a configured schedule alone is insufficient evidence of recovery.

### 4.3 Evidence Collection

For each executed test, record:

- Test ID
- Execution date
- Actual result
- Status (Pass, Fail, Pending, Blocked, or Review)
- Evidence reference (screenshot, SQL output, process inspection, or container log)
- Notes about any errors or limitations

**Additional Scheduler Evidence:**

- Active scheduler process count
- Relevant Docker container or service information
- Successful scheduler execution log
- Failed scheduler execution log
- Subsequent scheduler execution log
- Timestamps showing the sequence of scheduled cycles

**Important Notes:**

- Do not delete the PostgreSQL Docker volume during persistence testing.
- Use the approved database schema without making independent schema changes.
- Verify that reference IDs remain compatible with the Python ingestion code.
- A successful container startup does not by itself prove that ingestion or scheduling works.
- Scheduled ingestion must be observed or verified using execution logs; configuration alone is insufficient.
- If an ingestion process runs automatically, coordinate a controlled testing window to avoid misleading before-and-after comparisons.
- Record actual results only after execution.

## 5. Test Results and Acceptance Criteria

### 5.1 Test Execution Results

**Combined test run:** `integration/day3` at `24cf233565daf14825d8fc5221ded462eceead43`, in `gb-carbon-day3-qc-test`. The status column reconciles the combined results with clearly labeled historical evidence where a new run result was not supplied.

**Team evidence source:** Team-provided PowerShell output — not yet archived in repository. Rows marked “Team” use that source. Save the original outputs with the tested commit, project name, execution time, and test ID. The archive requests below identify missing artifacts; they do not imply that those files already exist.

| Test ID | Status | Result | Evidence and remaining detail |
|---|---|---|---|
| SQL-00 | PASS | TCP authentication from Collector to the isolated PostgreSQL database succeeded. | Team; retain database and user returned by the TCP probe. |
| SQL-01 | PASS | Eight required tables listed in the isolated database. | Historical evidence: [table listing](evidence/03_Test_Database_Tables.png). |
| SQL-02 | PASS | `total_records = 105`, `invalid_periods = 0`, `negative_values = 0`, `missing_forecast = 0`, `missing_actual = 99`, `both_values_missing = 0`. Exit code 0. | Team. The schema allows NULL `actual_value`; the 99 missing actuals do not in themselves fail SQL-02. Their temporal distribution is unverified and is not a separate acceptance criterion for this test. |
| SQL-03 | PASS | `total_records = 36`, `invalid_periods = 0`, `missing_percentages = 0`, `invalid_percentages = 0`, `distinct_fuel_types = 9`, `missing_fuel_ids = 0`. Exit code 0. | Team. |
| SQL-04 | PASS | Edinburgh, London, and Manchester each had 51 records. For each city: `invalid_wind_speed = 0`, `invalid_wind_direction = 0`, `invalid_sunshine = 0`, `records_with_missing_values = 0`. Exit code 0. | Team. |
| SQL-05 | PASS | Run statuses, counts, and error details were inspectable. Weather SSL failure was logged as run 6; manual recovery was logged as run 7 with three inserts. | Team; retain the run history including the failed record and recovery. |
| SQL-06 | PASS | Historical check found 194 snapshots, 97 distinct intensity records, two collection timestamps, and zero missing forecasts, negative forecasts, or missing timestamps. | Historical evidence: [snapshot validation](evidence/SQL-06_Snapshot_Validation.png). |
| SQL-07 | PASS | After the second scheduled cycle, all four tables returned zero duplicate business-key groups. | Team; retain all four query rows. |
| SQL-08 | PASS | All seven expected foreign-key relationships were verified. | Historical evidence: [foreign keys](evidence/SQL-08_Foreign_Keys.png); team confirmed the result. |
| SQL-09 | PASS | After PostgreSQL container recreation, the same volume was retained; counts and ordered full-row MD5 fingerprints, including record identifiers, matched for all five tables. Both comparisons exited 0. | [Archived before/after evidence](evidence/SQL-09_Persistence_Before_After.md). Full-row comparison provides equivalent identifier evidence; execution of the original SQL-09-B identifier-array query is unverified. |
| SQL-10 | PASS | Three rows passed: Edinburgh 51, London 51, Manchester 51. Exit code 0. | Team; retain the three query rows and exit code. |
| SQL-11 | PASS | At the time of the team's supplemental PowerShell check, all 13 `validation_result` values were PASS (12 `success`, one `failed`), with exit code 0. No `finished_at` preceded `started_at`. Run 6 remained `failed`. | Team-provided PowerShell output — not yet archived in repository. The repository query checks status and finish-time presence. The supplemental query also flagged `finished_at IS NOT NULL AND finished_at < started_at` as FAIL. Retain that query, the 13 results, and the exit code. PASS applies to the run records at the time of the check. |
| SQL-12 | PASS | Historical orphan-record checks returned zero for all seven relationships. | Historical evidence: [orphan records](evidence/SQL-12_Orphan_Records.png). |
| INT-01 | PASS | The combined Collector, Docker, and PostgreSQL operated in the isolated test environment. | Team; retain service status. Historical comparison: [main containers](evidence/01_Main_Docker_Containers.png). |
| INT-02 | PASS | Fresh isolated initialization produced eight tables and reference data: two sources, nine fuels, and three locations. | Historical evidence: [tables](evidence/03_Test_Database_Tables.png) and [reference data](evidence/04_Reference_Data.png). |
| INT-03 | PASS | The Collector authenticated to the test database over TCP. | Team; retain the connection probe result without credentials. |
| INT-04 | PASS | Carbon, Generation, and Weather ingested successfully. The second automatic cycle recorded successful runs 11–13. | Team; retain collector output and the corresponding run IDs. |
| INT-05 | PASS | Success and failure records were inspectable. SQL-11 validated all 13 run records. | Team; retain the run history and SQL-11 output. |
| INT-06 | PASS | Python UPSERT Update passed for Carbon, Generation, and Weather using temporary tables and rollback. SQL-07 found zero duplicates after the second automatic cycle. | Team; retain all three UPSERT outputs and the four SQL-07 rows. |
| INT-07 | PARTIAL | Four automatic starts produced intervals of 4062.331208455, 3599.983193687, and 3600.007989087 seconds. The first deviation was +462.331 seconds; its cause is UNVERIFIED. | [Archived timing evidence](evidence/INT-07_Scheduler_Interval_Review.md). Follow-up deferred to Day 4 as reported by the integration and QC lead. |
| INT-08 | PASS | Data persisted through PostgreSQL container recreation; counts and fingerprints matched for all five compared tables. | [Archived before/after evidence](evidence/SQL-09_Persistence_Before_After.md) records the container recreation, retained volume, comparison queries, and results. |
| INT-09 | PASS | The team reports that `db-test` was recreated with the same volume before the scheduler started. Subsequent inspection found one scheduler container and one `python run_hourly.py` process, PID 31579. | Team; retain the container and volume identifiers, event times, and `docker ps`/`docker top` outputs. PASS is limited to the observed deployment and time; see §4.2 for the recreation scope and evidence gaps. |
| INT-10 | PASS | Third scheduled cycle: Weather SSL failure, exit 1, and a 3597-second wait. Fourth cycle: automatic start about 3600.008 seconds after the third began, successful runs 17–19, exit 0, and return to waiting. | [Archived scheduler recovery evidence](evidence/INT-10_Scheduler_Failure_Recovery.md). The team approved the natural-failure substitute as reported by the integration and QC lead; original approval messages were not reviewed. |

**Quality evidence scope:** SQL-02, SQL-03, and SQL-04 use team-provided PowerShell output from `gb-carbon-day3-qc-test` for tested code commit `24cf233565daf14825d8fc5221ded462eceead43`. The later baseline documentation commit `c25908c665ca43c90d06b630e1d698a925d4988f` records earlier results. Row counts reflect the time of each check; exact query execution timestamps were not supplied. The historical quality evidence recorded zero negative Carbon values and zero invalid Generation percentages, and reported zero missing, negative, or direction violations in the Weather checks performed.

**Third scheduled cycle (Team):** It started automatically at `2026-11-23T20:45:52.688684722Z`, about 3599.983 seconds after the second start. Carbon (run 14) and Generation (run 15) succeeded. Weather (run 16) was recorded as `failed` with a finish time and an SSL error. The process exited with code 1; the scheduler logged `WARNING: Ingestion cycle failed with exit code 1` and `Waiting 3597 seconds before next run...`. Whether London changes persisted or rolled back is unverified. The scheduler log records the fourth cycle starting automatically at `2026-11-23T21:45:52.696673809Z`, then succeeding and returning to waiting. See the [INT-10 evidence](evidence/INT-10_Scheduler_Failure_Recovery.md). The earlier +462.331-second deviation remains unexplained. Passing the quality checks does not establish successful Weather collection in this cycle.

#### Historical results retained

- Retal's earlier isolated run in `gb-carbon-weather-test` documented DB initialization, baseline ingestion, the controlled Carbon failure (run 4), and manual recovery (runs 5–7). [Historical report](Day3_Docker_Pipeline_Test_Report_with_Evidence.pdf) and [screenshots](evidence/).
- Jana's earlier main-collector logs showed two starts on 2026-11-22 at 22:23:40 UTC and 23:23:40 UTC, with exit code 0 for the second cycle. These are separate from the 4062.331-second interval in the combined test run. [Jana's integration screenshot](evidence/Day3_Jana_Docker_Integration_Evidence.png).
- Run IDs refer to their own database and session. The combined test run's Weather SSL failure (run 6), manual recovery (run 7), and successful second scheduled cycle (runs 11–13) belong to the combined test evidence.


### 5.2 Acceptance Criteria

A test is considered successful only when its observed result satisfies the corresponding expected result.

The acceptance criteria are:

1. PostgreSQL connection succeeds, and the connected database name is displayed.
2. All eight required PostgreSQL tables exist.
3. All seven expected foreign key relationships are present.
4. Data validation identifies no values that violate the defined database constraints.
5. No duplicate business keys or orphan records are detected.
6. London, Manchester, and Edinburgh each have weather records.
7. The ingestion pipeline successfully retrieves and stores data from the configured APIs.
8. Ingestion runs are logged with appropriate statuses, timestamps, and record counts.
9. Repeated ingestion does not create duplicate business keys.
10. Docker services start successfully and the Python application connects to PostgreSQL.
11. Scheduled ingestion runs at the configured interval.
12. Previously stored database records remain available after container recreation without deleting the persistent volume.
13. Actual results and supporting evidence are documented for every executed test.
14. Only one intended `run_hourly.py` scheduler instance is active in the Docker deployment.
15. Docker logs provide evidence of successful and failed scheduler executions.
16. The scheduler executes a subsequent cycle after a controlled ingestion failure.
17. The shared `source_name = carbon_intensity` limitation is documented and considered when interpreting Carbon Intensity and Generation Mix ingestion logs.

Nullable values and failed ingestion attempts must be reviewed in context rather than automatically classified as database validation failures.

### 5.3 Test Status Definitions

- **PASS:** The reported result meets the expected result. Evidence provenance states whether the output is archived or still team-provided.
- **PARTIAL:** A test has some supporting evidence, with a remaining criterion not met or not yet established.
- **FAIL:** The observed result fails the test criterion being assessed.
- **NOT TESTED:** The test has not been executed. If a prerequisite blocks execution, record BLOCKED as the reason and count that test once under NOT TESTED.


### 5.4 Defect Reporting

If a test fails, record:

- Test ID
- Description of the issue
- Expected result
- Actual result
- Relevant error message or evidence
- Responsible team member or component
- Resolution and retest status

Failed tests must be reviewed and repeated after the relevant issue is resolved.

### 5.5 Final Testing Summary

**Total Planned Tests:** 23 (13 SQL and 10 integration)

- PASS: 22
- PARTIAL: 1
- FAIL: 0
- NOT TESTED: 0

**Overall Status:** Day 3 Closed — INT-07 Follow-up Deferred to Day 4

The integration and QC lead reported that the team agreed to close Day 3 work with the INT-07 timing investigation deferred to Day 4. This records the lead's report; original team messages were not independently reviewed. INT-07 remains PARTIAL.

| Day 4 follow-up | Owner | Open criterion and action |
|---|---|---|
| INT-07 — first start-to-start interval was +462.331 seconds late | Jana, for scheduler and Python integration, as assigned in the Seven-Day Project Plan (Jana task 17). | Criterion: scheduled ingestion runs at the configured 3600-second interval. Investigate the initial delay and verify cadence stability. Close INT-07 only after sufficient new evidence is evaluated against the original criterion. [Timing evidence](evidence/INT-07_Scheduler_Interval_Review.md). |

**Known Limitation:** Carbon Intensity and Generation Mix share `source_name = carbon_intensity` in `ingestion_runs`. Use supporting logs and data tables to distinguish the operations.


## 6. Review and Coordination Notes

- The approved `schema.sql` remains unchanged.
- The original Day 3 SQL and integration tests are retained.
- INT-09 and INT-10 are added based on team review feedback.
- Scheduler testing must be coordinated with the team members responsible for Python integration and Docker configuration.
- Existing Day 2 tests do not need to be repeated solely because these Day 3 documentation updates were made.
- `validation_queries.sql` must be shared separately for review against the approved schema.
- SQL query compatibility and integration test outcomes must be verified during execution.
