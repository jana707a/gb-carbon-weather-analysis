-- Option B. Apply only through the separately approved PostgreSQL 18 deployment.
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gb_carbon_writer') THEN
        CREATE ROLE gb_carbon_writer NOLOGIN NOINHERIT;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gb_carbon_writer' AND
               (rolcanlogin OR rolinherit OR rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls))
       OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.roleid,m.member)
                  WHERE r.rolname = 'gb_carbon_writer') THEN
        RAISE EXCEPTION 'Unexpected attributes or memberships on the Carbon writer role';
    END IF;
END $$;
CREATE SCHEMA carbon_private AUTHORIZATION gb_carbon_writer;

CREATE TABLE carbon_private.policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    deployment_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    history_enabled boolean NOT NULL DEFAULT false,
    floor_utc timestamptz,
    lookback_minutes integer,
    grace_minutes integer,
    active_cycle uuid REFERENCES ingestion_meta.pipeline_cycles(cycle_id),
    active_pid integer,
    active_login name,
    anchor timestamptz,
    CHECK (NOT history_enabled OR (
        floor_utc IS NOT NULL AND isfinite(floor_utc)
        AND extract(epoch FROM floor_utc) % 1800 = 0
        AND lookback_minutes BETWEEN 30 AND 20160 AND lookback_minutes % 30 = 0
        AND grace_minutes >= 0 AND grace_minutes < lookback_minutes
        AND lookback_minutes IS NOT NULL AND grace_minutes IS NOT NULL)),
    CHECK ((active_cycle IS NULL AND active_pid IS NULL AND active_login IS NULL AND anchor IS NULL)
        OR (active_cycle IS NOT NULL AND active_pid IS NOT NULL AND active_login IS NOT NULL AND anchor IS NOT NULL))
);
INSERT INTO carbon_private.policy DEFAULT VALUES;

ALTER TABLE ingestion_meta.fetch_attempts
    ADD COLUMN call_at timestamptz,
    ADD COLUMN receipt_at timestamptz,
    ADD COLUMN response_sha256 text CHECK (response_sha256 ~ '^[0-9a-f]{64}$');

CREATE TABLE carbon_private.operations (
    run_id bigint NOT NULL REFERENCES ingestion_meta.task_runs(run_id),
    operation smallint NOT NULL CHECK (operation IN (1,2)),
    observation_order bigint GENERATED ALWAYS AS IDENTITY (CACHE 1 NO CYCLE) UNIQUE,
    endpoint text,
    requested_start timestamptz,
    requested_end timestamptz,
    grace_minutes integer,
    status text NOT NULL CHECK (status IN ('open','success','partial','failed','deferred','disabled','not_due')),
    reason text,
    accepted_attempt smallint,
    collected_at timestamptz,
    coverage jsonb,
    rejected_batch_sha256 bytea,
    batch_sha256 bytea,
    inserted_rows integer NOT NULL DEFAULT 0 CHECK (inserted_rows >= 0),
    updated_rows integer NOT NULL DEFAULT 0 CHECK (updated_rows >= 0),
    snapshot_inserts integer NOT NULL DEFAULT 0 CHECK (snapshot_inserts >= 0),
    PRIMARY KEY (run_id, operation),
    FOREIGN KEY (run_id, operation, accepted_attempt)
        REFERENCES ingestion_meta.fetch_attempts(run_id, operation, attempt)
);

ALTER TABLE ingestion_meta.quarantine
    ADD COLUMN carbon_operation smallint,
    ADD COLUMN carbon_attempt smallint,
    ADD FOREIGN KEY (run_id, carbon_operation) REFERENCES carbon_private.operations(run_id, operation),
    ADD FOREIGN KEY (run_id, carbon_operation, carbon_attempt)
        REFERENCES ingestion_meta.fetch_attempts(run_id, operation, attempt),
    ADD CHECK (carbon_attempt IS NULL OR carbon_operation IS NOT NULL);

CREATE TABLE carbon_private.actual_state (
    intensity_id bigint PRIMARY KEY REFERENCES public.carbon_intensity(intensity_id),
    run_id bigint NOT NULL,
    operation smallint NOT NULL,
    observed_at timestamptz NOT NULL,
    changed_at timestamptz,
    FOREIGN KEY (run_id, operation) REFERENCES carbon_private.operations(run_id, operation)
);
ALTER TABLE carbon_private.policy OWNER TO gb_carbon_writer;
ALTER TABLE carbon_private.operations OWNER TO gb_carbon_writer;
ALTER TABLE carbon_private.actual_state OWNER TO gb_carbon_writer;

-- Existing metadata grants remain for Generation and Weather. Guard both identities
-- of an UPDATE, including references that could otherwise be moved across datasets.
CREATE FUNCTION carbon_private.guard_metadata() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    old_row jsonb;
    new_row jsonb;
