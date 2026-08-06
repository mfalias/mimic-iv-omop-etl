-- ETL row-level correctness for the loaded CDM.
--
-- Run:  psql -v ON_ERROR_STOP=1 -f sql/checks/etl_row_level.sql
--       (or `make cdm-checks`, which runs every file in sql/checks/)
--
-- WHAT THIS ANSWERS
-- -----------------
-- The 50-code hand-check verified that a source *code* resolves to the right
-- standard concept. It said nothing about whether a source *row* became the
-- right target row. This file is that second question, and it is deliberately
-- assertions rather than samples: the project bars committing or reasoning
-- about raw MIMIC row content, so the evidence has to be SQL a stranger runs
-- against their own build. **No demo row is committed anywhere here. The check
-- is the artefact.**
--
-- EVERY CHECK REPORTS WHETHER IT WAS CAPABLE OF FAILING
-- ----------------------------------------------------
-- This is the design principle, and it exists because most of what this file
-- checks is entailed rather than tested. Three verdicts:
--
--   REAL                      the check could have failed
--   VACUOUS-BY-CONSTRUCTION   the value is derived from the thing it is being
--                             compared against, so it cannot disagree
--   VACUOUS-BY-CONSTRAINT     a database constraint already forbids the failure,
--                             so the query necessarily returns zero
--
-- A vacuous check returning zero is NOT evidence, and the summary refuses to
-- present it as such: it reports how many checks were incapable of failing and
-- names them. Without this, "0 violations across 6 tables" reads as six tables
-- verified when it is one table verified and five tautologies.
--
-- The verdict is COMPUTED PER RUN wherever it can be, not written as a comment.
-- Containment vacuity is derived from `count(*) FILTER (WHERE date <> visit
-- start)`; constraint vacuity is derived from pg_constraint. So if full
-- MIMIC-IV, or a dated source table, ever gives condition_occurrence a date of
-- its own, the verdict flips to REAL on the next run with nobody remembering to
-- update prose. A comment would have rotted silently. Where a verdict genuinely
-- cannot be derived it is marked `declared` in verdict_basis, so the difference
-- is visible rather than glossed.
--
-- WHY diagnoses_icd MAKES FOUR TABLES VACUOUS
-- -------------------------------------------
-- MIMIC-IV's `diagnoses_icd` carries no date column at all — verified, not
-- assumed: zero columns of any date or time type. So every row routed out of it
-- takes its clinical date from the admission, which is also where the visit
-- window comes from. condition_occurrence, observation, procedure_occurrence
-- and measurement therefore have date ≡ visit_start_date in 100% of rows, and
-- "the date falls inside the window" is a statement about arithmetic rather
-- than about the ETL.
--
-- drug_exposure and device_exposure are different: their dates come from
-- `prescriptions.starttime`, which is independent of the admission window. Those
-- two are the only real containment evidence in the build.
--
-- WHAT THIS FILE DELIBERATELY DOES NOT CHECK
-- ------------------------------------------
-- Cardinality accounting and no-silent-drops are the other two clauses of the
-- same criterion, and they are NOT here. Both require the `"Maps to"` join, and
-- a copy of that join in a .sql file would be a mapping path outside the reach
-- of tests/test_mapping_discipline.py, which walks the Python that generates it.
-- The project's rule is that the mapping path is auditable in one place. So both
-- stay enforced at load time by src/mimic_omop/cdm/etl.py, which refuses to
-- commit a load that fails them, with manifests/cdm-load.json as the artefact.
-- Named here rather than silently omitted — see the SCOPE notice printed below.
--
-- Clinical plausibility is out of scope by the criterion's own terms. That is
-- DQD's job. "The ETL moved this row correctly" is not "this row is medically
-- sensible", and a green run here implies nothing about the latter.

\set ON_ERROR_STOP on
\timing off

DROP TABLE IF EXISTS etl_findings;
CREATE TEMP TABLE etl_findings (
    check_name    text,
    subject       text,
    verdict       text,
    verdict_basis text,
    observed      bigint,
    detail        text
);

