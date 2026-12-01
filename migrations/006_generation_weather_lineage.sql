-- Executed Generation and Weather lineage. Carbon remains on Migration 005.
BEGIN;

DO $$
DECLARE writer oid;
BEGIN
    SELECT oid INTO writer FROM pg_roles WHERE rolname='gb_dataset_lineage_writer';
    IF writer IS NULL THEN
        CREATE ROLE gb_dataset_lineage_writer NOLOGIN;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE oid=writer AND
                  (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication))
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE roleid=writer OR member=writer) THEN
        RAISE EXCEPTION 'Existing dataset lineage writer role is outside the approved privilege boundary';
    END IF;
END
$$;
CREATE SCHEMA dataset_lineage_private;
REVOKE ALL ON SCHEMA dataset_lineage_private FROM PUBLIC,gb_collector,gb_analytics_reader;
GRANT USAGE ON SCHEMA dataset_lineage_private,carbon_private,ingestion_meta,public TO gb_dataset_lineage_writer;
GRANT SELECT ON carbon_private.policy TO gb_dataset_lineage_writer;
GRANT EXECUTE ON FUNCTION carbon_private.check_session(uuid) TO gb_dataset_lineage_writer;

ALTER TABLE ingestion_meta.fetch_attempts
    ADD COLUMN weather_location_id smallint REFERENCES public.locations(location_id);

CREATE TABLE dataset_lineage_private.receipts (
    run_id bigint NOT NULL,
    operation smallint NOT NULL,
    attempt smallint NOT NULL,
    document jsonb NOT NULL,
    receipt_sha256 text NOT NULL CHECK (receipt_sha256 ~ '^[a-f0-9]{64}$'),
    PRIMARY KEY (run_id,operation),
    UNIQUE (run_id,operation,attempt),
    FOREIGN KEY (run_id,operation,attempt) REFERENCES ingestion_meta.fetch_attempts(run_id,operation,attempt),
    CHECK (receipt_sha256 = encode(sha256(convert_to(document::text,'UTF8')),'hex')),
    CHECK (((document->'binding'->>'run_id') = run_id::text
        AND (document->'binding'->>'operation') = operation::text
        AND (document->'binding'->>'attempt') = attempt::text
        AND document->>'status' IN ('success','partial')) IS TRUE)
);

CREATE TABLE dataset_lineage_private.origins (
    dataset text NOT NULL CHECK (dataset IN ('generation','weather')),
    fact_id bigint NOT NULL,
    field text NOT NULL,
    run_id bigint NOT NULL,
    operation smallint NOT NULL,
    attempt smallint NOT NULL,
    PRIMARY KEY (dataset,fact_id,field),
    FOREIGN KEY (run_id,operation,attempt)
        REFERENCES dataset_lineage_private.receipts(run_id,operation,attempt),
    CHECK ((dataset='generation' AND field='percentage') OR
        (dataset='weather' AND field IN ('wind_speed_80m','wind_direction_80m','wind_speed_180m',
                                        'wind_direction_180m','sunshine_duration_seconds')))
);

CREATE FUNCTION dataset_lineage_private.reject_receipt_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog,pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'Dataset lineage receipt is immutable' USING ERRCODE='42501';
END
$$;
CREATE TRIGGER immutable_dataset_lineage_receipt BEFORE UPDATE OR DELETE
ON dataset_lineage_private.receipts FOR EACH ROW
EXECUTE FUNCTION dataset_lineage_private.reject_receipt_change();

-- Accepted upgrade rows receive no backfilled attribution. A privileged replacement
-- outside the writer clears pointers on the exact fields whose stored values changed.
CREATE FUNCTION dataset_lineage_private.invalidate_external_origins() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    old_image jsonb;
    new_image jsonb;
    key_name text := CASE WHEN TG_ARGV[0]='generation' THEN 'generation_id' ELSE 'weather_id' END;
    key_id bigint;
    natural_key_changes boolean;
