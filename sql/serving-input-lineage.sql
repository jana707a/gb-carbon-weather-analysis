-- Bind authenticated, ordered output-input IDs emitted by the analytical or
-- serving execution. $1 is a JSON array of {output_key,input_relation,input_id,input_field}.
-- Supply selected snapshot_id for snapshot inputs. Supply the actual contributing
-- fact IDs for aggregates, even when multiple rows contribute to the same key.
WITH inputs AS (
    SELECT ordinal, value->>'output_key' AS output_key,value->>'input_relation' AS input_relation,
           (value->>'input_id')::bigint AS input_id,value->>'input_field' AS input_field
    FROM jsonb_array_elements($1::jsonb) WITH ORDINALITY AS trace(value,ordinal)
)
SELECT i.output_key,i.input_relation,i.input_id,i.input_field,
       o.run_id,o.operation,o.attempt,o.receipt_sha256,o.source_path,
       CASE WHEN o.run_id IS NULL THEN 'UNKNOWN_OR_UNATTRIBUTED' ELSE 'RECORDED_ORIGIN' END AS lineage_status
FROM inputs i LEFT JOIN ingestion_meta.serving_input_origins o
  USING (input_relation,input_id,input_field)
ORDER BY i.ordinal;
