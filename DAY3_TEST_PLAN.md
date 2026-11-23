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

**Execution Status:** Partial execution completed; remaining items marked REVIEW/PENDING in §5.1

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
| SQL-02 | Validate carbon intensity records | No invalid periods or negative values; nullable fields are reviewed | REVIEW |
| SQL-03 | Validate generation mix records | No invalid percentages or periods | REVIEW |
| SQL-04 | Validate hourly weather records | No invalid weather measurements; missing measurements are reviewed | REVIEW |
| SQL-05 | Review pipeline ingestion runs | Run statuses, counts, and errors can be inspected | PASS |
| SQL-06 | Validate carbon forecast snapshots | No missing or negative required values | PASS |
| SQL-07 | Check duplicate business keys | 4 rows; all `duplicate_groups = 0` | REVIEW |
| SQL-08 | Verify foreign key relationships | 7 expected relationships return PASS | PASS |
| SQL-09 | Check database persistence | Record counts and selected record identifiers are compared before and after container recreation | REVIEW |
| SQL-10 | Verify weather coverage | Exactly 3 rows; London, Manchester, and Edinburgh each return PASS | REVIEW |
| SQL-11 | Validate ingestion run completion | Completed runs have valid finish times; running and failed runs are reviewed | PENDING |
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
- SQL-11 checks consistency between run status and timestamps. A correctly logged failed run does not indicate successful ingestion.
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
| INT-06 | Repeated ingestion and UPSERT | Reprocessing the same source records does not create duplicate business keys | REVIEW |
| INT-07 | Scheduled ingestion | The configured scheduler triggers ingestion at the expected interval | PASS |
| INT-08 | Data persistence | Previously stored records remain available after container recreation without deleting the database volume | REVIEW |
| INT-09 | Prevent duplicate scheduler instances | Only one active `run_hourly.py` scheduler instance is running in the intended Docker deployment | REVIEW |
| INT-10 | Scheduler logging and failure recovery | Docker logs show scheduler success and failure events, and a subsequent scheduled cycle executes after a controlled failure | REVIEW |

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

**Status:** PASS
**Actual Result:** Docker logs recorded two main-scheduler executions at 2026-11-22 22:23:40 UTC and 2026-11-22 23:23:40 UTC. The second execution exited with code 0, confirming the configured 60-minute interval.

**Evidence:** PDF §8 and supplied main collector Docker logs.

**Limitation:** This test confirms scheduled execution timing only. It does not demonstrate automatic scheduler recovery after a failed scheduled cycle.

#### INT-09 – Prevent Duplicate Scheduler Instances

**Objective:** Verify that the Docker deployment does not run multiple unintended scheduler instances.

**Test Steps:**

1. Inspect the active Docker services and containers.
2. Check the running processes associated with `run_hourly.py`.
3. Confirm that only one intended scheduler instance is active.
4. Recheck the scheduler instance count after container recreation.
5. Record the observed process or container information as evidence.

**Expected Result:** Only one intended `run_hourly.py` scheduler instance is active in the Docker deployment.

**Status:** REVIEW

**Actual Result:** One active `run_hourly.py` scheduler process was observed during inspection.

**Evidence:** [07_Active_Scheduler_Process.png](evidence/07_Active_Scheduler_Process.png)

**Limitation:** This observation does not verify a locking mechanism or prevent concurrent scheduler instances. Duplicate-instance prevention remains unverified.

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

**Status:** REVIEW

**Actual Result:** Run 4 recorded a failed Carbon API ingestion with the error `SIMULATED_API_FAILURE_TEST`. Runs 5–7 completed successfully after manual execution, confirming that ingestion could recover through manual reruns.

**Evidence:** [06_Failure_Recovery_Run_History.png](evidence/06_Failure_Recovery_Run_History.png); supporting Docker logs and ingestion run records.

**Limitation:** Automatic scheduler recovery after a failed scheduled cycle has not been verified and remains PENDING.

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

Execution window: **2026-11-22 to 2026-11-23** (local test session; dates in Docker logs use UTC).
Statuses distinguish completed evidence from partial checks. A REVIEW is not a PASS.