-- PRE-REGISTERED EXCEPTIONS
-- -------------------------
-- The criterion permits a deliberate exception only if it is "listed
-- individually with its reason, never waived by loosening the predicate".
-- Both halves are load-bearing:
--
--   * The predicate below is NOT loosened. Containment is tested strictly; the
--     violations are counted in full and printed.
--   * "Individually" is read as per-exception, not per-row, because the same
--     criterion forbids committing demo rows and there are 61 of them. Each
--     exception names its mechanism and carries an EXACT count.
--
-- An exact count is what keeps a pre-registration from decaying into a waiver:
-- the suite fails if the number moves in EITHER direction. A fix that removes
-- violations fails just as loudly as a regression that adds them, which forces
-- the record to be updated deliberately rather than drifting.
--
-- These are classed `source-data-property`, NOT `sample-artefact`. The
-- distinction matters and has precedent here: config/dqd-expectations.yaml
-- pre-registers what the 100-patient SAMPLE distorts, and filing these there
-- would predict that the full-data run fixes them. It would not — these are
-- properties of how MIMIC records prescription times, and they will persist at
-- full scale. Same reasoning that created the `vocabulary-not-loaded` class on
-- 2026-07-27 rather than forcing a finding into a category that misdescribes it.
--
-- The counts live in this file rather than in a config file because a stranger
-- runs this file directly; a YAML copy would be a second place for the numbers
-- to drift with nothing asserting the two agree.
DROP TABLE IF EXISTS etl_expectations;
CREATE TEMP TABLE etl_expectations (
    check_name      text,
    subject         text,
    expected        bigint,
    exception_class text,
    reason          text
);

INSERT INTO etl_expectations VALUES
('temporal_containment_date', 'drug_exposure', 61, 'source-data-property',
 'Prescription orders whose start falls outside the admission window. MIMIC records '
 'the pharmacy order start, which precedes formal admission for ED-initiated orders '
 'and follows discharge for take-home scripts. The ETL carries starttime faithfully, '
 'so this is a property of the source, not a load defect. Measured 2026-08-06 at DATE '
 'granularity: 61 rows across 36 visits, 26 persons — re-verified unchanged after '
 'visit_start moved to LEAST(admittime, edregtime) the same day, which is the point '
 'worth keeping: the ED-registration fix buys nothing at DATE granularity, which is '
 'the granularity this criterion names. Its whole gain is at datetime.'),

('temporal_containment_datetime', 'drug_exposure', 255, 'source-data-property',
 'The same exception at DATETIME granularity: 255 rows across 85 visits. Larger than '
 'the date figure because most violations are intra-day (median 2.6h before admission) '
 'and vanish when truncated to a date. Both are pinned so neither can drift unnoticed '
 'behind the other. WAS 301 across 95 visits until 2026-08-06, when visit_start moved '
 'to LEAST(admittime, edregtime): the modelling fix that was open at the time is now '
 'applied, and it rescued 46 rows. The DATE figure did not move at all — 61 before and '
 'after — because ED registration is almost always the same calendar day.'),

('death_before_last_event_persons', 'person', 7, 'source-data-property',
 'Patients whose recorded death date precedes their last recorded event. Entirely one '
 'mechanism: drug_exposure_end_date, which the loader derives from '
 'COALESCE(stoptime, starttime). A scheduled prescription stop outlives the patient '
 'when the order is not cancelled at death. Verified in the source: 71 prescription '
 'rows across these same 7 patients carry stoptime after dod, by at most 1 day. No '
 'visit, condition, observation, procedure, measurement or device row exceeds a death '
 'date. Not clamped — capping a recorded value to make a check pass would alter the '
 'source rather than report it.'),

('death_before_last_event_rows', 'drug_exposure', 56, 'source-data-property',
 'The row count behind the 7 persons above: 56 drug_exposure rows end after their '
 'person''s death date, by at most 1 day.');

