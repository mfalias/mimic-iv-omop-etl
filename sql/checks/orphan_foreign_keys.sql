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

-- THE SUITE MUST EXIT NON-ZERO WHEN IT FAILS, AND WHEN IT CHECKED NOTHING.
-- Both were added 2026-08-06, after the first populated run, because the file
-- as written could not fail:
--
--   1. ORPHANS DID NOT FAIL IT. The query above prints offending rows and
--      returns success. The criterion this suite answers to says "verified by
--      the committed suite EXITING NON-ZERO and naming the offending table and
--      column" — printing is not exiting.
--
--   2. CHECKING ZERO KEYS READ AS A PASS, which is worse. This suite builds its
--      checks from pg_constraint, so in the window it was explicitly designed
--      for -- constraints not yet applied -- it enumerates nothing and reports
--      "0 orphan rows". The first populated run reported
--      "foreign_keys_checked: 0" beside "total_orphan_rows: 0", and only the
--      first number says the second means anything. A guard that cannot
--      distinguish "nothing wrong" from "nothing looked at" is not a guard.
--
-- Point 2 is a limit, not a fix: this file still cannot serve as the pre-flight
-- in the unconstrained window, because the definitions it needs are not in the
-- database yet. Making it parse the committed constraints DDL instead is raised
-- in the project plan, not done here. What is closed is that the vacuous run
-- now fails loudly instead of passing quietly.
DO $$
DECLARE
    checked bigint;
    orphans bigint;
    keys    bigint;
BEGIN
    SELECT count(*), count(*) FILTER (WHERE orphan_rows > 0), coalesce(sum(orphan_rows), 0)
      INTO checked, keys, orphans
      FROM orphan_fk_results;

    IF checked = 0 THEN
        RAISE EXCEPTION
            'CHECKED ZERO FOREIGN KEYS. This suite reads pg_constraint, so it '
            'enumerates nothing until the constraints step has run. A zero-orphan '
            'result here means nothing was examined, not that nothing is wrong. '
            'Apply constraints (make cdm-ddl STEPS=indices,constraints NO_RECREATE=1) '
            'and re-run.';
    END IF;

    IF orphans > 0 THEN
        RAISE EXCEPTION
            'ORPHAN FOREIGN KEYS: % row(s) across % of % key(s) checked. Offending '
            'table, columns and parent are named in the result above.',
            orphans, keys, checked;
    END IF;

    RAISE NOTICE 'OK — % foreign keys checked, 0 orphan rows.', checked;
END $$;
