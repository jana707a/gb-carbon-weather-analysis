# Day 5 central deployment

Use a local Docker Engine 28 or later in Linux amd64 mode and Compose 2.33.1 or later. Confirm that TCP port 5305 and both Day 5 subnets are free, and that Docker's data filesystem and the disk hosting it have at least 5 GiB free. For a fresh install, confirm that previous project containers are stopped and the Day 5 project, containers, volume, networks, and private directory are absent. Inspect the exact image digests in [compose.day5.yaml](../../compose.day5.yaml) for linux/amd64 and pull only missing pins.

On the Windows central host, run this once from the checkout in PowerShell 7.4 or later, after preflight and deployment approval.

    pwsh -NoProfile -File deploy/day5/bootstrap.ps1

It stores credentials in the ACL-restricted Day 5 directory under Local AppData by default. For another location, pass a new directory outside the checkout using the script's PrivateDirectory parameter. Preserve the private Metabase encryption key with the database backup.

PostgreSQL joins only the internal backend bridge at `10.251.53.0/28` and has no host port mapping. Metabase also joins the dedicated frontend bridge at `10.199.253.0/28`, with IPv6, inter-container communication on that bridge, and IPv4 masquerading disabled. Docker uses that bridge to publish Metabase on `127.0.0.1:5305`. Check both subnets against Docker allocations and host routes before provisioning on another machine.

For an already running Windows deployment with only the internal bridge, apply the browser attachment once without recreating either container:

    pwsh -NoProfile -File deploy/day5/enable-browser.ps1

The helper checks the current Docker, Windows, and Docker VM IPv4 allocations before creating the frontend. It confirms the retained container IDs, backend and volume, loopback-only listener, and the existing JDBC connection. The same frontend is declared in Compose for fresh installs.

For a manual deployment on another host, supply the same named secret files in a private directory using DAY5_SECRET_DIR. Use the standalone Compose file with project gbcw-day5-i02. Start the db service alone. Authenticate as gbcw_day5_bootstrap on the fresh PostgreSQL instance and create gbcw_day5_project and gbcw_day5_metabase. Run schema.sql then migrations 001 through 006 in the project database in order using psql with ON_ERROR_STOP. Run access.sql once, install private SCRAM credentials, and run verify.sql and authenticated connection checks. As bootstrap owner, run `CREATE EXTENSION citext WITH SCHEMA public;` in gbcw_day5_metabase. The app login needs schema-local CREATE for Metabase's tables. Start Metabase and complete setup at http://127.0.0.1:5305. Add the project database using host db, port 5432, and gbcw_day5_bi. The Compose configuration separately connects the application to gbcw_day5_metabase as gbcw_day5_mb_app.

On the central Windows host, stop the retained services with `docker --context desktop-linux stop gbcw-day5-i02-metabase-1 gbcw-day5-i02-db-1`. On another host, use `docker compose -f compose.day5.yaml -p gbcw-day5-i02 stop` with DAY5_SECRET_DIR set. Preserve the volume. If bootstrap fails or a Day 5 resource or credentials directory already exists, inspect the failed step and current state before taking further action.

Use the Windows bootstrap's ResumeEmptyVolume switch only for an approved recovery before any database initialization. It requires the original private files and an empty, unattached Day 5 volume verified directly through Docker Desktop. It refuses existing containers, a retained network, an initialized or unreadable volume, and altered credential ACLs. Failures later in setup require phase-specific inspection.

For an approved login repair after the project schema and access rules are already installed, use the separate RepairRuntimeAuthentication switch. It requires the original private credentials, a matching deployment UUID, a clear policy, and an empty Metabase app database. It uses PostgreSQL's native psql password command and session-local logging controls. It does not enter the database initialization or migration path.

The Generation cutover written at setup is provisional. On I03 activation, choose the approved UTC hour for the actual collection window and verify the persisted deployment UUID and clear latch. The operator can later verify lineage using the existing serving origins and private receipts in the project database. The BI connection can read the two aggregate freshness views. The optional V07 serving view is installed separately from bootstrap and provides the aggregate NOT_DUE interface. Follow the dashboard setup sequence below for a fresh reference deployment.

Use `pwsh -NoProfile -File deploy/day5/bootstrap.ps1 -VerifyMetabaseOnly` after setup to verify the persisted connection and run one read-only seed query. An equivalent native query in Metabase's SQL editor uses the Day 5 Analytics connection:

    SELECT current_database() AS database_name,
           current_user AS reader_name,
           count(*) AS fuel_count
    FROM public.fuel_types;