-- ---------------------------------------------------------------------------
-- Table metadata. Written out rather than derived from information_schema:
-- CDM 5.4 is irregular (observation has no end date, measurement's key is
-- measurement_id while procedure_occurrence's is procedure_occurrence_id), and
-- a clever derivation would be a second place for that irregularity to be got
-- wrong. Same reasoning as RoutedTarget in src/mimic_omop/cdm/etl.py.
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS etl_tables;
CREATE TEMP TABLE etl_tables (
    tbl          text,
    date_col     text,
    datetime_col text,
    sv_col       text,
    sc_col       text
);
INSERT INTO etl_tables VALUES
('condition_occurrence', 'condition_start_date',     'condition_start_datetime',
 'condition_source_value', 'condition_source_concept_id'),
('observation',          'observation_date',         'observation_datetime',
 'observation_source_value', 'observation_source_concept_id'),
('procedure_occurrence', 'procedure_date',           'procedure_datetime',
 'procedure_source_value', 'procedure_source_concept_id'),
('measurement',          'measurement_date',         'measurement_datetime',
 'measurement_source_value', 'measurement_source_concept_id'),
('drug_exposure',        'drug_exposure_start_date', 'drug_exposure_start_datetime',
 'drug_source_value', 'drug_source_concept_id'),
('device_exposure',      'device_exposure_start_date', 'device_exposure_start_datetime',
 'device_source_value', 'device_source_concept_id');

DO $$
DECLARE
    t             record;
    s             text := current_setting('mimic_omop.cdm_schema', true);
    n_rows        bigint;
    n_orphan_p    bigint;
    n_orphan_v    bigint;
    n_outside_d   bigint;
    n_outside_dt  bigint;
    n_independent bigint;
    n_sv_null     bigint;
    n_sc_null     bigint;
    n_sc_zero     bigint;
    fk_person     boolean;
    fk_visit      boolean;
    n_death_p     bigint;
    n_death_r     bigint;
BEGIN
    IF s IS NULL OR s = '' THEN
        s := 'cdm';
    END IF;

    FOR t IN SELECT * FROM etl_tables ORDER BY tbl LOOP

        -- A missing table must become a NAMED FINDING, not a raw Postgres error.
        -- Found by testing this file against an empty schema: it died on
        -- `relation does not exist` before reaching its own zero-checks guard,
        -- which made that guard unreachable — a can't-fail check inside the file
        -- whose whole purpose is to expose can't-fail checks. Now an absent v1
        -- table fails the suite by name, and a stranger pointed at a half-built
        -- CDM is told which tables are missing rather than only the first one.
        IF to_regclass(format('%I.%I', s, t.tbl)) IS NULL THEN
            INSERT INTO etl_findings VALUES
                ('table_present', t.tbl, 'REAL', 'derived', 1,
                 'expected a v1 table here and found none — the CDM is not fully built');
            CONTINUE;
        END IF;

        EXECUTE format('SELECT count(*) FROM %I.%I', s, t.tbl) INTO n_rows;

        -- A table with no rows cannot evidence anything. Recorded as a finding
        -- rather than skipped, so an empty table is visible instead of being an
        -- absent line nobody notices.
        IF n_rows = 0 THEN
            INSERT INTO etl_findings VALUES
                ('table_populated', t.tbl, 'REAL', 'derived', 0,
                 'table holds no rows; every check below is vacuous for it');
            CONTINUE;
        END IF;

        -- --- referential integrity ------------------------------------------
        -- Whether a foreign key already forbids the failure is read from the
        -- catalogue, so the verdict tracks the actual schema state rather than
        -- an assumption about which step last ran.
        SELECT EXISTS (
            SELECT 1 FROM pg_constraint c
            JOIN pg_class ch ON ch.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = ch.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
            WHERE c.contype = 'f' AND n.nspname = s AND ch.relname = t.tbl
              AND a.attname = 'person_id'
        ) INTO fk_person;

        SELECT EXISTS (
            SELECT 1 FROM pg_constraint c
            JOIN pg_class ch ON ch.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = ch.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
            WHERE c.contype = 'f' AND n.nspname = s AND ch.relname = t.tbl
              AND a.attname = 'visit_occurrence_id'
        ) INTO fk_visit;

        EXECUTE format(
            'SELECT count(*) FROM %I.%I x WHERE NOT EXISTS '
            '(SELECT 1 FROM %I.person p WHERE p.person_id = x.person_id)',
            s, t.tbl, s) INTO n_orphan_p;

        EXECUTE format(
            'SELECT count(*) FROM %I.%I x WHERE x.visit_occurrence_id IS NOT NULL '
            'AND NOT EXISTS (SELECT 1 FROM %I.visit_occurrence v '
            'WHERE v.visit_occurrence_id = x.visit_occurrence_id)',
            s, t.tbl, s) INTO n_orphan_v;

        INSERT INTO etl_findings VALUES
            ('referential_integrity', t.tbl || '.person_id',
             CASE WHEN fk_person THEN 'VACUOUS-BY-CONSTRAINT' ELSE 'REAL' END,
             'derived', n_orphan_p,
             CASE WHEN fk_person
                  THEN 'a foreign key enforces this; the query cannot return non-zero'
                  ELSE 'no foreign key present — this count is real evidence' END),
            ('referential_integrity', t.tbl || '.visit_occurrence_id',
             CASE WHEN fk_visit THEN 'VACUOUS-BY-CONSTRAINT' ELSE 'REAL' END,
             'derived', n_orphan_v,
             CASE WHEN fk_visit
                  THEN 'a foreign key enforces this; the query cannot return non-zero'
                  ELSE 'no foreign key present — this count is real evidence' END);

        -- --- temporal containment -------------------------------------------
        -- `n_independent` is the vacuity probe: rows whose clinical date is not
        -- simply the visit's start date. Zero of them means the date was
        -- inherited and containment is entailed.
        EXECUTE format(
            'SELECT count(*) FILTER (WHERE x.%I < v.visit_start_date OR x.%I > v.visit_end_date), '
            '       count(*) FILTER (WHERE x.%I <> v.visit_start_date) '
            'FROM %I.%I x JOIN %I.visit_occurrence v USING (visit_occurrence_id)',
            t.date_col, t.date_col, t.date_col, s, t.tbl, s)
            INTO n_outside_d, n_independent;

        INSERT INTO etl_findings VALUES
            ('temporal_containment_date', t.tbl,
             CASE WHEN n_independent > 0 THEN 'REAL' ELSE 'VACUOUS-BY-CONSTRUCTION' END,
             'derived', n_outside_d,
             CASE WHEN n_independent > 0
                  THEN n_independent || ' of ' || n_rows || ' rows carry a date independent '
                       || 'of the visit start, so this check could fail'
                  ELSE 'every row''s date equals its visit start date — the date is '
                       || 'inherited from the visit, so containment is arithmetic, not evidence'
             END);

        EXECUTE format(
            'SELECT count(*) FILTER (WHERE x.%I < v.visit_start_datetime '
            '                           OR x.%I > v.visit_end_datetime) '
            'FROM %I.%I x JOIN %I.visit_occurrence v USING (visit_occurrence_id)',
            t.datetime_col, t.datetime_col, s, t.tbl, s)
            INTO n_outside_dt;

        INSERT INTO etl_findings VALUES
            ('temporal_containment_datetime', t.tbl,
             CASE WHEN n_independent > 0 THEN 'REAL' ELSE 'VACUOUS-BY-CONSTRUCTION' END,
             'derived', n_outside_dt,
             'same predicate at datetime granularity; pinned separately because the '
             'date column truncates intra-day violations away');

        -- --- source values preserved ----------------------------------------
        -- The criterion is "*_source_value and *_source_concept_id populated on
        -- every clinical row ... so a mapping can be re-derived and disputed
        -- after the fact". That purpose clause decides what "populated" means:
        -- a source_concept_id of 0 is not NULL, but it does not let anyone
        -- re-derive anything, so it counts as UNPOPULATED here. The zero-rate is
        -- therefore the assertion that carries the criterion, and the NULL rate
        -- on that column is a formality — the loader writes COALESCE(..., 0), so
        -- a NULL cannot arise. Marked `declared` because that fact lives in the
        -- loader and cannot be derived from the database.
        EXECUTE format(
            'SELECT count(*) FILTER (WHERE %I IS NULL), '
            '       count(*) FILTER (WHERE %I IS NULL), '
            '       count(*) FILTER (WHERE %I = 0) FROM %I.%I',
            t.sv_col, t.sc_col, t.sc_col, s, t.tbl)
            INTO n_sv_null, n_sc_null, n_sc_zero;

        INSERT INTO etl_findings VALUES
            ('source_value_null_rate', t.tbl || '.' || t.sv_col, 'REAL', 'derived',
             n_sv_null, 'rows with no source value: ' || n_sv_null || ' of ' || n_rows),
            ('source_concept_null_rate', t.tbl || '.' || t.sc_col,
             'VACUOUS-BY-CONSTRUCTION', 'declared', n_sc_null,
             'the loader writes COALESCE(source_concept_id, 0), so NULL cannot occur; '
             'the meaningful assertion is the zero-rate below'),
            ('source_concept_zero_rate', t.tbl || '.' || t.sc_col, 'REAL', 'derived',
             n_sc_zero,
             'rows whose source concept is 0 — not NULL, but useless for re-deriving '
             'the mapping, so unpopulated by this criterion''s stated purpose: '
             || n_sc_zero || ' of ' || n_rows);

    END LOOP;

    -- --- death ordering -----------------------------------------------------
    -- "no death date precedes the person's last recorded event", across every
    -- clinical table plus the visit itself.
    --
    -- Guarded by the same existence test as the loop above, and for the same
    -- reason: this block reads seven tables, so on a partially-built CDM it
    -- would raise before any finding was recorded.
    IF (SELECT count(*) FROM etl_tables meta
         WHERE to_regclass(format('%I.%I', s, meta.tbl)) IS NULL) > 0
       OR to_regclass(format('%I.death', s)) IS NULL
       OR to_regclass(format('%I.visit_occurrence', s)) IS NULL THEN
        INSERT INTO etl_findings VALUES
            ('death_before_last_event_persons', 'person', 'REAL', 'derived', 0,
             'not evaluated: the CDM is not fully built, and the tables this check '
             'spans are missing. Reported rather than skipped silently.');
        RETURN;
    END IF;

    EXECUTE format($q$
        WITH ev AS (
            SELECT person_id, visit_end_date AS d FROM %1$I.visit_occurrence
            UNION ALL SELECT person_id, condition_start_date FROM %1$I.condition_occurrence
            UNION ALL SELECT person_id, observation_date FROM %1$I.observation
            UNION ALL SELECT person_id, procedure_date FROM %1$I.procedure_occurrence
            UNION ALL SELECT person_id, measurement_date FROM %1$I.measurement
            UNION ALL SELECT person_id, drug_exposure_end_date FROM %1$I.drug_exposure
            UNION ALL SELECT person_id, device_exposure_end_date FROM %1$I.device_exposure
        )
        SELECT count(DISTINCT ev.person_id), count(*)
        FROM ev JOIN %1$I.death dt USING (person_id)
        WHERE ev.d > dt.death_date
    $q$, s) INTO n_death_p, n_death_r;

    INSERT INTO etl_findings VALUES
        ('death_before_last_event_persons', 'person', 'REAL', 'derived', n_death_p,
         'persons whose death date precedes their last recorded event'),
        ('death_before_last_event_rows', 'drug_exposure', 'REAL', 'derived', n_death_r,
         'event rows falling after their person''s death date');
END $$;

\echo ''
\echo '=== SCOPE: two clauses of this criterion are NOT checked here ==='
\echo 'Cardinality accounting and no-silent-drops both need the "Maps to" join, and a'
\echo 'copy of that join in a .sql file would be a mapping path outside the guard that'
\echo 'walks the Python generating it. Both are enforced at load time instead —'
\echo 'src/mimic_omop/cdm/etl.py refuses to commit a load that fails them, and'
\echo 'manifests/cdm-load.json is the artefact. Run `make cdm-load` to re-derive them.'

\echo ''
\echo '=== Findings that disagree with expectation (empty result = all as expected) ==='
SELECT f.check_name, f.subject, f.verdict, f.observed,
       COALESCE(e.expected, 0) AS expected,
       e.exception_class
FROM etl_findings f
LEFT JOIN etl_expectations e
       ON e.check_name = f.check_name AND e.subject = f.subject
WHERE f.observed <> COALESCE(e.expected, 0)
ORDER BY f.check_name, f.subject;

\echo ''
\echo '=== Pre-registered exceptions, each named with its exact count ==='
SELECT check_name, subject, expected, exception_class FROM etl_expectations
ORDER BY check_name, subject;

\echo ''
\echo '=== Checks that were incapable of failing (a zero here is not evidence) ==='
SELECT verdict, count(*) AS checks, string_agg(DISTINCT check_name, ', ' ORDER BY check_name) AS which
FROM etl_findings WHERE verdict <> 'REAL' GROUP BY verdict ORDER BY verdict;

\echo ''
\echo '=== Summary ==='
SELECT count(*)                                          AS checks_run,
       count(*) FILTER (WHERE verdict = 'REAL')          AS capable_of_failing,
       count(*) FILTER (WHERE verdict <> 'REAL')         AS vacuous,
       (SELECT count(*) FROM etl_expectations)           AS pre_registered_exceptions
FROM etl_findings;

-- THE SUITE MUST EXIT NON-ZERO WHEN IT FAILS, AND WHEN IT CHECKED NOTHING.
-- Both conditions are here from the start, because the orphan-FK suite shipped
-- without either and spent its whole life unable to fail: it printed offending
-- rows and returned success, and it reported "0 orphans" in the one window it
-- was designed for, having examined nothing. Fixed 2026-08-06; this file does
-- not repeat it.
--
-- Note the failure condition is `observed <> expected`, not `observed > expected`.
-- A violation count that DROPS also fails, which is what stops a pre-registered
-- exception from quietly becoming a permanent allowance: fixing the underlying
-- problem forces someone to update the record deliberately.
--
-- WHICH OF THE THREE GUARDS BELOW ARE PROVEN, STATED RATHER THAN IMPLIED.
-- This file argues that a check nobody has seen fail is not evidence, so it owes
-- the same account of itself:
--
--   * `observed <> expected`  — PROVEN. Tampering one pre-registered count from
--     61 to 60 produced a non-zero exit naming the exact mismatch, and pointing
--     the suite at an empty schema failed naming every absent table.
--   * `n_checks = 0`          — DEFENSIVE, NEVER OBSERVED TO FIRE. No reachable
--     path was found: emptying the metadata table still leaves the death check
--     recording findings, so the count is never zero.
--   * `n_real = 0`            — DEFENSIVE, NEVER OBSERVED TO FIRE. The
--     source-value null rate is REAL for any populated table, so at least one
--     capable-of-failing check always exists.
--
-- Both defensive guards are kept: they cost nothing and they fail closed if the
-- structure above them is ever rearranged. But they are labelled rather than
-- counted as tested, which is the same distinction the verdict column draws for
-- the checks themselves.
DO $$
DECLARE
    n_checks    bigint;
    n_real      bigint;
    n_mismatch  bigint;
    worst       text;
BEGIN
    SELECT count(*), count(*) FILTER (WHERE verdict = 'REAL') INTO n_checks, n_real
      FROM etl_findings;

    IF n_checks = 0 THEN
        RAISE EXCEPTION
            'RAN ZERO CHECKS. The CDM tables are absent or the schema setting points '
            'somewhere empty. A clean result here would mean nothing was examined. '
            'Load the CDM (make cdm-load) and re-run.';
    END IF;

    IF n_real = 0 THEN
        RAISE EXCEPTION
            'EVERY CHECK WAS VACUOUS (% run). Not one was capable of failing, so this '
            'run is not evidence of anything.', n_checks;
    END IF;

    SELECT count(*), string_agg(f.check_name || ' on ' || f.subject
             || ' (observed ' || f.observed || ', expected ' || COALESCE(e.expected, 0) || ')',
             '; ' ORDER BY f.check_name)
      INTO n_mismatch, worst
      FROM etl_findings f
      LEFT JOIN etl_expectations e
             ON e.check_name = f.check_name AND e.subject = f.subject
     WHERE f.observed <> COALESCE(e.expected, 0);

    IF n_mismatch > 0 THEN
        RAISE EXCEPTION 'ETL ROW-LEVEL FAILURES: %', worst;
    END IF;

    RAISE NOTICE 'OK — % checks, % capable of failing, % vacuous. All counts as expected.',
        n_checks, n_real, n_checks - n_real;
END $$;
