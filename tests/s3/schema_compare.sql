WITH relations AS (
  SELECT c.oid, n.nspname || '.' || c.relname AS name, c.relkind, c.relacl, c.relowner
  FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname IN ('public','ingestion_meta') AND c.relkind IN ('r','S','v')
), records AS (
  SELECT 'relation' AS category,name,jsonb_build_array(relkind,pg_get_userbyid(relowner),relacl) AS attributes
  FROM relations
  UNION ALL SELECT 'column',r.name || '.' || a.attname,
    jsonb_build_array(format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attnum,pg_get_expr(d.adbin,d.adrelid))
  FROM relations r JOIN pg_attribute a ON a.attrelid=r.oid
  LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
  WHERE a.attnum>0 AND NOT a.attisdropped
  UNION ALL SELECT 'constraint',r.name || '.' || c.conname,jsonb_build_array(pg_get_constraintdef(c.oid))
  FROM relations r JOIN pg_constraint c ON c.conrelid=r.oid
  UNION ALL SELECT 'index',r.name || '.' || i.relname,jsonb_build_array(pg_get_indexdef(i.oid))
  FROM relations r JOIN pg_index p ON p.indrelid=r.oid JOIN pg_class i ON i.oid=p.indexrelid
  UNION ALL SELECT 'view',name,jsonb_build_array(pg_get_viewdef(oid)) FROM relations WHERE relkind='v'
  UNION ALL SELECT 'sequence',r.name,jsonb_build_array(s.seqtypid::regtype::text,s.seqstart,s.seqincrement,s.seqmax,s.seqmin,s.seqcache,s.seqcycle)
  FROM relations r JOIN pg_sequence s ON s.seqrelid=r.oid
  UNION ALL SELECT 'schema',nspname,jsonb_build_array(nspacl) FROM pg_namespace WHERE nspname IN ('public','ingestion_meta')
  UNION ALL SELECT 'database','current',jsonb_build_array(datacl) FROM pg_database WHERE datname=current_database()
  UNION ALL SELECT 'role',rolname,jsonb_build_array(rolsuper,rolcreatedb,rolcreaterole,rolcanlogin,rolinherit)
  FROM pg_roles WHERE rolname IN ('gb_collector','gb_analytics_reader')
  UNION ALL SELECT 'declared_mapping',dataset || ':' || version,fields FROM ingestion_meta.mapping_versions
)
SELECT category,name,attributes FROM records ORDER BY category,name;
