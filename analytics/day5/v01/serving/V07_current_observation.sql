SELECT d.dataset, f.last_successful_observation AS last_successful_observation_utc,
       CASE WHEN d.dataset = 'carbon' THEN c.last_actual_observation END AS carbon_actual_observation_utc,
       CASE WHEN d.dataset = 'carbon' THEN c.last_actual_change END AS carbon_actual_change_utc
FROM (VALUES ('carbon'), ('generation'), ('weather')) AS d(dataset)
LEFT JOIN ingestion_meta.dataset_freshness AS f USING (dataset)
CROSS JOIN ingestion_meta.carbon_field_freshness AS c
ORDER BY d.dataset;