BEGIN
    IF current_user <> 'gb_carbon_writer' THEN
        IF TG_OP <> 'INSERT' THEN old_row := to_jsonb(OLD); END IF;
        IF TG_OP <> 'DELETE' THEN new_row := to_jsonb(NEW); END IF;
        IF COALESCE(old_row->>'dataset' = 'carbon', false)
            OR COALESCE(new_row->>'dataset' = 'carbon', false)
            OR COALESCE(old_row->>'task_key' = 'carbon', false)
            OR COALESCE(new_row->>'task_key' = 'carbon', false)
            OR old_row->>'carbon_operation' IS NOT NULL OR new_row->>'carbon_operation' IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM ingestion_meta.task_runs t
                WHERE t.task_key = 'carbon'
                  AND t.run_id IN ((old_row->>'run_id')::bigint, (new_row->>'run_id')::bigint)
            ) THEN
            RAISE EXCEPTION 'Managed Carbon metadata requires the protected writer' USING ERRCODE = '42501';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER carbon_guard_run BEFORE INSERT OR UPDATE OR DELETE ON public.ingestion_runs
    FOR EACH ROW EXECUTE FUNCTION carbon_private.guard_metadata();
CREATE TRIGGER carbon_guard_task BEFORE INSERT OR UPDATE OR DELETE ON ingestion_meta.task_runs
    FOR EACH ROW EXECUTE FUNCTION carbon_private.guard_metadata();
CREATE TRIGGER carbon_guard_attempt BEFORE INSERT OR UPDATE OR DELETE ON ingestion_meta.fetch_attempts
    FOR EACH ROW EXECUTE FUNCTION carbon_private.guard_metadata();
CREATE TRIGGER carbon_guard_quarantine BEFORE INSERT OR UPDATE OR DELETE ON ingestion_meta.quarantine
    FOR EACH ROW EXECUTE FUNCTION carbon_private.guard_metadata();
CREATE TRIGGER carbon_guard_outcome BEFORE INSERT OR UPDATE OR DELETE ON ingestion_meta.task_outcomes
    FOR EACH ROW EXECUTE FUNCTION carbon_private.guard_metadata();

CREATE FUNCTION carbon_private.check_session(p_cycle uuid) RETURNS carbon_private.policy
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE p carbon_private.policy;
BEGIN
    SELECT * INTO STRICT p FROM carbon_private.policy;
    IF p.active_cycle IS DISTINCT FROM p_cycle OR p.active_pid IS DISTINCT FROM pg_backend_pid()
       OR p.active_login IS DISTINCT FROM session_user OR NOT EXISTS (
          SELECT 1 FROM pg_locks
          WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted
            AND classid = 742153 AND objid = 1 AND objsubid = 2 AND mode = 'ExclusiveLock'
       ) THEN
        RAISE EXCEPTION 'Carbon cycle session does not own the dispatch lock';
    END IF;
    RETURN p;
END $$;

CREATE FUNCTION carbon_private.open_operation(p_run bigint, p_op smallint)
RETURNS carbon_private.operations
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    p carbon_private.policy;
    op carbon_private.operations;
    bounds_start timestamptz;
    bounds_end timestamptz;
    endpoint_url text;
    state text := 'open';
    base constant text := 'https://api.carbonintensity.org.uk/intensity/';