Expect gbcw_day5_project, gbcw_day5_bi, and 9. On the central host, open Metabase at http://127.0.0.1:5305. The frontend attachment enables the loopback publication that Docker Desktop suppresses on an internal-only network.

If the administrator was already created and the analytics connection is missing, use the RegisterMetabaseAnalytics switch for the approved connection registration and readback. It requires the existing app database owner and administrator, refuses an existing Day 5 Analytics connection, and skips instance setup.

## Dashboard setup for a fresh reference deployment

Use the PostgreSQL 18.7 and Metabase OSS v0.65.7 image digest pins in [compose.day5.yaml](../../compose.day5.yaml). Complete the database and Metabase setup above first, including `schema.sql`, M001–M006, Day 5 grants, the separate Metabase application database, and the `Day 5 Analytics` registration as `gbcw_day5_bi`.

1. Before collection, run `pwsh -NoProfile -File analytics/day5/v01/configure-metabase.ps1` from the Windows checkout. It uses the retained owner SQL and creates the 15 baseline questions and Date Range, City and Fuel Type filters on one dashboard.
2. With separate deployment approval, install the [V07 serving view](../../analytics/day5/v01/V07_SERVING_PROPOSAL.md#installation-and-rollback) once in the project database. Use the target deployment's own ID. For this reference setup the view must represent six pending slots, starting at `2026-12-03T08:10:00Z`, with Generation cutover `2026-12-03T08:00:00Z`, history disabled and no active cycle.
3. With the 15 baseline placements still present and before any collection, run `pwsh -NoProfile -File analytics/day5/v01/configure-metabase.ps1 -OperationalV07Only`. It adds the three operational questions without replacing the existing filters. The pre-live probes expect the 3 December 2026 UTC reference date and six pending Generation slots. A populated environment or a different reference schedule does not meet those validation prerequisites. See the [recorded pre-live setup](../../analytics/day5/v01/I05_PRELIVE.md).

For the existing central deployment, retain the volume and saved dashboard state. Use the existing containers and dashboard for normal operation. These setup passes are for initial creation of the reference dashboard. Do not rerun them against the populated central dashboard. Saved-state restart evidence is separate from an isolated clean-deployment rehearsal.

## Bounded Day 5 collection on 3 December 2026

The one-time Windows task **GB Carbon Weather Day 5 I03 20261203** starts its controller at 11:09 Saudi time. The first collector start is at 11:10, the sixth is at 16:10, and the hard UTC cutoff is 13:20 (16:20 Saudi time). Keep Windows plugged in, awake and signed in to the same user, with Docker Desktop's Linux engine running. Locking the screen is fine. A start delayed by 30 seconds or more is a missed slot. Later slots require a committed readback of the previous slot. The collector has no restart policy and stops between slots.

From this checkout, read status or request a safe stop:

    pwsh -NoProfile -File deploy/day5/collect-control.ps1 -Mode Status
    pwsh -NoProfile -File deploy/day5/collect-control.ps1 -Mode Stop

The private I03 directory under Local AppData records UTC status, attempt reservations and completions, cycle outcomes, coverage and receipt references. A stop request skips later starts and allows a cycle already underway to drain. On a five-minute overrun, the controller detaches only collector egress, records the uncertainty and stops scheduling. It leaves the database connection and latch intact for inspection.

### Source compliance reviewed 2 December 2026

- Credit **National Energy System Operator, Carbon Intensity API** for Carbon and Generation. Its API is currently free and its data are CC BY 4.0. The provider applies a rate limit without publishing a numeric ceiling in the linked terms. The approved project ceiling is 22 NESO attempts across the forward Carbon and Generation endpoints, including retries. Use text credit and identify project transformations. [API documentation](https://api.carbonintensity.org.uk/), [NESO terms](https://github.com/carbon-intensity/terms), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Credit **Open-Meteo weather forecasts** and identify the project’s unit conversion, UTC alignment, and aggregation where applicable. The free hosted API is for non-commercial use, including educational work, and its data are CC BY 4.0. Published limits are 600/minute, 5,000/hour, 10,000/day, and 300,000/month and limits apply per IP and application. The approved scope caps Open-Meteo at 36 HTTP attempts, one city per request, five hourly variables and a 48-hour forecast. [Hosted terms](https://open-meteo.com/en/terms), [Call accounting](https://open-meteo.com/en/pricing), [Weather documentation](https://open-meteo.com/en/docs)

The client ledger charges an attempt before network dispatch, including an ambiguous dispatch. Stored coverage and receipt references are operational evidence. Saved-card refresh and a contributing-value lineage demonstration require their corresponding dashboard evidence.