BEGIN
    IF TG_OP='TRUNCATE' THEN
        DELETE FROM dataset_lineage_private.origins WHERE dataset=TG_ARGV[0];
        RETURN NULL;
    END IF;
    old_image := to_jsonb(OLD);
    new_image := CASE WHEN TG_OP='UPDATE' THEN to_jsonb(NEW) END;
    key_id := (old_image->>key_name)::bigint;
    -- The authoritative writer updates or clears pointers itself. Its definer
    -- is visible through the outer trigger argument check below.
    natural_key_changes := TG_OP='DELETE' OR
        (old_image - ARRAY['percentage','wind_speed_80m','wind_direction_80m','wind_speed_180m',
                            'wind_direction_180m','sunshine_duration_seconds','last_collected_at'])
        IS DISTINCT FROM
        (new_image - ARRAY['percentage','wind_speed_80m','wind_direction_80m','wind_speed_180m',
                            'wind_direction_180m','sunshine_duration_seconds','last_collected_at']);
    DELETE FROM dataset_lineage_private.origins o
    WHERE o.dataset=TG_ARGV[0] AND o.fact_id=key_id
      AND (natural_key_changes OR (old_image->o.field) IS DISTINCT FROM (new_image->o.field));
    RETURN NULL;
END
$$;
CREATE TRIGGER generation_external_lineage_change AFTER UPDATE OR DELETE ON public.generation_mix
FOR EACH ROW WHEN (current_user <> 'gb_dataset_lineage_writer')
EXECUTE FUNCTION dataset_lineage_private.invalidate_external_origins('generation');
CREATE TRIGGER weather_external_lineage_change AFTER UPDATE OR DELETE ON public.weather_hourly
FOR EACH ROW WHEN (current_user <> 'gb_dataset_lineage_writer')
EXECUTE FUNCTION dataset_lineage_private.invalidate_external_origins('weather');
CREATE TRIGGER generation_truncate_origins AFTER TRUNCATE ON public.generation_mix
FOR EACH STATEMENT EXECUTE FUNCTION dataset_lineage_private.invalidate_external_origins('generation');
CREATE TRIGGER weather_truncate_origins AFTER TRUNCATE ON public.weather_hourly
FOR EACH STATEMENT EXECUTE FUNCTION dataset_lineage_private.invalidate_external_origins('weather');

CREATE FUNCTION dataset_lineage_private.guard_sealed_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM dataset_lineage_private.receipts WHERE run_id=OLD.run_id) THEN
        RAISE EXCEPTION 'Dataset terminal metadata has sealed receipts' USING ERRCODE='42501';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF NEW.run_id IS DISTINCT FROM OLD.run_id AND EXISTS
                (SELECT 1 FROM dataset_lineage_private.receipts WHERE run_id=NEW.run_id) THEN
            RAISE EXCEPTION 'Cannot assign metadata to a sealed dataset run' USING ERRCODE='42501';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END
$$;
CREATE TRIGGER dataset_guard_ingestion_run BEFORE UPDATE OR DELETE ON public.ingestion_runs
FOR EACH ROW WHEN (current_user <> 'gb_carbon_writer')
EXECUTE FUNCTION dataset_lineage_private.guard_sealed_run();
CREATE TRIGGER dataset_guard_task_run BEFORE UPDATE OR DELETE ON ingestion_meta.task_runs
FOR EACH ROW WHEN (current_user <> 'gb_carbon_writer')
EXECUTE FUNCTION dataset_lineage_private.guard_sealed_run();
CREATE TRIGGER dataset_guard_outcome BEFORE UPDATE OR DELETE ON ingestion_meta.task_outcomes
FOR EACH ROW WHEN (current_user <> 'gb_carbon_writer')
EXECUTE FUNCTION dataset_lineage_private.guard_sealed_run();

