
# Day 3 – Testing and Validation Plan

**Project:** Great Britain Carbon Intensity and Weather Data Analysis

**Day:** 3

**Document Purpose:** Define the tests required to validate the PostgreSQL database, data ingestion pipeline, Docker deployment, and scheduled execution.

## 1. Testing Objectives

The objectives of Day 3 testing are to:

1. Verify that the PostgreSQL database contains the eight required tables and seven expected foreign key relationships.
2. Validate carbon intensity, generation mix, weather, and forecast snapshot data.
3. Detect duplicate records, invalid values, and missing measurements.
4. Verify ingestion execution logs and completion statuses.
5. Test Docker container startup and database connectivity.
6. Verify data persistence after Docker container recreation.
7. Verify scheduled ingestion execution and confirm that repeated runs do not create duplicate business keys.

## 2. Testing Environment

- **Database:** PostgreSQL
- **Data Collection:** Python
- **Containerization:** Docker and Docker Compose
- **Data Sources:** Carbon Intensity API and Open-Meteo API
- **SQL Validation File:** `validation_queries.sql`
- **Project Repository:** `gb-carbon-weather-analysis`

**Execution Status:** Pending

Tests will be executed after the team's Docker environment and scheduled ingestion pipeline are integrated.

## 3. SQL Validation Test Cases

The following test cases are defined in `validation_queries.sql`.

All SQL validation queries are read-only and must be executed against the PostgreSQL database after integration.

| Test ID | Test Case | Expected Result | Status |
|---|---|---|---|
| SQL-01 | Verify required database tables | All 8 required tables exist | Pending |
| SQL-02 | Validate carbon intensity records | No invalid periods or negative values; nullable fields are reviewed | Pending |
| SQL-03 | Validate generation mix records | No invalid percentages or periods | Pending |
| SQL-04 | Validate hourly weather records | No invalid weather measurements; missing measurements are reviewed | Pending |
| SQL-05 | Review pipeline ingestion runs | Run statuses, counts, and errors can be inspected | Pending |
| SQL-06 | Validate carbon forecast snapshots | No missing or negative required values | Pending |
| SQL-07 | Check duplicate business keys | 4 rows; all `duplicate_groups = 0` | Pending |
| SQL-08 | Verify foreign key relationships | 7 expected relationships return PASS | Pending |
| SQL-09 | Check database persistence | Record counts are compared before and after container recreation; record identity is also verified separately | Pending |
| SQL-10 | Verify weather coverage | Exactly 3 rows; London, Manchester, and Edinburgh each return PASS | Pending |
| SQL-11 | Validate ingestion run completion | Completed runs have valid finish times; running and failed runs are reviewed | Pending |
| SQL-12 | Check referential integrity | 7 relationships; all `orphan_records = 0` | Pending |

### 3.1 SQL Test Execution

1. Start the integrated PostgreSQL environment.
2. Connect to the project database.
3. Open `validation_queries.sql`.
4. Execute the SQL validation queries.
5. Compare the actual results with the expected results.
6. Record the results and capture supporting evidence.
7. Mark each test as Pass, Fail, Pending, or Blocked based on the observed results and execution conditions.

**Important Notes:**

- Missing forecast or actual values may be allowed by the database schema and should be reviewed rather than automatically treated as failures.
- Missing weather measurements should be documented and reviewed because the corresponding fields are nullable.
- SQL-05 is an inspection query; successful execution does not mean all ingestion runs succeeded.
- SQL-09 records table counts, but record counts alone do not prove that the same records were preserved.
- SQL-11 checks consistency between run status and timestamps. A correctly logged failed run does not indicate successful ingestion.
- SQL-08 checks the seven expected foreign key relationships. It does not independently establish that no additional relationships exist.
- No SQL test is marked as Pass until its actual result has been verified.

## 4. Docker and Pipeline Integration Test Cases

The following tests will be performed after integrating the team's Python ingestion pipeline and Docker environment.