BEGIN
    p := carbon_private.check_session((SELECT cycle_id FROM ingestion_meta.task_runs
                                     WHERE run_id = p_run AND task_key = 'carbon'));
    IF p_op = 1 THEN
        bounds_start := p.anchor;
        bounds_end := p.anchor + interval '48 hours';
        endpoint_url := base || to_char(bounds_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"') || '/fw48h';
    ELSIF p_op = 2 AND EXISTS (
        SELECT 1 FROM carbon_private.operations WHERE run_id = p_run AND operation = 1
            AND status IN ('success','partial')
    ) THEN
        IF NOT p.history_enabled THEN state := 'disabled';
        ELSE
            bounds_end := p.anchor;
            bounds_start := greatest(p.floor_utc, p.anchor - make_interval(mins => p.lookback_minutes));
            IF bounds_start >= bounds_end THEN
                state := 'not_due';
                bounds_start := NULL;
                bounds_end := NULL;
            ELSE
                endpoint_url := base
                    || to_char(bounds_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"') || '/'
                    || to_char(bounds_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"');
            END IF;
        END IF;
    ELSE
        RAISE EXCEPTION 'Invalid Carbon operation order';
    END IF;
    INSERT INTO carbon_private.operations(run_id, operation, endpoint, requested_start, requested_end,
                                          grace_minutes, status)
    VALUES (p_run, p_op, endpoint_url, bounds_start, bounds_end, p.grace_minutes, state)
    RETURNING * INTO op;
    RETURN op;
END $$;

CREATE FUNCTION ingestion_meta.carbon_ready(p_deployment uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (SELECT 1 FROM carbon_private.policy WHERE deployment_id = p_deployment)
      AND pg_has_role(session_user, 'gb_collector', 'USAGE')
      AND (SELECT count(*) FROM pg_trigger
           WHERE tgfoid = 'carbon_private.guard_metadata()'::regprocedure
             AND tgenabled IN ('O','A') AND NOT tgisinternal
             AND (tgrelid,tgname) IN (
               ('public.ingestion_runs'::regclass,'carbon_guard_run'),
               ('ingestion_meta.task_runs'::regclass,'carbon_guard_task'),
               ('ingestion_meta.fetch_attempts'::regclass,'carbon_guard_attempt'),
               ('ingestion_meta.quarantine'::regclass,'carbon_guard_quarantine'),
               ('ingestion_meta.task_outcomes'::regclass,'carbon_guard_outcome')
             )) = 5
      AND (SELECT count(*) FROM pg_constraint
           WHERE (conrelid,conname) IN (
              ('public.carbon_intensity'::regclass,'carbon_unique'),
              ('public.carbon_forecast_snapshots'::regclass,'forecast_snapshot_unique')
           ) AND contype = 'u' AND convalidated) = 2
      AND NOT EXISTS (
        SELECT 1 FROM pg_roles r
        WHERE pg_has_role(session_user, r.oid, 'SET')
          AND (
            r.rolsuper OR r.rolcreaterole OR r.rolbypassrls
            OR r.rolname IN ('gb_carbon_writer', 'pg_write_all_data', 'pg_read_all_data')
            OR r.oid = (SELECT datdba FROM pg_database WHERE datname = current_database())
            OR EXISTS (
              SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE (n.nspname = 'carbon_private' OR
                    (n.nspname = 'public' AND c.relname IN ('carbon_intensity','carbon_forecast_snapshots')) OR
                    (n.nspname = 'ingestion_meta' AND c.relname IN
                       ('task_runs','fetch_attempts','task_outcomes','quarantine','pipeline_cycles')) OR
                    (n.nspname = 'public' AND c.relname = 'ingestion_runs'))
                AND (pg_has_role(r.oid, c.relowner, 'USAGE') OR
                    (c.relkind IN ('r','p') AND (
                      has_table_privilege(r.oid,c.oid,'TRUNCATE,TRIGGER') OR
                      ((n.nspname = 'carbon_private' OR n.nspname = 'public' AND c.relname <> 'ingestion_runs')
                       AND (has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE')
                            OR has_table_privilege(r.oid,c.oid,'DELETE'))))))
            )
            OR has_sequence_privilege(r.oid,'public.carbon_intensity_intensity_id_seq','USAGE,UPDATE')
            OR has_sequence_privilege(r.oid,'public.carbon_forecast_snapshots_snapshot_id_seq','USAGE,UPDATE')
            OR has_sequence_privilege(r.oid,'carbon_private.operations_observation_order_seq','USAGE,UPDATE')
            OR has_schema_privilege(r.oid,'carbon_private','CREATE')
            OR has_schema_privilege(r.oid,'ingestion_meta','CREATE')
            OR has_schema_privilege(r.oid,'public','CREATE')
          )
      )
$$;

CREATE FUNCTION ingestion_meta.carbon_begin_cycle(p_cycle uuid, p_deployment uuid)
RETURNS TABLE (run_id bigint, endpoint text, requested_start timestamptz, requested_end timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    parent_run bigint;
    op carbon_private.operations;
BEGIN
    IF NOT ingestion_meta.carbon_ready(p_deployment) THEN
        RAISE EXCEPTION 'Carbon deployment, login or effective grants do not match the approved contract';
    END IF;
    IF NOT pg_try_advisory_lock(742153, 1) THEN RETURN; END IF;
    IF EXISTS (SELECT 1 FROM carbon_private.policy WHERE active_cycle IS NOT NULL) THEN
        RAISE EXCEPTION 'Prior ingestion cycle is unresolved; operator reconciliation is required';
    END IF;
    INSERT INTO ingestion_meta.pipeline_cycles VALUES (p_cycle, 'hourly_ingestion');
    UPDATE carbon_private.policy SET active_cycle = p_cycle, active_pid = pg_backend_pid(),
        active_login = session_user, anchor = date_trunc('hour', clock_timestamp(), 'UTC');

    INSERT INTO public.ingestion_runs AS ir(source_id,status)
    SELECT source_id, 'running' FROM public.data_sources WHERE source_name = 'carbon_intensity'
    RETURNING ir.run_id INTO STRICT parent_run;
    INSERT INTO ingestion_meta.task_runs
        (run_id,cycle_id,task_key,dataset,mapping_version,validation_version,endpoint)
    VALUES (parent_run,p_cycle,'carbon','carbon','s3-v1','s2-pandera-v1','carbon-forward');
    op := carbon_private.open_operation(parent_run, 1::smallint);
    RETURN QUERY SELECT parent_run, op.endpoint, op.requested_start, op.requested_end;
END $$;

CREATE FUNCTION ingestion_meta.carbon_open_history(p_run bigint)
RETURNS TABLE (status text, endpoint text, requested_start timestamptz, requested_end timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT o.status, o.endpoint, o.requested_start, o.requested_end
    FROM carbon_private.open_operation(p_run, 2::smallint) o
$$;

CREATE FUNCTION carbon_private.lock_operation(p_run bigint, p_op smallint) RETURNS carbon_private.operations
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE op carbon_private.operations;
BEGIN
    PERFORM carbon_private.check_session((SELECT cycle_id FROM ingestion_meta.task_runs
                                          WHERE run_id = p_run AND task_key = 'carbon'));
    SELECT * INTO STRICT op FROM carbon_private.operations
    WHERE run_id = p_run AND operation = p_op AND status = 'open' FOR UPDATE;
    RETURN op;
END $$;

CREATE FUNCTION ingestion_meta.carbon_attempt(p_run bigint, p_op smallint, p_try smallint,
    p_result text, p_http integer, p_reason text, p_delay double precision,
    p_call timestamptz, p_receipt timestamptz, p_digest text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    now_utc timestamptz := clock_timestamp();
    attempt_row ingestion_meta.fetch_attempts;
BEGIN
    PERFORM carbon_private.lock_operation(p_run,p_op);
    IF p_result = 'started' THEN
        IF p_try = 2 AND NOT EXISTS (
            SELECT 1 FROM ingestion_meta.fetch_attempts
            WHERE run_id = p_run AND operation = p_op AND attempt = 1 AND outcome = 'retry'
        ) THEN RAISE EXCEPTION 'Carbon retry has no durable retryable attempt'; END IF;
        INSERT INTO ingestion_meta.fetch_attempts(run_id,operation,attempt,provider)
        VALUES (p_run,p_op,p_try,'NESO');
        RETURN;
    END IF;

    SELECT * INTO STRICT attempt_row FROM ingestion_meta.fetch_attempts
    WHERE run_id = p_run AND operation = p_op AND attempt = p_try FOR UPDATE;
    IF attempt_row.outcome = 'retry' AND p_result = 'deferred' THEN
        UPDATE ingestion_meta.fetch_attempts SET outcome = 'deferred', finished_at = now_utc
        WHERE run_id = p_run AND operation = p_op AND attempt = p_try;
        RETURN;
    END IF;
    IF attempt_row.outcome <> 'started' OR p_result = 'started' THEN
        RAISE EXCEPTION 'Carbon attempt is already terminal';
    END IF;
    IF p_result = 'received' AND (
        p_http IS NULL OR p_http NOT BETWEEN 200 AND 299 OR p_call IS NULL OR p_receipt IS NULL
        OR NOT isfinite(p_call) OR NOT isfinite(p_receipt)
        OR p_call < attempt_row.started_at OR p_receipt < p_call OR p_receipt > now_utc
        OR p_digest IS NULL OR p_digest !~ '^[0-9a-f]{64}$'
    ) THEN RAISE EXCEPTION 'Carbon receipt clock or response evidence is untrusted'; END IF;
    UPDATE ingestion_meta.fetch_attempts SET finished_at = now_utc, outcome = p_result,
        http_status = p_http, reason = p_reason, delay_seconds = p_delay,
        call_at = p_call, receipt_at = p_receipt, response_sha256 = p_digest
    WHERE run_id = p_run AND operation = p_op AND attempt = p_try;
END $$;

CREATE FUNCTION carbon_private.rows(p_rows jsonb)
RETURNS TABLE (s timestamptz, e timestamptz, f numeric, a numeric, i text)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT * FROM jsonb_to_recordset(p_rows) AS r(s timestamptz,e timestamptz,f numeric,a numeric,i text)
$$;

CREATE FUNCTION carbon_private.valid_excerpt(p_value jsonb, p_depth integer)
RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE child record; val text;
BEGIN
    IF p_value='{"omitted":true}'::jsonb THEN RETURN true; END IF;
    IF p_depth>7 THEN RETURN false; END IF;
    CASE jsonb_typeof(p_value)
      WHEN 'object' THEN
        IF p_value ? 'redacted_type' THEN
            RETURN p_value=jsonb_build_object('redacted_type',p_value->>'redacted_type')
               AND coalesce((p_value->>'redacted_type') COLLATE "C" IN ('str','int','Decimal','float'),false);
        END IF;
        FOR child IN SELECT key,value FROM jsonb_each(p_value) LOOP
            IF child.key COLLATE "C" NOT IN ('data','from','to','intensity','forecast','actual','index','generationmix','fuel','perc',
                'latitude','longitude','utc_offset_seconds','hourly_units','hourly','time','wind_speed_80m',
                'wind_direction_80m','wind_speed_180m','wind_direction_180m','sunshine_duration')
               OR NOT carbon_private.valid_excerpt(child.value,p_depth+1) THEN RETURN false; END IF;
        END LOOP;
      WHEN 'array' THEN
        FOR child IN SELECT value FROM jsonb_array_elements(p_value) LOOP
            IF NOT carbon_private.valid_excerpt(child.value,p_depth+1) THEN RETURN false; END IF;
        END LOOP;
      WHEN 'number' THEN
        RETURN p_value::text ~ '^-?[0-9]{1,17}$' AND abs((p_value::text)::numeric)<=10000000000000000;
      WHEN 'string' THEN
        val := p_value #>> '{}';
        RETURN val COLLATE "C" IN ('biomass','coal','imports','gas','nuclear','other','hydro','solar','wind',
                       'very','low','moderate','high','veryhigh','verylow','km/h','°','s')
          OR val COLLATE "C" ~ '^(-?[0-9]{1,16}([.][0-9]{1,16})?|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})?)$';
      WHEN 'boolean' THEN RETURN true;
      WHEN 'null' THEN RETURN true;
      ELSE RETURN false;
    END CASE;
    RETURN true;
END $$;

CREATE FUNCTION ingestion_meta.carbon_quarantine(p_run bigint, p_op smallint, p_try smallint,
    p_rows jsonb, p_excerpt jsonb, p_truncated boolean)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op carbon_private.operations;
BEGIN
    op := carbon_private.lock_operation(p_run,p_op);
    IF NOT EXISTS (SELECT 1 FROM ingestion_meta.fetch_attempts
        WHERE run_id = p_run AND operation = p_op AND attempt = p_try AND outcome = 'received') THEN
        RAISE EXCEPTION 'Carbon rejection requires an accepted attempt';
    END IF;
    IF p_rows IS NULL THEN
        IF p_excerpt IS NULL OR NOT (p_excerpt ? 'excerpt')
           OR p_excerpt <> jsonb_build_object('excerpt',p_excerpt->'excerpt')
           OR NOT carbon_private.valid_excerpt(p_excerpt->'excerpt',0) THEN
            RAISE EXCEPTION 'Invalid Carbon quarantine projection';
        END IF;
        IF octet_length(p_excerpt::text) > 8192 THEN
            p_excerpt := '{"excerpt":{"omitted":true}}'::jsonb;
            p_truncated := true;
        END IF;
        INSERT INTO ingestion_meta.quarantine(run_id,scope,reason,payload,truncated,carbon_operation,carbon_attempt)
        VALUES (p_run,'batch','Invalid Carbon response',p_excerpt,p_truncated,p_op,p_try);
    ELSE
        INSERT INTO ingestion_meta.quarantine(run_id,scope,reason,payload,truncated,carbon_operation,carbon_attempt)
        SELECT p_run,'slot','Unexpected Carbon window key',
            jsonb_build_object('from',s,'to',e),false,p_op,p_try
        FROM carbon_private.rows(p_rows)
        WHERE NOT (s >= op.requested_start AND e <= op.requested_end)
          AND e <> op.requested_start AND s <> op.requested_end;
        IF NOT FOUND THEN RAISE EXCEPTION 'No unexpected Carbon keys to quarantine'; END IF;
        UPDATE carbon_private.operations
        SET rejected_batch_sha256 = sha256(convert_to(p_rows::text,'UTF8'))
        WHERE run_id = p_run AND operation = p_op;
    END IF;
END $$;

CREATE FUNCTION ingestion_meta.carbon_apply(p_run bigint, p_op smallint, p_try smallint,
    p_collected timestamptz, p_raw integer, p_rows jsonb)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    op carbon_private.operations;
    digest bytea := sha256(convert_to(p_rows::text,'UTF8'));
    receipt timestamptz;
    source_key smallint;
    expected integer;
    valid_count integer;
    distinct_count integer;
    eligible_count integer;
    left_count integer;
    right_count integer;
    far_count integer;
    forecast_count integer;
    actual_count integer;
    mature_count integer;
    mature_actual integer;
    accepted_actual integer := 0;
    skipped_missing integer := 0;
    inserts integer := 0;
    updates integer := 0;
    snapshots integer := 0;
    result text;
    result_reason text;
    old_order bigint;
    old_changed timestamptz;
    accept_actual boolean;
    fact public.carbon_intensity;
    row_value record;
    snapshot_value numeric;
    new_forecast numeric(9,2);
    new_actual numeric(9,2);
    new_index text;
    changed_at timestamptz;
BEGIN
    op := carbon_private.lock_operation(p_run,p_op);
    SELECT receipt_at INTO STRICT receipt FROM ingestion_meta.fetch_attempts
    WHERE run_id = p_run AND operation = p_op AND attempt = p_try AND outcome = 'received';
    IF p_collected IS NULL OR NOT isfinite(p_collected) OR receipt IS NULL
       OR p_collected < receipt OR p_collected > clock_timestamp() THEN
        RAISE EXCEPTION 'Carbon collection timestamp is untrusted';
    END IF;

    IF p_rows IS NULL OR EXISTS (
        SELECT 1 FROM carbon_private.rows(p_rows)
        WHERE s IS NULL OR e IS NULL OR NOT isfinite(s) OR NOT isfinite(e)
           OR extract(epoch FROM s) % 1800 <> 0 OR e <> s + interval '30 minutes'
           OR f NOT BETWEEN 0 AND 9999999.99 OR a NOT BETWEEN 0 AND 9999999.99
    ) THEN RAISE EXCEPTION 'Invalid normalized Carbon rows'; END IF;
    expected := extract(epoch FROM (op.requested_end - op.requested_start)) / 1800;
    SELECT count(*), count(DISTINCT s),
        count(*) FILTER (WHERE s >= op.requested_start AND e <= op.requested_end),
        count(*) FILTER (WHERE e = op.requested_start),
        count(*) FILTER (WHERE s = op.requested_end),
        count(*) FILTER (WHERE s >= op.requested_start AND e <= op.requested_end AND f IS NOT NULL),
        count(*) FILTER (WHERE s >= op.requested_start AND e <= op.requested_end AND a IS NOT NULL),
        count(*) FILTER (WHERE s >= op.requested_start AND e <= op.requested_end
                         AND e + make_interval(mins => op.grace_minutes) <= op.requested_end),
        count(*) FILTER (WHERE s >= op.requested_start AND e <= op.requested_end AND a IS NOT NULL
                         AND e + make_interval(mins => op.grace_minutes) <= op.requested_end)
    INTO valid_count,distinct_count,eligible_count,left_count,right_count,forecast_count,actual_count,
         mature_count,mature_actual
    FROM carbon_private.rows(p_rows);
    far_count := valid_count - eligible_count - left_count - right_count;
    IF valid_count <> distinct_count OR p_raw IS NULL OR p_raw < valid_count THEN
        RAISE EXCEPTION 'Invalid Carbon key counts';
    END IF;
    IF far_count > 0 AND op.rejected_batch_sha256 IS DISTINCT FROM digest THEN
        RAISE EXCEPTION 'Unexpected Carbon keys lack matching durable quarantine';
    END IF;
    SELECT source_id INTO STRICT source_key FROM public.data_sources WHERE source_name = 'carbon_intensity';
    FOR row_value IN
        SELECT * FROM carbon_private.rows(p_rows)
        WHERE s >= op.requested_start AND e <= op.requested_end ORDER BY s
    LOOP
        SELECT * INTO fact FROM public.carbon_intensity
        WHERE source_id = source_key AND period_start = row_value.s AND period_end = row_value.e FOR UPDATE;
        IF fact.intensity_id IS NULL AND p_op = 2 THEN
            skipped_missing := skipped_missing + 1;
            CONTINUE;
        END IF;
        SELECT o.observation_order, st.changed_at INTO old_order, old_changed
        FROM carbon_private.actual_state st
        JOIN carbon_private.operations o USING (run_id, operation)
        WHERE st.intensity_id = fact.intensity_id;
        accept_actual := row_value.a IS NOT NULL
            AND (old_order IS NULL OR op.observation_order > old_order);
        new_forecast := CASE WHEN p_op = 1 THEN row_value.f ELSE fact.forecast_value END;
        new_actual := CASE WHEN accept_actual THEN row_value.a ELSE fact.actual_value END;
        new_index := CASE WHEN p_op = 1 THEN coalesce(row_value.i,fact.intensity_index) ELSE fact.intensity_index END;
        changed_at := CASE WHEN accept_actual AND new_actual IS DISTINCT FROM fact.actual_value
                           THEN transaction_timestamp() ELSE old_changed END;
        IF fact.intensity_id IS NULL THEN
            INSERT INTO public.carbon_intensity(source_id,period_start,period_end,forecast_value,actual_value,intensity_index)
            VALUES (source_key,row_value.s,row_value.e,new_forecast,new_actual,new_index)
            RETURNING * INTO fact;
            inserts := inserts + 1;
        ELSIF (new_forecast,new_actual,new_index) IS DISTINCT FROM
              (fact.forecast_value,fact.actual_value,fact.intensity_index) THEN
            UPDATE public.carbon_intensity SET forecast_value = new_forecast, actual_value = new_actual,
                intensity_index = new_index, last_collected_at = transaction_timestamp()
            WHERE intensity_id = fact.intensity_id;
            updates := updates + 1;
        END IF;
        IF accept_actual THEN
            INSERT INTO carbon_private.actual_state VALUES (fact.intensity_id,p_run,p_op,p_collected,changed_at)
            ON CONFLICT (intensity_id) DO UPDATE SET run_id = excluded.run_id, operation = excluded.operation,
                observed_at = excluded.observed_at, changed_at = excluded.changed_at;
            accepted_actual := accepted_actual + 1;
        END IF;
        IF p_op = 1 AND new_forecast IS NOT NULL THEN
            INSERT INTO public.carbon_forecast_snapshots(intensity_id,collected_at,forecast_value)
            VALUES (fact.intensity_id,p_collected,new_forecast)
            ON CONFLICT ON CONSTRAINT forecast_snapshot_unique DO NOTHING;
            IF FOUND THEN snapshots := snapshots + 1;
            ELSE
                SELECT forecast_value INTO STRICT snapshot_value FROM public.carbon_forecast_snapshots
                WHERE intensity_id = fact.intensity_id AND collected_at = p_collected;
                IF snapshot_value IS DISTINCT FROM new_forecast THEN
                    RAISE EXCEPTION 'Carbon: conflicting forecast for existing snapshot' USING ERRCODE = 'PCA01';
                END IF;
            END IF;
        END IF;
    END LOOP;

    IF eligible_count = 0 THEN result := 'failed'; result_reason := 'no_eligible_keys';
    ELSIF eligible_count < expected OR far_count > 0
       OR (p_op = 1 AND forecast_count < expected)
       OR (p_op = 2 AND accepted_actual < expected) THEN
        result := 'partial';
        result_reason := CASE
            WHEN p_op = 1 AND forecast_count = 0 THEN 'no_eligible_forecast_values'
            WHEN p_op = 2 AND accepted_actual = 0 THEN 'no_accepted_actual_values'
            ELSE 'incomplete_coverage' END;
    ELSE result := 'success';
    END IF;
    UPDATE carbon_private.operations SET status = result, reason = result_reason, accepted_attempt = p_try,
        collected_at = p_collected, batch_sha256 = digest, inserted_rows = inserts,
        updated_rows = updates, snapshot_inserts = snapshots,
        coverage = jsonb_build_object('raw_rows',p_raw,'valid_distinct',valid_count,'expected',expected,
          'eligible',eligible_count,'missing',expected-eligible_count,'left_touch',left_count,
          'right_touch',right_count,'unexpected',far_count,'forecast_non_null',forecast_count,
          'actual_non_null',actual_count,'accepted_actual',accepted_actual,'skipped_missing_fact',skipped_missing,
          'mature_expected',CASE WHEN p_op = 2 THEN greatest(0, expected-ceil(op.grace_minutes/30.0)::integer) END,
          'mature_eligible',CASE WHEN p_op = 2 THEN mature_count END,
          'mature_actual_non_null',CASE WHEN p_op = 2 THEN mature_actual END)
    WHERE run_id = p_run AND operation = p_op;
    RETURN result;
END $$;

CREATE FUNCTION ingestion_meta.carbon_fail(p_run bigint, p_op smallint, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM carbon_private.lock_operation(p_run,p_op);
    IF p_reason NOT IN ('invalid_payload','snapshot_conflict','transport','deferred','quarantine_failed')
       OR EXISTS (SELECT 1 FROM ingestion_meta.fetch_attempts
                  WHERE run_id = p_run AND operation = p_op AND outcome = 'started') THEN
        RAISE EXCEPTION 'Unresolved Carbon attempt or unsupported failure';
    END IF;
    IF p_reason IN ('invalid_payload','snapshot_conflict') AND NOT EXISTS (
        SELECT 1 FROM ingestion_meta.quarantine
        WHERE run_id = p_run AND carbon_operation = p_op AND scope = 'batch'
    ) THEN RAISE EXCEPTION 'Carbon failure lacks durable quarantine'; END IF;
    UPDATE carbon_private.operations
    SET status = CASE WHEN p_reason = 'deferred' THEN 'deferred' ELSE 'failed' END, reason = p_reason
    WHERE run_id = p_run AND operation = p_op;
END $$;

-- Exact readback after a lost acknowledgement. No writer is resumed from this connection.
CREATE FUNCTION ingestion_meta.carbon_readback(p_run bigint,p_op smallint,p_try smallint,
    p_collected timestamptz,p_raw integer,p_rows jsonb)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT o.status FROM carbon_private.operations o
    JOIN ingestion_meta.task_runs t USING (run_id)
    CROSS JOIN carbon_private.policy p
    WHERE o.run_id = p_run AND o.operation = p_op AND o.accepted_attempt = p_try
      AND p.active_cycle = t.cycle_id AND p.active_login = session_user
      AND o.collected_at = p_collected AND (o.coverage->>'raw_rows')::integer = p_raw
      AND o.batch_sha256 = sha256(convert_to(p_rows::text,'UTF8'))
$$;

CREATE FUNCTION ingestion_meta.carbon_finish(p_run bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    run_cycle uuid;
    forward carbon_private.operations;
    history carbon_private.operations;
    result text;
    result_reason text;
    total_inserted integer;
    total_updated integer;
BEGIN
    SELECT cycle_id INTO STRICT run_cycle FROM ingestion_meta.task_runs WHERE run_id = p_run AND task_key = 'carbon';
    PERFORM carbon_private.check_session(run_cycle);
    SELECT * INTO STRICT forward FROM carbon_private.operations WHERE run_id = p_run AND operation = 1;
    SELECT * INTO history FROM carbon_private.operations WHERE run_id = p_run AND operation = 2;
    IF forward.status = 'open' OR history.status = 'open'
       OR (forward.status IN ('success','partial') AND history.status IS NULL) THEN
        RAISE EXCEPTION 'Carbon cannot finalize an unresolved operation';
    END IF;
    result := CASE WHEN forward.status NOT IN ('success','partial')
        OR history.status IN ('failed','deferred') THEN 'failed'
        WHEN forward.status = 'partial' OR history.status = 'partial' THEN 'partial' ELSE 'success' END;
    result_reason := CASE WHEN history.status IN ('failed','deferred') THEN history.reason
                          ELSE coalesce(forward.reason,history.reason) END;
    total_inserted := forward.inserted_rows + coalesce(history.inserted_rows,0);
    total_updated := forward.updated_rows + coalesce(history.updated_rows,0);
    UPDATE public.ingestion_runs
    SET status = CASE WHEN result = 'failed' THEN 'failed' ELSE 'success' END,
        finished_at = clock_timestamp(), inserted_rows = total_inserted, updated_rows = total_updated,
        error_message = result_reason
    WHERE run_id = p_run AND status = 'running';
    IF NOT FOUND THEN RAISE EXCEPTION 'Expected running Carbon parent'; END IF;
    UPDATE ingestion_meta.task_runs SET endpoint = forward.endpoint,
        requested_start = forward.requested_start, requested_end = forward.requested_end,
        observed_at = CASE WHEN forward.status IN ('success','partial') THEN forward.collected_at END,
        returned_coverage = jsonb_build_object('forward',forward.coverage,'history',history.coverage,
                                                'history_status',history.status),
        accepted_count = coalesce((forward.coverage->>'eligible')::integer,0)
                       + coalesce((history.coverage->>'accepted_actual')::integer,0),
        quarantine_failed = coalesce(forward.reason = 'quarantine_failed',false)
                         OR coalesce(history.reason = 'quarantine_failed',false)
    WHERE run_id = p_run;
    INSERT INTO ingestion_meta.task_outcomes(cycle_id,task_key,run_id,outcome,reason)
    VALUES (run_cycle,'carbon',p_run,result,result_reason);
    RETURN result;
END $$;

CREATE FUNCTION ingestion_meta.carbon_close_cycle(p_cycle uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM carbon_private.check_session(p_cycle);
    IF (SELECT count(*) FROM ingestion_meta.task_outcomes WHERE cycle_id = p_cycle) <> 3
       OR EXISTS (SELECT 1 FROM ingestion_meta.task_runs t
                  JOIN public.ingestion_runs r USING (run_id)
                  WHERE t.cycle_id = p_cycle AND r.status = 'running')
       OR EXISTS (SELECT 1 FROM ingestion_meta.task_runs t
                  JOIN ingestion_meta.fetch_attempts a USING (run_id)
                  WHERE t.cycle_id = p_cycle AND a.outcome = 'started') THEN
        RAISE EXCEPTION 'Cycle has unresolved dispatch or persistence evidence';
    END IF;
    UPDATE carbon_private.policy SET active_cycle = NULL, active_pid = NULL, active_login = NULL, anchor = NULL;
END $$;

CREATE VIEW ingestion_meta.carbon_operation_audit AS
SELECT o.run_id,o.operation,o.observation_order,o.endpoint,o.requested_start,o.requested_end,
       o.status,o.reason,o.accepted_attempt,o.collected_at,a.response_sha256,a.call_at,a.receipt_at,
       o.coverage,o.inserted_rows,o.updated_rows,o.snapshot_inserts
FROM carbon_private.operations o
LEFT JOIN ingestion_meta.fetch_attempts a
ON (a.run_id,a.operation,a.attempt) = (o.run_id,o.operation,o.accepted_attempt);

CREATE VIEW ingestion_meta.carbon_field_freshness AS
SELECT
    max(collected_at) FILTER (WHERE operation = 1 AND (coverage->>'forecast_non_null')::integer > 0)
        AS last_forecast_observation,
    max(collected_at) FILTER (WHERE (coverage->>'accepted_actual')::integer > 0)
        AS last_actual_observation,
    max(collected_at) FILTER (WHERE operation = 2 AND (coverage->>'accepted_actual')::integer > 0)
        AS last_historical_actual_observation,
    (SELECT max(changed_at) FROM carbon_private.actual_state) AS last_actual_change
FROM carbon_private.operations
WHERE status IN ('success','partial');

REVOKE ALL ON SCHEMA carbon_private FROM PUBLIC, gb_collector, gb_analytics_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA carbon_private FROM PUBLIC, gb_collector, gb_analytics_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA carbon_private FROM PUBLIC, gb_collector, gb_analytics_reader;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA carbon_private FROM PUBLIC, gb_collector, gb_analytics_reader;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER ON public.carbon_intensity, public.carbon_forecast_snapshots
FROM PUBLIC, gb_collector, gb_analytics_reader;
REVOKE USAGE, UPDATE ON public.carbon_intensity_intensity_id_seq, public.carbon_forecast_snapshots_snapshot_id_seq
FROM PUBLIC, gb_collector, gb_analytics_reader;

GRANT USAGE ON SCHEMA ingestion_meta, public TO gb_carbon_writer;
GRANT SELECT ON public.data_sources TO gb_carbon_writer;
GRANT SELECT,INSERT,UPDATE ON public.ingestion_runs, public.carbon_intensity,
    ingestion_meta.task_runs, ingestion_meta.fetch_attempts TO gb_carbon_writer;
GRANT SELECT,INSERT ON public.carbon_forecast_snapshots, ingestion_meta.pipeline_cycles,
    ingestion_meta.quarantine, ingestion_meta.task_outcomes TO gb_carbon_writer;
GRANT USAGE ON SEQUENCE public.ingestion_runs_run_id_seq, public.carbon_intensity_intensity_id_seq,
    public.carbon_forecast_snapshots_snapshot_id_seq, ingestion_meta.quarantine_rejection_id_seq TO gb_carbon_writer;
GRANT SELECT ON ingestion_meta.carbon_operation_audit, ingestion_meta.carbon_field_freshness TO gb_analytics_reader;

-- Transfer only this migration's explicit interface. CREATE is needed for the
-- transfer and is revoked before the transaction commits.
GRANT CREATE ON SCHEMA ingestion_meta TO gb_carbon_writer;
DO $$
DECLARE signature regprocedure;
BEGIN
    FOR signature IN SELECT unnest(ARRAY[
      'ingestion_meta.carbon_ready(uuid)',
      'ingestion_meta.carbon_begin_cycle(uuid,uuid)',
      'ingestion_meta.carbon_open_history(bigint)',
      'ingestion_meta.carbon_attempt(bigint,smallint,smallint,text,integer,text,double precision,timestamptz,timestamptz,text)',
      'ingestion_meta.carbon_quarantine(bigint,smallint,smallint,jsonb,jsonb,boolean)',
      'ingestion_meta.carbon_apply(bigint,smallint,smallint,timestamptz,integer,jsonb)',
      'ingestion_meta.carbon_fail(bigint,smallint,text)',
      'ingestion_meta.carbon_readback(bigint,smallint,smallint,timestamptz,integer,jsonb)',
      'ingestion_meta.carbon_finish(bigint)',
      'ingestion_meta.carbon_close_cycle(uuid)'
    ]::regprocedure[]) LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',signature);
        EXECUTE format('ALTER FUNCTION %s OWNER TO gb_carbon_writer',signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO gb_collector',signature);
    END LOOP;
END $$;
ALTER FUNCTION carbon_private.guard_metadata() OWNER TO gb_carbon_writer;
ALTER FUNCTION carbon_private.check_session(uuid) OWNER TO gb_carbon_writer;
ALTER FUNCTION carbon_private.open_operation(bigint,smallint) OWNER TO gb_carbon_writer;
ALTER FUNCTION carbon_private.lock_operation(bigint,smallint) OWNER TO gb_carbon_writer;
ALTER FUNCTION carbon_private.rows(jsonb) OWNER TO gb_carbon_writer;
ALTER FUNCTION carbon_private.valid_excerpt(jsonb,integer) OWNER TO gb_carbon_writer;
REVOKE CREATE ON SCHEMA ingestion_meta FROM gb_carbon_writer;
COMMIT;
