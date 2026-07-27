-- Orphan foreign-key suite for the OMOP CDM schema.
--
-- Run:  psql -v ON_ERROR_STOP=1 -f sql/checks/orphan_foreign_keys.sql
--
-- WHAT THIS IS FOR, STATED HONESTLY
-- ---------------------------------
-- While the foreign keys from the pinned OHDSI constraints file are applied,
-- Postgres enforces them, so orphans are impossible by construction and this
-- suite necessarily reports zero. Running it in that state proves the
-- constraints are present, not that the data is sound.
--
-- It earns its keep in the populated build, where the order is deliberately
--   ddl, primary_keys -> load vocabulary -> load CDM -> indices, constraints
-- because a large share of the CDM's foreign keys point at CONCEPT. In that
-- window the constraints are NOT yet applied, and this suite is the pre-flight
-- that names which columns would fail and how many rows are involved — instead
-- of discovering it as a single opaque ALTER TABLE error that names one
-- constraint and stops.
--
-- The checks are generated from pg_constraint rather than hand-written. 176
-- hand-written checks would test the transcription, which is the same reason
-- the CDM DDL itself is not hand-written.
--
-- Composite keys are handled: the join is built column-wise from conkey/confkey
-- in ordinal order. NULL foreign keys are excluded, since a nullable unset
-- reference is not an orphan.

\set ON_ERROR_STOP on
\timing off

DROP TABLE IF EXISTS orphan_fk_results;
CREATE TEMP TABLE orphan_fk_results (
    constraint_name  text,
    child_table      text,
    child_columns    text,
    parent_table     text,
    orphan_rows      bigint
);

DO $$
DECLARE
    fk            record;
    child_cols    text;
    parent_cols   text;
    join_clause   text;
    notnull_claus text;
    statement     text;
    orphans       bigint;
    target_schema text := current_setting('mimic_omop.cdm_schema', true);
BEGIN
    IF target_schema IS NULL OR target_schema = '' THEN
        target_schema := 'cdm';
    END IF;

    FOR fk IN
        SELECT c.conname,
               child.relname   AS child_table,
               parent.relname  AS parent_table,
               c.conkey,
               c.confkey,
               c.conrelid,
               c.confrelid
        FROM pg_constraint c
        JOIN pg_class child      ON child.oid  = c.conrelid
        JOIN pg_class parent     ON parent.oid = c.confrelid
        JOIN pg_namespace n      ON n.oid      = child.relnamespace
        WHERE c.contype = 'f' AND n.nspname = target_schema
        ORDER BY child.relname, c.conname
    LOOP
        SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY k.ord)
          INTO child_cols
          FROM unnest(fk.conkey) WITH ORDINALITY AS k(attnum, ord)
          JOIN pg_attribute a ON a.attrelid = fk.conrelid AND a.attnum = k.attnum;

        SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY k.ord)
          INTO parent_cols
          FROM unnest(fk.confkey) WITH ORDINALITY AS k(attnum, ord)
          JOIN pg_attribute a ON a.attrelid = fk.confrelid AND a.attnum = k.attnum;

        -- Column-wise join and NOT NULL guard, built in matching ordinal order.
        SELECT string_agg(format('p.%I = ch.%I', pa.attname, ca.attname), ' AND ' ORDER BY ck.ord),
               string_agg(format('ch.%I IS NOT NULL', ca.attname), ' AND ' ORDER BY ck.ord)
          INTO join_clause, notnull_claus
          FROM unnest(fk.conkey)  WITH ORDINALITY AS ck(attnum, ord)
          JOIN unnest(fk.confkey) WITH ORDINALITY AS pk(attnum, ord) ON pk.ord = ck.ord
          JOIN pg_attribute ca ON ca.attrelid = fk.conrelid  AND ca.attnum = ck.attnum
          JOIN pg_attribute pa ON pa.attrelid = fk.confrelid AND pa.attnum = pk.attnum;

        statement := format(
            'SELECT count(*) FROM %I.%I ch WHERE %s AND NOT EXISTS '
            '(SELECT 1 FROM %I.%I p WHERE %s)',
            target_schema, fk.child_table, notnull_claus,
            target_schema, fk.parent_table, join_clause
        );

        EXECUTE statement INTO orphans;

        INSERT INTO orphan_fk_results
        VALUES (fk.conname, fk.child_table, child_cols, fk.parent_table, orphans);
    END LOOP;
END $$;

\echo ''
\echo '=== Foreign keys with orphan rows (empty result = zero orphans) ==='
SELECT child_table, child_columns, parent_table, orphan_rows, constraint_name
FROM orphan_fk_results
WHERE orphan_rows > 0
ORDER BY orphan_rows DESC, child_table;

\echo ''
\echo '=== Summary ==='
SELECT count(*)                                        AS foreign_keys_checked,
       count(*) FILTER (WHERE orphan_rows > 0)         AS keys_with_orphans,
       coalesce(sum(orphan_rows), 0)                   AS total_orphan_rows
FROM orphan_fk_results;