| Test ID | Test Case | Expected Result | Status |
|---|---|---|---|
| INT-01 | Docker Compose startup | Required services start successfully and remain operational | Pending |
| INT-02 | PostgreSQL initialization | All 8 tables and required reference data are created in a fresh database | Pending |
| INT-03 | Python-to-PostgreSQL connection | The Python ingestion service connects successfully to PostgreSQL | Pending |
| INT-04 | Live API ingestion | Data is retrieved from the Carbon Intensity API and Open-Meteo API and stored successfully | Pending |
| INT-05 | Ingestion logging | Pipeline executions are recorded in `ingestion_runs` with appropriate statuses, timestamps, and counts | Pending |
| INT-06 | Repeated ingestion and UPSERT | Reprocessing the same source records does not create duplicate business keys | Pending |
| INT-07 | Scheduled ingestion | The configured scheduler triggers ingestion at the expected interval | Pending |
| INT-08 | Data persistence | Previously stored records remain available after container recreation without deleting the database volume | Pending |

### 4.1 Integration Test Execution

1. Confirm that the approved `schema.sql` and integrated Python ingestion code are used.
2. Start the Docker environment using the team's Docker Compose configuration.
3. Check the required services and review their container logs.
4. Verify PostgreSQL initialization, including the eight tables and reference data.
5. Confirm that Python connects to PostgreSQL using the configured environment variables.
6. Execute or observe live API ingestion and inspect the resulting database records.
7. Verify ingestion logs and repeat ingestion using the same source records to check UPSERT behavior.
8. Observe scheduled executions and compare their timestamps with the configured interval.
9. Record table counts and identifiers of selected existing records before container recreation.
10. Stop and recreate the containers without deleting the PostgreSQL volume.
11. Confirm that the selected records and their identifiers remain available after recreation.
12. Document the actual results and supporting evidence.

### 4.2 Evidence Collection

For each executed test, record:

- Test ID
- Execution date
- Actual result
- Status (Pass, Fail, Pending, or Blocked)
- Evidence reference (screenshot, SQL output, or container log)
- Notes about any errors or limitations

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

The following table will be completed after the SQL validation and integration tests are executed.

| Test ID | Execution Date | Actual Result | Status | Evidence | Notes |
|---|---|---|---|---|---|
| SQL-01 to SQL-12 | Not executed | Not available | Pending | Not collected | Execute SQL validation queries |
| INT-01 to INT-08 | Not executed | Not available | Pending | Not collected | Execute after team integration |

Each test will receive an individual result entry during execution, including its execution date, actual result, status, evidence reference, and relevant notes. The grouped rows above are planning placeholders only.

### 5.2 Acceptance Criteria

A test is considered successful only when its observed result satisfies the corresponding expected result.

The acceptance criteria are:

1. All eight required PostgreSQL tables exist.
2. All seven expected foreign key relationships are present.
3. Data validation identifies no values that violate the defined database constraints.
4. No duplicate business keys or orphan records are detected.
5. London, Manchester, and Edinburgh each have weather records.
6. The ingestion pipeline successfully retrieves and stores data from the configured APIs.
7. Ingestion runs are logged with appropriate statuses, timestamps, and record counts.
8. Repeated ingestion does not create duplicate business keys.
9. Docker services start successfully and the Python application connects to PostgreSQL.
10. Scheduled ingestion runs at the configured interval.
11. Previously stored database records remain available after container recreation without deleting the persistent volume.
12. Supporting evidence is recorded for each completed test.

Nullable values and failed ingestion attempts must be reviewed in context rather than automatically classified as database validation failures.

### 5.3 Test Status Definitions

- **Pass:** The actual result meets the expected result and supporting evidence is available.
- **Fail:** The actual result does not meet the expected result.
- **Pending:** The test has not yet been executed.
- **Blocked:** The test cannot be executed because a required component or dependency is unavailable.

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

**Total Planned Tests:** 20

- SQL Validation Tests: 12
- Docker and Pipeline Integration Tests: 8

**Overall Status:** Pending

The final testing outcome will be documented after execution, evidence collection, and review of the observed results.

No test is considered passed solely because its SQL query or configuration file has been written.