| Test ID | Execution Date | Actual Result | Status | Evidence | Notes |
|---|---|---|---|---|---|
| SQL-00 | 2026-11-22/23 | Connection to gb_energy_test and gb_energy_project shown in logs | **PASS** | PDF §§3–4; terminal logs | Observed evidence; review cited reference |
| SQL-01 | 2026-11-22/23 | Eight required tables listed in isolated test DB | **PASS** | evidence/03_Test_Database_Tables.png | Observed evidence; review cited reference |
| SQL-02 | 2026-11-22/23 | Negative-value check reported zero; complete period/nullable checks not evidenced | **REVIEW** | Prior terminal outputs; verify full query | Needs remaining checks |
| SQL-03 | 2026-11-22/23 | Invalid percentage check reported zero; invalid periods not evidenced | **REVIEW** | Prior terminal outputs | Needs remaining checks |
| SQL-04 | 2026-11-22/23 | Missing/negative/direction checks reported zero; full query alignment needs review | **REVIEW** | Prior terminal outputs | Needs remaining checks |
| SQL-05 | 2026-11-22/23 | Runs 1–7 inspected; run 4 intentional failure, 5–7 successes | **PASS** | evidence/06_Failure_Recovery_Run_History.png | Observed evidence; review cited reference |
| SQL-06 | 2026-11-23 | 194 snapshots; 97 distinct intensity records; 2 distinct collection timestamps; 0 missing forecasts, 0 negative forecasts, and 0 missing timestamps | **PASS** | evidence/Day3/SQL-06_Snapshot_Validation.png | Executed on the isolated gb_energy_test database |
| SQL-07 | 2026-11-22/23 | Three business-key duplicate queries returned zero; fourth query not evidenced | **REVIEW** | Prior terminal outputs | Needs remaining checks |
| SQL-08 | 2026-11-23 | Seven expected FK relationships verified | **PASS** | evidence/Day3/SQL-08_Foreign_Keys.png | Executed on the isolated gb_energy_test database |
| SQL-09 | 2026-11-22/23 | Counts and earlier run records persisted after down/up without -v; selected record IDs not compared | **REVIEW** | Prior terminal outputs | Needs remaining checks |
| SQL-10 | 2026-11-22/23 | 48 records per city in ingestion logs; SQL city coverage query not evidenced | **REVIEW** | PDF §4; main collector logs | Needs remaining checks |
| SQL-11 | Not verified | No verified completion timestamp consistency query | **PENDING** | None | Not executed |
| SQL-12 | 2026-11-23 | All seven orphan-record checks returned zero orphan records | **PASS** | evidence/Day3/SQL-12_Orphan_Records.png | Executed on the isolated gb_energy_test database |
| INT-01 | 2026-11-22/23 | db healthy and collector running | **PASS** | evidence/01_Main_Docker_Containers.png | Observed evidence; review cited reference |
| INT-02 | 2026-11-22/23 | Fresh isolated DB created 8 tables; seeds 2 sources, 9 fuels, 3 locations | **PASS** | evidence/03_Test_Database_Tables.png; 04_Reference_Data.png | Observed evidence; review cited reference |
| INT-03 | 2026-11-22/23 | Collector connected to gb_energy_test successfully | **PASS** | PDF §4; run logs | Observed evidence; review cited reference |
| INT-04 | 2026-11-22/23 | Baseline carbon 97, generation 9, weather 144 | **PASS** | PDF §4 | Observed evidence; review cited reference |
| INT-05 | 2026-11-22/23 | Success runs 1–3 and failed run 4 with error logged | **PASS** | evidence/06_Failure_Recovery_Run_History.png | Observed evidence; review cited reference |
| INT-06 | 2026-11-22/23 | Repeated run used UPSERT with 0 inserted; duplicate-key SQL fourth query not evidenced | **REVIEW** | PDF §7; prior terminal outputs | Needs remaining checks |
| INT-07 | 2026-11-22/23 | Two observed main-scheduler starts at 22:23:40Z and 23:23:40Z, second exit 0 | **PASS** | PDF §8; supplied collector logs | Observed evidence; review cited reference |
| INT-08 | 2026-11-22/23 | Data counts and earlier run records survived down/up; record-identity comparison incomplete | **REVIEW** | Prior terminal outputs | Needs remaining checks |
| INT-09 | 2026-11-22/23 | One run_hourly.py process observed; no cross-process lock tested | **REVIEW** | evidence/07_Active_Scheduler_Process.png | Needs remaining checks |
| INT-10 | 2026-11-22/23 | Injected failure logged; manual recovery runs 5–7 succeeded. Automatic scheduler recovery after a failed cycle NOT tested | **REVIEW** | PDF §§5–7; evidence/06_Failure_Recovery_Run_History.png | Needs remaining checks |

**INT-10 scope:** Manual Carbon API failure simulation and manual recovery are demonstrated. Automatic continuation of the hourly scheduler after a failed scheduled cycle remains **PENDING** as a separate sub-requirement.
**Evidence provenance:** Retal’s isolated Docker test evidence and team-provided main Docker logs are differentiated in the PDF. Do not attribute team members’ runs to Retal.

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

- **Pass:** The actual result meets the expected result and supporting evidence is available.
- **Fail:** The actual result does not meet the expected result.
- **Pending:** The test has not yet been executed.
- **Blocked:** The test cannot be executed because a required component or dependency is unavailable.
- **Review:** The result requires further inspection before a final Pass or Fail status can be assigned.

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
**Total Planned Tests:** 23
**Test Execution Summary:**
- PASS: 12
- REVIEW: 10
- PENDING: 1
- SQL Validation Tests: 13
- Docker and Pipeline Integration Tests: 10
**Overall Status:** Pending
**Known Limitation:** Carbon Intensity and Generation Mix share `source_name = carbon_intensity` in `ingestion_runs`. This limitation must be considered when interpreting ingestion logs and verifying the two ingestion operations separately.

The final testing outcome will be documented after execution, evidence collection, and review of the observed results.

No test is considered passed solely because its SQL query or configuration file has been written.

## 6. Review and Coordination Notes

- The approved `schema.sql` remains unchanged.
- The original Day 3 SQL and integration tests are retained.
- INT-09 and INT-10 are added based on team review feedback.
- Scheduler testing must be coordinated with the team members responsible for Python integration and Docker configuration.
- Existing Day 2 tests do not need to be repeated solely because these Day 3 documentation updates were made.
- `validation_queries.sql` must be shared separately for review against the approved schema.
- SQL query compatibility and integration test outcomes must be verified during execution.
