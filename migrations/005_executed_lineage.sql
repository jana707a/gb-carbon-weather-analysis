-- Carbon executed lineage. Migration 004 remains the authority for writer rules.
BEGIN;

CREATE TABLE carbon_private.lineage_receipts (
    run_id bigint NOT NULL,
    operation smallint NOT NULL,
    attempt smallint NOT NULL,
    document jsonb NOT NULL,
    receipt_sha256 text NOT NULL CHECK (receipt_sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (run_id,operation),
    UNIQUE (run_id,operation,attempt),
    FOREIGN KEY (run_id,operation) REFERENCES carbon_private.operations(run_id,operation),
    FOREIGN KEY (run_id,operation,attempt) REFERENCES ingestion_meta.fetch_attempts(run_id,operation,attempt),
    CHECK (receipt_sha256 = encode(sha256(convert_to(document::text,'UTF8')),'hex')),
    CHECK (((document->'binding'->>'run_id') = run_id::text
        AND (document->'binding'->>'operation') = operation::text
        AND (document->'binding'->>'attempt') = attempt::text
        AND (document->>'status') IN ('success','partial')) IS TRUE)
);

CREATE TABLE carbon_private.lineage_origins (
    intensity_id bigint NOT NULL REFERENCES public.carbon_intensity(intensity_id),
    field text NOT NULL CHECK (field IN ('forecast_value','actual_value','intensity_index')),
    run_id bigint NOT NULL,
    operation smallint NOT NULL,
    attempt smallint NOT NULL,
    PRIMARY KEY (intensity_id,field),
    FOREIGN KEY (run_id,operation,attempt) REFERENCES carbon_private.lineage_receipts(run_id,operation,attempt)
);

CREATE FUNCTION carbon_private.reject_lineage_receipt_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'Carbon lineage receipt is immutable' USING ERRCODE = '42501';
END $$;
CREATE TRIGGER immutable_lineage_receipt
BEFORE UPDATE OR DELETE ON carbon_private.lineage_receipts
FOR EACH ROW EXECUTE FUNCTION carbon_private.reject_lineage_receipt_change();

CREATE FUNCTION carbon_private.lineage_fact_image(row_value public.carbon_intensity) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_build_object('intensity_id',(row_value).intensity_id,
        'forecast_value',(row_value).forecast_value,'actual_value',(row_value).actual_value,
        'intensity_index',(row_value).intensity_index,'last_collected_at',(row_value).last_collected_at)
$$;

REVOKE ALL ON TABLE carbon_private.lineage_receipts,carbon_private.lineage_origins
    FROM PUBLIC,gb_collector,gb_analytics_reader;
REVOKE ALL ON FUNCTION carbon_private.reject_lineage_receipt_change(),
    carbon_private.lineage_fact_image(public.carbon_intensity) FROM PUBLIC,gb_collector,gb_analytics_reader;
GRANT SELECT,INSERT ON carbon_private.lineage_receipts TO gb_carbon_writer;
GRANT SELECT,INSERT,UPDATE ON carbon_private.lineage_origins TO gb_carbon_writer;
GRANT EXECUTE ON FUNCTION carbon_private.lineage_fact_image(public.carbon_intensity) TO gb_carbon_writer;

CREATE OR REPLACE FUNCTION ingestion_meta.carbon_apply(p_run bigint, p_op smallint, p_try smallint,
    p_collected timestamptz, p_raw integer, p_rows jsonb)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $$
DECLARE
    op carbon_private.operations;
    digest bytea := sha256(convert_to(p_rows::text,'UTF8'));
    receipt timestamptz;
    response_digest text;
    receipt_document jsonb;
    receipt_reference jsonb;
    records jsonb := '[]'::jsonb;
    business_key jsonb;
    old_image jsonb;
    new_image jsonb;
    fact_outcome text;
    fields jsonb;
    field_name text;
    decision text;
    origin_before jsonb;
    origin_after jsonb;
    supporting_observation jsonb;
    snapshot_key bigint;
    snapshot_outcome text;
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
    SELECT receipt_at,response_sha256 INTO STRICT receipt,response_digest FROM ingestion_meta.fetch_attempts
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
        business_key := jsonb_build_object('source_id',source_key,
            'period_start',row_value.s,'period_end',row_value.e);
        IF fact.intensity_id IS NULL AND p_op = 2 THEN
            skipped_missing := skipped_missing + 1;
            records := records || jsonb_build_array(jsonb_build_object(
                'key',business_key,'intensity_id',NULL,'outcome','SKIP_MISSING',
                'old',NULL,'new',NULL,'fields','[]'::jsonb,
                'snapshot_outcome','NONE','snapshot_id',NULL,
                'snapshot_collected_at',NULL,'snapshot_forecast_value',NULL));
            CONTINUE;
        END IF;
        old_image := CASE WHEN fact.intensity_id IS NOT NULL THEN carbon_private.lineage_fact_image(fact) END;
        fact_outcome := 'NO_OP';
        snapshot_key := NULL;
        snapshot_outcome := 'NONE';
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
            fact_outcome := 'INSERT';
        ELSIF (new_forecast,new_actual,new_index) IS DISTINCT FROM
              (fact.forecast_value,fact.actual_value,fact.intensity_index) THEN
            UPDATE public.carbon_intensity SET forecast_value = new_forecast, actual_value = new_actual,
                intensity_index = new_index, last_collected_at = transaction_timestamp()
            WHERE intensity_id = fact.intensity_id
            RETURNING * INTO STRICT fact;
            updates := updates + 1;
            fact_outcome := 'UPDATE';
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
            ON CONFLICT ON CONSTRAINT forecast_snapshot_unique DO NOTHING
            RETURNING snapshot_id INTO snapshot_key;
            IF FOUND THEN
                snapshots := snapshots + 1;
                snapshot_outcome := 'INSERTED';
            ELSE
                SELECT snapshot_id,forecast_value INTO STRICT snapshot_key,snapshot_value
                FROM public.carbon_forecast_snapshots
                WHERE intensity_id = fact.intensity_id AND collected_at = p_collected;
                IF snapshot_value IS DISTINCT FROM new_forecast THEN
                    RAISE EXCEPTION 'Carbon: conflicting forecast for existing snapshot' USING ERRCODE = 'PCA01';
                END IF;
                snapshot_outcome := 'REPLAYED';
            END IF;
        END IF;

        new_image := carbon_private.lineage_fact_image(fact);
        fields := '[]'::jsonb;
        receipt_reference := jsonb_build_object('run_id',p_run,'operation',p_op,'attempt',p_try);
        FOREACH field_name IN ARRAY ARRAY['forecast_value','actual_value','intensity_index'] LOOP
            SELECT jsonb_build_object('run_id',o.run_id,'operation',o.operation,'attempt',o.attempt)
            INTO origin_before FROM carbon_private.lineage_origins o
            WHERE o.intensity_id = fact.intensity_id AND o.field = field_name;
            IF (p_op = 2 AND field_name IN ('forecast_value','intensity_index'))
               OR (field_name = 'actual_value' AND row_value.a IS NOT NULL AND NOT accept_actual) THEN
                decision := 'EXCLUDED';
            ELSIF (field_name = 'actual_value' AND row_value.a IS NULL)
               OR (field_name = 'intensity_index' AND row_value.i IS NULL) THEN
                decision := 'RETAINED';
            ELSIF fact_outcome = 'INSERT' THEN
                decision := 'ASSIGNED_ON_INSERT';
            ELSIF (old_image->field_name) IS DISTINCT FROM (new_image->field_name) THEN
                decision := 'EFFECTIVE_CHANGE';
            ELSE
                decision := 'EQUAL_OBSERVED';
            END IF;
            origin_after := origin_before;
            supporting_observation := NULL;
            IF decision IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE','EQUAL_OBSERVED') THEN
                supporting_observation := receipt_reference;
            END IF;
            IF decision IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE') THEN
                origin_after := receipt_reference;
            END IF;
            fields := fields || jsonb_build_array(jsonb_build_object('field',field_name,
                'decision',decision,'origin_before',origin_before,'origin_after',origin_after,
                'supporting_observation',supporting_observation));
        END LOOP;
        records := records || jsonb_build_array(jsonb_build_object(
            'key',business_key,'intensity_id',fact.intensity_id,'outcome',fact_outcome,
            'old',old_image,'new',new_image,'fields',fields,'snapshot_outcome',snapshot_outcome,
            'snapshot_id',snapshot_key,
            'snapshot_collected_at',CASE WHEN snapshot_key IS NOT NULL THEN p_collected END,
            'snapshot_forecast_value',CASE WHEN snapshot_key IS NOT NULL THEN fact.forecast_value END));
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
    IF result IN ('success','partial') THEN
        SELECT jsonb_build_object(
            'run_id',p_run,'operation',p_op,'attempt',p_try,'cycle_id',task.cycle_id,
            'deployment_id',policy.deployment_id,
            'mode',CASE WHEN p_op = 1 THEN 'FORWARD' ELSE 'HISTORICAL_ACTUAL' END,
            'collected_at',p_collected,'response_sha256',response_digest,
            'batch_sha256',encode(digest,'hex'))
        INTO STRICT receipt_reference
        FROM ingestion_meta.task_runs task CROSS JOIN carbon_private.policy policy
        WHERE task.run_id = p_run AND task.cycle_id = policy.active_cycle;
        receipt_document := jsonb_build_object('version',1,'binding',receipt_reference,
            'status',result,'records',records);
        INSERT INTO carbon_private.lineage_receipts(run_id,operation,attempt,document,receipt_sha256)
        VALUES (p_run,p_op,p_try,receipt_document,encode(sha256(convert_to(receipt_document::text,'UTF8')),'hex'));
        INSERT INTO carbon_private.lineage_origins(intensity_id,field,run_id,operation,attempt)
        SELECT (r->>'intensity_id')::bigint,f->>'field',p_run,p_op,p_try
        FROM jsonb_array_elements(records) AS rows(r)
        CROSS JOIN LATERAL jsonb_array_elements(r->'fields') AS decisions(f)
        WHERE f->>'decision' IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE')
        ON CONFLICT (intensity_id,field) DO UPDATE SET
            run_id = excluded.run_id,operation = excluded.operation,attempt = excluded.attempt;
    END IF;
    RETURN result;
END $$;

CREATE FUNCTION ingestion_meta.carbon_lineage_readback(p_run bigint,p_op smallint,p_try smallint,
    p_collected timestamptz,p_raw integer,p_rows jsonb)
RETURNS TABLE (status text,receipt_sha256 text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH matched AS (
        SELECT ingestion_meta.carbon_readback(p_run,p_op,p_try,p_collected,p_raw,p_rows) AS status
    )
    SELECT matched.status,r.receipt_sha256
    FROM matched
    LEFT JOIN carbon_private.lineage_receipts r
        ON r.run_id = p_run AND r.operation = p_op AND r.attempt = p_try
    WHERE (matched.status IN ('success','partial') AND r.document->>'status' = matched.status
           AND EXISTS (
               SELECT 1 FROM ingestion_meta.fetch_attempts a
               WHERE a.run_id = p_run AND a.operation = p_op AND a.attempt = p_try
                 AND a.outcome = 'received'
                 AND a.response_sha256 = r.document->'binding'->>'response_sha256'
           ))
       OR (matched.status = 'failed' AND r.receipt_sha256 IS NULL)
$$;

GRANT CREATE ON SCHEMA ingestion_meta TO gb_carbon_writer;
ALTER FUNCTION ingestion_meta.carbon_lineage_readback(bigint,smallint,smallint,timestamptz,integer,jsonb)
    OWNER TO gb_carbon_writer;
REVOKE ALL ON FUNCTION ingestion_meta.carbon_lineage_readback(bigint,smallint,smallint,timestamptz,integer,jsonb)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ingestion_meta.carbon_lineage_readback(bigint,smallint,smallint,timestamptz,integer,jsonb)
    TO gb_collector;
REVOKE CREATE ON SCHEMA ingestion_meta FROM gb_carbon_writer;

COMMIT;