CREATE FUNCTION ingestion_meta.dataset_lineage_attempt(p_run bigint,p_op smallint,p_try smallint,
    p_location smallint,p_outcome text,p_http integer,p_reason text,p_delay double precision,
    p_call timestamptz,p_receipt timestamptz,p_digest text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    task ingestion_meta.task_runs;
    a ingestion_meta.fetch_attempts;
    server_now timestamptz := clock_timestamp();
    last_operation smallint;
BEGIN
    SELECT t.* INTO STRICT task FROM ingestion_meta.task_runs t
    JOIN public.ingestion_runs r USING(run_id)
    WHERE t.run_id=p_run AND t.dataset IN ('generation','weather') AND r.status='running';
    PERFORM carbon_private.check_session(task.cycle_id);
    IF p_op IS NULL OR p_try IS NULL OR p_op NOT BETWEEN 1 AND 3 OR p_try NOT IN (1,2) OR p_outcome IS NULL
       OR (task.dataset='generation' AND (p_op<>1 OR p_location IS NOT NULL))
       OR (task.dataset='weather' AND NOT EXISTS (SELECT 1 FROM public.locations
            WHERE location_id=p_location AND city IN ('London','Manchester','Edinburgh'))) THEN
        RAISE EXCEPTION 'Unexpected dataset attempt identity';
    END IF;
    IF p_outcome='started' THEN
        IF p_try=2 THEN
            IF NOT EXISTS (SELECT 1 FROM ingestion_meta.fetch_attempts
                WHERE run_id=p_run AND operation=p_op AND attempt=1 AND outcome='retry'
                  AND weather_location_id IS NOT DISTINCT FROM p_location) THEN
                RAISE EXCEPTION 'Dataset retry has no matching prior attempt';
            END IF;
        ELSE
            SELECT coalesce(max(operation),0) INTO last_operation FROM ingestion_meta.fetch_attempts WHERE run_id=p_run;
            IF p_op<>last_operation+1 OR (last_operation>0 AND NOT EXISTS
                    (SELECT 1 FROM ingestion_meta.fetch_attempts WHERE run_id=p_run
                     AND operation=last_operation AND outcome='received'))
               OR (p_location IS NOT NULL AND EXISTS (SELECT 1 FROM ingestion_meta.fetch_attempts
                   WHERE run_id=p_run AND weather_location_id=p_location)) THEN
                RAISE EXCEPTION 'Unexpected dataset operation sequence or repeated Weather site';
            END IF;
        END IF;
        INSERT INTO ingestion_meta.fetch_attempts(run_id,operation,attempt,provider,weather_location_id)
        VALUES (p_run,p_op,p_try,CASE WHEN task.dataset='generation' THEN 'NESO' ELSE 'Open-Meteo' END,p_location);
        RETURN;
    END IF;
    SELECT * INTO STRICT a FROM ingestion_meta.fetch_attempts
    WHERE run_id=p_run AND operation=p_op AND attempt=p_try FOR UPDATE;
    IF a.weather_location_id IS DISTINCT FROM p_location THEN
        RAISE EXCEPTION 'Dataset attempt site changed';
    END IF;
    IF a.outcome='retry' AND p_outcome='deferred' THEN
        UPDATE ingestion_meta.fetch_attempts SET outcome='deferred',finished_at=server_now
        WHERE run_id=p_run AND operation=p_op AND attempt=p_try;
        RETURN;
    END IF;
    IF a.outcome<>'started' OR p_outcome NOT IN ('received','retry','deferred','exhausted','permanent','budget_exceeded') THEN
        RAISE EXCEPTION 'Invalid dataset attempt transition';
    END IF;
    IF p_outcome='received' AND (p_http IS NULL OR p_http NOT BETWEEN 200 AND 299
       OR p_call IS NULL OR p_receipt IS NULL OR NOT isfinite(p_call) OR NOT isfinite(p_receipt)
       OR p_call<a.started_at OR p_receipt<p_call OR p_receipt>server_now
       OR p_digest IS NULL OR p_digest !~ '^[a-f0-9]{64}$') THEN
        RAISE EXCEPTION 'Dataset receipt clock or digest is untrusted';
    END IF;
    UPDATE ingestion_meta.fetch_attempts SET finished_at=server_now,outcome=p_outcome,
        http_status=p_http,reason=p_reason,delay_seconds=p_delay,
        call_at=p_call,receipt_at=p_receipt,response_sha256=p_digest
    WHERE run_id=p_run AND operation=p_op AND attempt=p_try;
END
$$;

-- One authoritative write path. Existing target-scale write predicates are retained.
CREATE FUNCTION ingestion_meta.dataset_lineage_apply(
    p_dataset text,p_run bigint,p_batches jsonb,p_meta jsonb
) RETURNS TABLE(inserted integer,updated integer,seals jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET timezone='UTC' AS $$
DECLARE
    task ingestion_meta.task_runs;
    a ingestion_meta.fetch_attempts;
    policy carbon_private.policy;
    source_key smallint;
    batch jsonb;
    item jsonb;
    site smallint;
    op smallint;
    try_no smallint;
    key_doc jsonb;
    key_start timestamptz;
    key_end timestamptz;
    dimension_id smallint;
    fact_key bigint;
    seen bigint[] := '{}';
    seen_ops smallint[] := '{}';
    added integer := 0;
    changed integer := 0;
    accepted integer := 0;
    before_doc jsonb;
    after_doc jsonb;
    effects jsonb;
    fields jsonb;
    rows_doc jsonb;
    documents jsonb := '[]';
    seal_results jsonb := '[]';
    origin_before jsonb;
    origin_after jsonb;
    supporting jsonb;
    ref jsonb;
    decision text;
    outcome text;
    field_name text;
    field_names text[];
    seal text;
    best_receipt timestamptz;
    observed timestamptz;
    status text;
    batch_digest text := encode(sha256(convert_to(p_batches::text,'UTF8')),'hex');
BEGIN
    IF p_dataset IS NULL OR p_dataset NOT IN ('generation','weather') OR
       jsonb_typeof(p_batches) IS DISTINCT FROM 'array' OR jsonb_array_length(p_batches)=0 THEN
        RAISE EXCEPTION 'Invalid dataset lineage write input';
    END IF;
    SELECT source_id INTO STRICT source_key FROM public.data_sources
    WHERE source_name=CASE WHEN p_dataset='generation' THEN 'carbon_intensity' ELSE 'open_meteo' END;
    IF p_run IS NULL THEN
        IF p_meta IS NOT NULL OR NOT pg_try_advisory_xact_lock(742153,1) OR
           EXISTS (SELECT 1 FROM carbon_private.policy WHERE active_cycle IS NOT NULL) THEN
            RAISE EXCEPTION 'Unmanaged dataset write conflicts with an active cycle or claims lineage';
        END IF;
    ELSE
        SELECT t.* INTO STRICT task FROM ingestion_meta.task_runs t JOIN public.ingestion_runs r USING(run_id)
        WHERE t.run_id=p_run AND t.dataset=p_dataset AND t.task_key=p_dataset AND r.source_id=source_key
          AND r.status='running' FOR UPDATE OF t,r;
        policy := carbon_private.check_session(task.cycle_id);
        IF jsonb_typeof(p_meta) IS DISTINCT FROM 'object' OR
           jsonb_typeof(p_meta->'partial') IS DISTINCT FROM 'boolean' OR
           p_meta->>'observed_at' IS NULL OR jsonb_array_length(p_batches) <>
                (CASE WHEN p_dataset='generation' THEN 1 ELSE 3 END) OR
           jsonb_array_length(p_batches) <> (SELECT count(*) FROM ingestion_meta.fetch_attempts fa
                WHERE fa.run_id=p_run AND fa.outcome='received') THEN
            RAISE EXCEPTION 'Managed dataset observations do not match the successful attempts';
        END IF;
        status := CASE WHEN (p_meta->>'partial')::boolean THEN 'partial' ELSE 'success' END;
    END IF;
    field_names := CASE WHEN p_dataset='generation' THEN ARRAY['percentage'] ELSE
        ARRAY['wind_speed_80m','wind_direction_80m','wind_speed_180m','wind_direction_180m','sunshine_duration_seconds'] END;

    FOR batch IN SELECT value FROM jsonb_array_elements(p_batches) LOOP
        site := (batch->>'location_id')::smallint;
        op := (batch->>'operation')::smallint;
        try_no := (batch->>'attempt')::smallint;
        IF (p_dataset='generation' AND site IS NOT NULL) OR (p_dataset='weather' AND site IS NULL)
           OR jsonb_typeof(batch->'rows') IS DISTINCT FROM 'array'
           OR jsonb_array_length(batch->'rows')=0 THEN
            RAISE EXCEPTION 'Invalid dataset batch dimensions';
        END IF;
        IF p_run IS NOT NULL THEN
            IF op IS NULL OR op=ANY(seen_ops) THEN RAISE EXCEPTION 'Repeated or missing operation'; END IF;
            seen_ops := array_append(seen_ops,op);
            SELECT fa.* INTO STRICT a FROM ingestion_meta.fetch_attempts fa
            WHERE fa.run_id=p_run AND fa.operation=op AND fa.attempt=try_no AND fa.outcome='received'
              AND fa.weather_location_id IS NOT DISTINCT FROM site AND fa.response_sha256 IS NOT NULL;
            IF p_dataset='weather' AND NOT EXISTS (
                SELECT 1 FROM public.locations l WHERE l.location_id=site
                  AND l.city=batch->'site_provenance'->>'city'
                  AND l.latitude::double precision=(batch->'site_provenance'->'requested'->>'latitude')::double precision
                  AND l.longitude::double precision=(batch->'site_provenance'->'requested'->>'longitude')::double precision
            ) THEN
                RAISE EXCEPTION 'Weather provenance does not match the winning attempt site';
            END IF;
            best_receipt := greatest(a.receipt_at,best_receipt);
            ref := jsonb_build_object('run_id',p_run,'operation',op,'attempt',try_no);
        ELSIF op IS NOT NULL OR try_no IS NOT NULL THEN
            RAISE EXCEPTION 'Unmanaged dataset write cannot claim an attempt';
        END IF;
        effects := '[]';
        FOR item IN SELECT value FROM jsonb_array_elements(batch->'rows') LOOP
            before_doc := NULL;
            after_doc := NULL;
            IF p_dataset='generation' THEN
                key_start := (item->>'period_start')::timestamptz;
                key_end := (item->>'period_end')::timestamptz;
                dimension_id := (item->>'fuel_id')::smallint;
                IF p_run IS NOT NULL AND (task.requested_start IS NULL OR task.requested_end IS NULL OR
                   key_start<task.requested_start OR key_end>task.requested_end) THEN
                    RAISE EXCEPTION 'Generation write is outside its recorded request';
                END IF;
                key_doc := jsonb_build_object('source_id',source_key,'fuel_id',dimension_id,
                                              'period_start',key_start,'period_end',key_end);
                INSERT INTO public.generation_mix AS g(source_id,fuel_id,period_start,period_end,percentage)
                VALUES (source_key,dimension_id,key_start,key_end,(item->>'percentage')::numeric)
                ON CONFLICT ON CONSTRAINT generation_unique DO UPDATE SET
                    percentage=excluded.percentage,last_collected_at=now()
                WHERE g.percentage IS DISTINCT FROM excluded.percentage
                RETURNING CASE WHEN OLD.generation_id IS NOT NULL THEN to_jsonb(OLD) END,to_jsonb(NEW)
                    INTO before_doc,after_doc;
                IF NOT FOUND THEN
                    SELECT to_jsonb(g) INTO STRICT after_doc FROM public.generation_mix g
                    WHERE g.source_id=source_key AND g.fuel_id=dimension_id AND
                          g.period_start=key_start AND g.period_end=key_end FOR UPDATE;
                    before_doc := after_doc;
                    outcome := 'NO_OP';
                ELSE
                    outcome := CASE WHEN before_doc IS NULL THEN 'INSERT' ELSE 'UPDATE' END;
                END IF;
                fact_key := (after_doc->>'generation_id')::bigint;
            ELSE
                key_start := (item->>'valid_at')::timestamptz;
                key_doc := jsonb_build_object('source_id',source_key,'location_id',site,'valid_at',key_start);
                INSERT INTO public.weather_hourly AS w(source_id,location_id,valid_at,
                    wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration_seconds)
                VALUES (source_key,site,key_start,(item->>'wind_speed_80m')::numeric,
                    (item->>'wind_direction_80m')::numeric,(item->>'wind_speed_180m')::numeric,
                    (item->>'wind_direction_180m')::numeric,(item->>'sunshine_duration_seconds')::numeric)
                ON CONFLICT ON CONSTRAINT weather_unique DO UPDATE SET
                    wind_speed_80m=coalesce(excluded.wind_speed_80m,w.wind_speed_80m),
                    wind_direction_80m=coalesce(excluded.wind_direction_80m,w.wind_direction_80m),
                    wind_speed_180m=coalesce(excluded.wind_speed_180m,w.wind_speed_180m),
                    wind_direction_180m=coalesce(excluded.wind_direction_180m,w.wind_direction_180m),
                    sunshine_duration_seconds=coalesce(excluded.sunshine_duration_seconds,w.sunshine_duration_seconds),
                    last_collected_at=now()
                WHERE (w.wind_speed_80m,w.wind_direction_80m,w.wind_speed_180m,w.wind_direction_180m,w.sunshine_duration_seconds)
                    IS DISTINCT FROM (coalesce(excluded.wind_speed_80m,w.wind_speed_80m),
                    coalesce(excluded.wind_direction_80m,w.wind_direction_80m),
                    coalesce(excluded.wind_speed_180m,w.wind_speed_180m),
                    coalesce(excluded.wind_direction_180m,w.wind_direction_180m),
                    coalesce(excluded.sunshine_duration_seconds,w.sunshine_duration_seconds))
                RETURNING CASE WHEN OLD.weather_id IS NOT NULL THEN to_jsonb(OLD) END,to_jsonb(NEW)
                    INTO before_doc,after_doc;
                IF NOT FOUND THEN
                    SELECT to_jsonb(w) INTO STRICT after_doc FROM public.weather_hourly w
                    WHERE w.source_id=source_key AND w.location_id=site AND w.valid_at=key_start FOR UPDATE;
                    before_doc := after_doc;
                    outcome := 'NO_OP';
                ELSE
                    outcome := CASE WHEN before_doc IS NULL THEN 'INSERT' ELSE 'UPDATE' END;
                END IF;
                fact_key := (after_doc->>'weather_id')::bigint;
            END IF;
            IF fact_key=ANY(seen) THEN RAISE EXCEPTION 'Duplicate normalized dataset fact'; END IF;
            seen := array_append(seen,fact_key);
            added := added + (outcome='INSERT')::integer;
            changed := changed + (outcome='UPDATE')::integer;
            accepted := accepted + 1;

            fields := '[]';
            FOREACH field_name IN ARRAY field_names LOOP
                IF NOT (item ? field_name) THEN RAISE EXCEPTION 'Missing normalized dataset field'; END IF;
                IF p_run IS NULL THEN
                    IF outcome='UPDATE' AND before_doc->field_name IS DISTINCT FROM after_doc->field_name THEN
                        DELETE FROM dataset_lineage_private.origins
                        WHERE dataset=p_dataset AND fact_id=fact_key AND field=field_name;
                    END IF;
                    CONTINUE;
                END IF;
                IF (item->'paths'->>field_name) IS NULL THEN RAISE EXCEPTION 'Missing dataset source field path'; END IF;
                SELECT jsonb_build_object('run_id',o.run_id,'operation',o.operation,'attempt',o.attempt)
                INTO origin_before FROM dataset_lineage_private.origins o
                WHERE o.dataset=p_dataset AND o.fact_id=fact_key AND o.field=field_name;
                decision := CASE
                    WHEN item->>field_name IS NULL THEN 'RETAINED'
                    WHEN outcome='INSERT' THEN 'ASSIGNED_ON_INSERT'
                    WHEN before_doc->field_name IS DISTINCT FROM after_doc->field_name THEN 'EFFECTIVE_CHANGE'
                    ELSE 'EQUAL_OBSERVED' END;
                supporting := CASE WHEN decision='RETAINED' THEN NULL ELSE ref END;
                origin_after := CASE WHEN decision IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE')
                                     THEN ref ELSE origin_before END;
                fields := fields || jsonb_build_array(jsonb_build_object('field',field_name,
                    'source_path',item->'paths'->>field_name,'decision',decision,'origin_before',origin_before,
                    'origin_after',origin_after,'supporting_observation',supporting));
            END LOOP;
            IF p_run IS NOT NULL THEN
                effects := effects || jsonb_build_array(jsonb_build_object('key',key_doc,'fact_id',fact_key,
                    'outcome',outcome,'old',before_doc,'new',after_doc,'fields',fields));
            END IF;
        END LOOP;
        IF p_run IS NOT NULL THEN
            documents := documents || jsonb_build_array(jsonb_build_object('version',1,'status',status,
                'binding',jsonb_build_object('run_id',p_run,'operation',op,'attempt',try_no,'dataset',p_dataset,
                    'cycle_id',task.cycle_id,'deployment_id',policy.deployment_id,'location_id',site,
                    'source_id',source_key,'response_sha256',a.response_sha256,'batch_sha256',batch_digest,
                    'received_at',a.receipt_at,'site_provenance',batch->'site_provenance',
                    'observation_sha256',encode(sha256(convert_to(batch::text,'UTF8')),'hex')),
                'records',effects));
        END IF;
    END LOOP;

    IF p_run IS NOT NULL THEN
        observed := (p_meta->>'observed_at')::timestamptz;
        IF observed IS NULL OR NOT isfinite(observed) OR observed<best_receipt OR observed>clock_timestamp() THEN
            RAISE EXCEPTION 'Dataset terminal observation clock is untrusted';
        END IF;
        UPDATE ingestion_meta.task_runs SET endpoint=p_meta->>'endpoint',observed_at=observed,
            returned_coverage=p_meta->'coverage',provenance=p_meta->'provenance',accepted_count=accepted,
            unchanged_rows=accepted-added-changed,quarantine_failed=false
        WHERE run_id=p_run;
        UPDATE public.ingestion_runs AS ir SET status='success',finished_at=clock_timestamp(),
            inserted_rows=added,updated_rows=changed,error_message=NULL
        WHERE ir.run_id=p_run AND ir.status='running';
        IF NOT FOUND THEN RAISE EXCEPTION 'Dataset terminal ingestion run is missing'; END IF;
        INSERT INTO ingestion_meta.task_outcomes(cycle_id,task_key,run_id,outcome,prerequisite)
        VALUES (task.cycle_id,p_dataset,p_run,status,
                CASE WHEN p_dataset='generation' THEN 'carbon' ELSE 'generation' END);
        FOR rows_doc IN SELECT value FROM jsonb_array_elements(documents) LOOP
            op := (rows_doc->'binding'->>'operation')::smallint;
            try_no := (rows_doc->'binding'->>'attempt')::smallint;
            seal := encode(sha256(convert_to(rows_doc::text,'UTF8')),'hex');
            INSERT INTO dataset_lineage_private.receipts(run_id,operation,attempt,document,receipt_sha256)
            VALUES (p_run,op,try_no,rows_doc,seal);
            seal_results := seal_results || jsonb_build_array(jsonb_build_object('operation',op,'attempt',try_no,'receipt_sha256',seal));
            INSERT INTO dataset_lineage_private.origins(dataset,fact_id,field,run_id,operation,attempt)
            SELECT p_dataset,(r->>'fact_id')::bigint,f->>'field',p_run,op,try_no
            FROM jsonb_array_elements(rows_doc->'records') AS rows(r)
            CROSS JOIN LATERAL jsonb_array_elements(r->'fields') AS effects(f)
            WHERE f->>'decision' IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE')
            ON CONFLICT (dataset,fact_id,field) DO UPDATE SET
                run_id=excluded.run_id,operation=excluded.operation,attempt=excluded.attempt;
        END LOOP;
    END IF;
    RETURN QUERY SELECT added,changed,seal_results;
END
$$;

CREATE FUNCTION ingestion_meta.dataset_lineage_readback(p_run bigint,p_batches jsonb) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT jsonb_agg(jsonb_build_object('operation',r.operation,'attempt',r.attempt,
                                      'receipt_sha256',r.receipt_sha256) ORDER BY b.ordinal)
    FROM dataset_lineage_private.receipts r
    JOIN ingestion_meta.task_runs t USING(run_id)
    JOIN ingestion_meta.task_outcomes o USING(run_id)
    JOIN ingestion_meta.fetch_attempts a USING(run_id,operation,attempt)
    CROSS JOIN carbon_private.policy p
    JOIN jsonb_array_elements(p_batches) WITH ORDINALITY AS b(batch,ordinal)
      ON r.operation=(b.batch->>'operation')::smallint AND r.attempt=(b.batch->>'attempt')::smallint
    WHERE r.run_id=p_run AND p.active_cycle=t.cycle_id AND p.active_login=session_user
      AND o.outcome=(r.document->>'status') AND a.outcome='received'
      AND a.response_sha256=r.document->'binding'->>'response_sha256'
      AND r.document->'binding'->>'batch_sha256'=encode(sha256(convert_to(p_batches::text,'UTF8')),'hex')
    HAVING count(*)=jsonb_array_length(p_batches)
$$;

-- Raw row identity and source column are explicit join keys for serving.
-- A Forecast Snapshot joins only to its INSERTED event, never to a replay.
CREATE VIEW ingestion_meta.serving_input_origins AS
    SELECT CASE o.dataset WHEN 'generation' THEN 'generation_mix' ELSE 'weather_hourly' END AS input_relation,
           o.fact_id AS input_id,o.field AS input_field,
           o.run_id,o.operation,o.attempt,r.receipt_sha256,
           (SELECT d->>'source_path' FROM jsonb_array_elements(r.document->'records') AS e(row_doc)
            CROSS JOIN LATERAL jsonb_array_elements(e.row_doc->'fields') AS f(d)
            WHERE (e.row_doc->>'fact_id')::bigint=o.fact_id AND d->>'field'=o.field) AS source_path
    FROM dataset_lineage_private.origins o JOIN dataset_lineage_private.receipts r USING(run_id,operation,attempt)
    UNION ALL
    SELECT 'carbon_intensity',o.intensity_id,o.field,o.run_id,o.operation,o.attempt,r.receipt_sha256,
           CASE o.field WHEN 'forecast_value' THEN 'data[].intensity.forecast'
                        WHEN 'actual_value' THEN 'data[].intensity.actual' ELSE 'data[].intensity.index' END
    FROM carbon_private.lineage_origins o JOIN carbon_private.lineage_receipts r USING(run_id,operation,attempt)
    UNION ALL
    SELECT 'carbon_forecast_snapshots',(e->>'snapshot_id')::bigint,'forecast_value',
           r.run_id,r.operation,r.attempt,r.receipt_sha256,'data[].intensity.forecast'
    FROM carbon_private.lineage_receipts r CROSS JOIN LATERAL jsonb_array_elements(r.document->'records') AS item(e)
    WHERE e->>'snapshot_outcome'='INSERTED';

REVOKE INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER ON public.generation_mix,public.weather_hourly FROM gb_collector;
REVOKE USAGE,UPDATE ON public.generation_mix_generation_id_seq,public.weather_hourly_weather_id_seq FROM gb_collector;
REVOKE INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER ON ingestion_meta.fetch_attempts FROM gb_collector;
GRANT SELECT ON public.data_sources,public.fuel_types,public.locations TO gb_dataset_lineage_writer;
GRANT SELECT,INSERT,UPDATE ON public.generation_mix,public.weather_hourly TO gb_dataset_lineage_writer;
GRANT USAGE ON public.generation_mix_generation_id_seq,public.weather_hourly_weather_id_seq TO gb_dataset_lineage_writer;
GRANT SELECT,UPDATE ON public.ingestion_runs,ingestion_meta.task_runs TO gb_dataset_lineage_writer;
GRANT SELECT,INSERT,UPDATE ON ingestion_meta.fetch_attempts TO gb_dataset_lineage_writer;
GRANT SELECT,INSERT ON ingestion_meta.task_outcomes TO gb_dataset_lineage_writer;
GRANT SELECT,INSERT ON dataset_lineage_private.receipts TO gb_dataset_lineage_writer;
GRANT SELECT,INSERT,UPDATE,DELETE ON dataset_lineage_private.origins TO gb_dataset_lineage_writer;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dataset_lineage_private FROM PUBLIC,gb_collector,gb_analytics_reader;
REVOKE ALL ON ingestion_meta.serving_input_origins FROM PUBLIC;
GRANT SELECT ON ingestion_meta.serving_input_origins TO gb_analytics_reader;

GRANT CREATE ON SCHEMA ingestion_meta TO gb_dataset_lineage_writer;
DO $$
DECLARE fn regprocedure;
BEGIN
    FOREACH fn IN ARRAY ARRAY[
        'ingestion_meta.dataset_lineage_attempt(bigint,smallint,smallint,smallint,text,integer,text,double precision,timestamptz,timestamptz,text)',
        'ingestion_meta.dataset_lineage_apply(text,bigint,jsonb,jsonb)',
        'ingestion_meta.dataset_lineage_readback(bigint,jsonb)'
    ]::regprocedure[] LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO gb_dataset_lineage_writer',fn);
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',fn);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO gb_collector',fn);
    END LOOP;
END
$$;
REVOKE CREATE ON SCHEMA ingestion_meta FROM gb_dataset_lineage_writer;
COMMIT;
