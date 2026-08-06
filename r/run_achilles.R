# Achilles against the built CDM.
#
# AGAINST AN EMPTY CDM THIS IS A SMOKE TEST, AND ITS OUTPUT IS NON-EVIDENTIARY.
# -----------------------------------------------------------------------------
# Achilles computes descriptive analyses over CDM contents. With no rows, every
# analysis is empty for the same reason DQD's checks resolve to Not Applicable:
# a zero denominator. Nothing it emits here says anything about data.
#
# It is still worth running, and the reason is precise: it proves a SECOND,
# INDEPENDENT piece of OHDSI tooling accepts this CDM's structure. That is the
# actual claim a common data model makes — that someone else's tools run against
# it unmodified — and one tool accepting the schema is weaker evidence than two.
#
# This is a deliberate amendment to Now #2's original acceptance wording, which
# asked for "Achilles runs to completion" without distinguishing toolchain
# acceptance from analytic output. The substantive criterion — Achilles analyses
# over populated data — moves to Now #3. Recorded as an amendment rather than
# absorbed silently, because it is a change to the criterion, not a reading of
# it. See docs/dqd-setup.md.
#
# Whatever this emits is labelled structural-only and no count from it is
# quotable as a result.

suppressPackageStartupMessages({
  library(DatabaseConnector)
  library(Achilles)
})

source(file.path(dirname(sub("^--file=", "", commandArgs(trailingOnly = FALSE)[
  grep("^--file=", commandArgs(trailingOnly = FALSE))
][1])), "config.R"))

cfg <- load_config()
root <- cfg$repo_root
cdm_schema <- cfg$cdm$schema
results_schema <- cfg$cdm$results_schema

conn_details <- connection_details(cfg)

# Achilles writes its own tables. They go in a separate schema so that "39
# tables" stays a statement about the CDM rather than about the CDM plus
# whatever tooling happened to run against it.
local({
  conn <- DatabaseConnector::connect(conn_details)
  on.exit(DatabaseConnector::disconnect(conn))
  DatabaseConnector::executeSql(
    conn,
    sprintf("CREATE SCHEMA IF NOT EXISTS %s;", results_schema),
    progressBar = FALSE, reportOverallTime = FALSE
  )
})

conn <- DatabaseConnector::connect(conn_details)
person_rows <- DatabaseConnector::querySql(
  conn, sprintf("SELECT COUNT(*) AS N FROM %s.person", cdm_schema)
)$N[1]
DatabaseConnector::disconnect(conn)

state <- if (person_rows == 0) "empty" else "populated"
message(sprintf("CDM state: %s (person rows = %d)", state, person_rows))
if (state == "empty") {
  message(
    "Running Achilles as a TOOLCHAIN SMOKE TEST only.\n",
    "Every analysis will be empty. No number produced here is evidence about ",
    "data, and none may be quoted as a result."
  )
}

output_folder <- file.path(tempdir(), "achilles")
dir.create(output_folder, showWarnings = FALSE, recursive = TRUE)

error_message <- NA_character_

# Achilles reports per-analysis progress to the console and writes its
# achilles_performance table only on success — so a run that stops partway
# leaves no record of how far it got. The console output is therefore captured
# and counted, because "182 of 183 analyses ran" is the evidence that the model
# was accepted, and it is unrecoverable afterwards.
log_path <- file.path(output_folder, "achilles-console.log")
log_con <- file(log_path, open = "wt")
sink(log_con, type = "output")
sink(log_con, type = "message")

outcome <- tryCatch(
  {
    Achilles::achilles(
      connectionDetails = conn_details,
      cdmDatabaseSchema = cdm_schema,
      resultsDatabaseSchema = results_schema,
      sourceName = sprintf("MIMIC-IV %s -> OMOP CDM %s", cfg$mimic$version, cfg$cdm$version),
      cdmVersion = cfg$cdm$version,
      outputFolder = output_folder,
      createTable = TRUE,
      # No cell suppression, on a populated run as well as an empty one.
      # Deliberate (decision 2026-08-06): the disclosure boundary here is that
      # achilles_results is NEVER COMMITTED — it stays in Postgres like vocab/
      # and data/ — so a threshold would protect nothing while making the local
      # artefact incomplete for inspection. Not committing is a clearer line
      # than a number nobody has justified for this dataset. If output is ever
      # published, the threshold becomes part of that decision, not this one.
      smallCellCount = 0
    )
    "completed"
  },
  error = function(e) {
    error_message <<- conditionMessage(e)
    "incomplete"
  }
)

sink(type = "message")
sink(type = "output")
close(log_con)

console <- readLines(log_path, warn = FALSE)
analyses_started <- sum(grepl("-- START", console, fixed = TRUE))
analyses_completed <- sum(grepl("COMPLETE]", console, fixed = TRUE))
schema_errors <- sum(grepl("does not exist|undefined column", console, ignore.case = TRUE))

if (!is.na(error_message)) {
  message("Achilles did not complete: ", error_message)
}

# Which analysis stopped it, taken from the error report Achilles names rather
# than from the position in a log that may have been truncated.
failed_analysis <- NA_integer_
if (!is.na(error_message)) {
  hit <- regmatches(error_message, regexpr("achillesError_([0-9]+)", error_message))
  if (length(hit) == 1) {
    failed_analysis <- as.integer(sub("achillesError_", "", hit))
  }
}

# The distinction that matters. A schema or column error would mean Achilles
# rejected the MODEL — that is the claim under test and it would be a real
# failure. An arithmetic error on zero rows means Achilles accepted the model
# and then divided by a patient count that is zero by construction.
structural_error <- schema_errors > 0 ||
  (!is.na(error_message) &&
    grepl("does not exist|undefined column|relation|invalid column|no such",
      error_message,
      ignore.case = TRUE
    ))
arithmetic_on_empty <- !is.na(error_message) &&
  grepl("division by zero", error_message, ignore.case = TRUE)

# --- classifying what the analyses can and cannot say --------------------------
# Populated runs only. Three classes, because "Achilles ran and produced numbers"
# is true of all of them and means something different in each.
#
# SCOPE IS DERIVED, NOT DECLARED. Each Achilles category names a CDM table, and a
# category is in scope when that table holds rows. So if v1 later loads
# visit_detail, its 15 analyses reclassify themselves on the next run with nobody
# editing a list — the same principle sql/checks/etl_row_level.sql uses for
# vacuity. A hardcoded roster would rot the first time v1 widened, which it has
# already done twice (six domains -> eight -> ten tables).
CATEGORY_TABLE <- c(
  "Person" = "person", "Observation Period" = "observation_period",
  "Visit Occurrence" = "visit_occurrence", "Visit Detail" = "visit_detail",
  "Condition Occurrence" = "condition_occurrence", "Drug Exposure" = "drug_exposure",
  "Procedure Occurrence" = "procedure_occurrence", "Observation" = "observation",
  "Measurement" = "measurement", "Device Exposure" = "device_exposure",
  "Death" = "death", "Cost" = "cost", "Payer Plan Period" = "payer_plan_period",
  "Provider" = "provider", "Location" = "location", "Care Site" = "care_site",
  "Note" = "note", "Condition Era" = "condition_era", "Drug Era" = "drug_era"
)

# MIMIC shifts every patient's dates into a random future window: demo visits
# span 2110-2201 and birth years run 2030-2149, for 100 patients over what is
# really a few years of admissions. So any analysis keyed on calendar time
# describes de-identification, not clinical reality — and unlike an empty result
# it produces a plausible-looking trend. That is the one class here that could
# actively mislead, so it is named rather than dropped.
CALENDAR_PATTERN <- "year|month|calendar"

classification <- NULL
cross_check <- NULL
if (state == "populated") {
  conn <- DatabaseConnector::connect(conn_details)

  counts_sql <- paste(
    sprintf(
      "SELECT '%s' AS TBL, COUNT(*) AS N FROM %s.%s",
      unname(CATEGORY_TABLE), cdm_schema, unname(CATEGORY_TABLE)
    ),
    collapse = " UNION ALL "
  )
  table_rows <- DatabaseConnector::querySql(conn, counts_sql)
  names(table_rows) <- tolower(names(table_rows))

  # is_default matters and was missed on the first pass. Achilles' achilles()
  # with analysisIds = NULL runs its DEFAULT set, not the whole catalogue — and
  # the catalogue splits exactly 194 default / 100 non-default. So the 100 were
  # never executed. Carrying the flag through is what lets the manifest report
  # "of the catalogue" and "of what ran" as separate figures instead of quietly
  # mixing them.
  analyses <- DatabaseConnector::querySql(
    conn,
    sprintf(
      "SELECT analysis_id, category, analysis_name, is_default FROM %s.achilles_analysis",
      results_schema
    )
  )
  names(analyses) <- tolower(names(analyses))

  # BOTH results tables. achilles_results_dist holds the distribution analyses
  # and was omitted on the first pass, which undercounted analyses-producing-rows
  # (104 against an actual 129). An analysis that wrote only to _dist looked as
  # though it produced nothing.
  produced <- DatabaseConnector::querySql(
    conn,
    sprintf(
      "SELECT analysis_id, COUNT(*) AS N FROM (
         SELECT analysis_id FROM %s.achilles_results
         UNION ALL
         SELECT analysis_id FROM %s.achilles_results_dist
       ) all_results GROUP BY analysis_id",
      results_schema, results_schema
    )
  )
  names(produced) <- tolower(names(produced))
  DatabaseConnector::disconnect(conn)

  in_scope <- vapply(analyses$category, function(cat) {
    # Completeness and General are meta-analyses over the model as a whole, not
    # bound to one table, so they are always in scope. `%in%` rather than a NULL
    # test: `[[` on a missing name raises in R rather than returning NULL.
    if (!cat %in% names(CATEGORY_TABLE)) {
      return(TRUE)
    }
    isTRUE(table_rows$n[match(CATEGORY_TABLE[[cat]], table_rows$tbl)] > 0)
  }, logical(1))

  calendar <- grepl(CALENDAR_PATTERN, analyses$analysis_name, ignore.case = TRUE)

  klass <- ifelse(!in_scope, "out-of-v1-scope",
    ifelse(calendar, "date-shifted-uninterpretable", "interpretable")
  )

  rows_for <- produced$n[match(analyses$analysis_id, produced$analysis_id)]
  rows_for[is.na(rows_for)] <- 0

  # Three counts per class, not one, because they have different denominators
  # and the first version reported only the widest of them beside an execution
  # count of 194 — two denominators side by side with nothing saying so.
  classification <- lapply(split(seq_along(klass), klass), function(idx) {
    list(
      in_catalogue = length(idx),
      executed = sum(analyses$is_default[idx] == 1),
      not_executed_non_default = sum(analyses$is_default[idx] == 0),
      analyses_producing_rows = sum(rows_for[idx] > 0)
    )
  })

  message("\n--- analysis classification")
  message("    (in catalogue / executed / never run / produced rows)")
  for (k in names(classification)) {
    cc <- classification[[k]]
    message(sprintf(
      "    %-30s %3d / %3d / %3d / %3d",
      k, cc$in_catalogue, cc$executed, cc$not_executed_non_default, cc$analyses_producing_rows
    ))
  }

  # --- cross-check: does a third tool reproduce the loader's row counts? -------
  # This is the part of the run that is actually evidence about the ETL rather
  # than about the toolchain. Achilles counts the CDM independently of
  # src/mimic_omop/cdm/etl.py and of the SQL suites, so agreement is three code
  # paths over one model — the same shape of check that caught the accounting
  # defect on 2026-08-06, where two paths disagreed by one row.
  #
  # Analysis 1 gives persons. Analysis 1326 gives per-domain record counts; it is
  # categorised "Visit Detail" and lands in out-of-v1-scope, yet reports entirely
  # on in-scope tables because it stratifies clinical records BY visit_detail,
  # which is empty. Recorded because it is the one case where the category-based
  # scope rule and the analysis's actual subject disagree.
  conn <- DatabaseConnector::connect(conn_details)
  achilles_counts <- DatabaseConnector::querySql(conn, sprintf(
    "SELECT stratum_2 AS TBL, count_value AS N FROM %s.achilles_results
       WHERE analysis_id = 1326
     UNION ALL
     SELECT 'person', count_value FROM %s.achilles_results
       WHERE analysis_id = 1 AND stratum_1 IS NULL",
    results_schema, results_schema
  ))
  names(achilles_counts) <- tolower(names(achilles_counts))
  DatabaseConnector::disconnect(conn)

  load_manifest <- file.path(root, "manifests", "cdm-load.json")
  cross_check <- NULL
  if (file.exists(load_manifest) && nrow(achilles_counts) > 0) {
    loaded <- jsonlite::fromJSON(load_manifest)$tables
    cross_check <- lapply(seq_len(nrow(achilles_counts)), function(i) {
      tbl <- achilles_counts$tbl[i]
      list(
        table = tbl,
        achilles = as.integer(achilles_counts$n[i]),
        loader = if (!is.null(loaded[[tbl]])) as.integer(loaded[[tbl]]) else NA_integer_,
        agrees = identical(as.integer(achilles_counts$n[i]), as.integer(loaded[[tbl]]))
      )
    })
    disagreements <- sum(!vapply(cross_check, function(x) isTRUE(x$agrees), logical(1)))
    message(sprintf(
      "\n--- cross-check against manifests/cdm-load.json: %d table(s), %d disagreement(s)",
      length(cross_check), disagreements
    ))
    if (disagreements > 0) {
      for (x in cross_check) {
        if (!isTRUE(x$agrees)) {
          message(sprintf(
            "    MISMATCH %-24s achilles %s vs loader %s", x$table, x$achilles, x$loader
          ))
        }
      }
    }
  }
}

# No timing claim: scale_evidence is none, and an empty-CDM runtime is not a
# benchmark. Temp paths are deliberately excluded — a committed artefact should
# not carry this machine's scratch directories.
manifest <- list(
  tool = "Achilles",
  version = as.character(utils::packageVersion("Achilles")),
  cdm_state = state,
  cdm_ddl_tag = cfg$cdm$ddl_source_tag,
  outcome = outcome,
  analyses_started = analyses_started,
  analyses_completed = analyses_completed,
  schema_errors = schema_errors,
  failed_analysis_id = failed_analysis,
  failure_class = if (is.na(error_message)) {
    NA_character_
  } else if (structural_error) {
    "structural: Achilles rejected the CDM model"
  } else if (arithmetic_on_empty) {
    "arithmetic-on-empty-cdm: division by a patient count of zero"
  } else {
    "other"
  },
  # Achilles appends "An error report has been created at <tmpdir>/...". That
  # path is this machine's scratch directory: not reproducible, and not
  # something a committed artefact should carry. The diagnosis is the SQL
  # error, so only that is kept.
  error_message = if (is.na(error_message)) {
    NA_character_
  } else {
    trimws(sub("An error report has been created at.*$", "", error_message))
  },
  cdm_structure_accepted = !structural_error,
  scale_evidence = "none",
  achilles_evidence = if (state == "empty") "structural-only" else "populated",
  analysis_classification = classification,
  cross_check_vs_load_manifest = cross_check,
  results_committed = FALSE,
  why_results_are_not_committed = if (state == "empty") NULL else paste(
    "achilles_results holds per-concept frequency counts over real demo records —",
    "'this concept occurs N times in these 100 patients' — which is exactly the class",
    "the 2026-07-30 licensing decision withheld: codes are published, frequencies are",
    "not. So the table stays in Postgres, uncommitted, the same treatment vocab/ and",
    "data/ get. This manifest carries counts OF ANALYSES, never a value FROM one.",
    "Confirmed 2026-08-06; smallCellCount is 0 because not committing is the boundary,",
    "not a suppression threshold."
  ),
  what_the_counts_count = if (state == "empty") NULL else paste(
    "TWO DENOMINATORS, STATED because the first version of this manifest put them",
    "side by side without doing so. analyses_started/analyses_completed count",
    "analyses ACTUALLY EXECUTED: 194. analysis_classification's in_catalogue counts",
    "entries in achilles_analysis: 294. The gap is not a failure, a filter or a skip —",
    "Achilles' achilles() with analysisIds = NULL runs its DEFAULT set, and the",
    "catalogue splits exactly 194 is_default=1 / 100 is_default=0. The 100 were never",
    "executed and produced no rows and no achilles_performance entry. Verified: every",
    "one of the 194 default analyses has a performance row (0 missing), and no",
    "performance row lacks a catalogue entry. No analysis-id filter was passed by this",
    "project. Each class therefore reports in_catalogue, executed, and",
    "not_executed_non_default, which sum correctly within the class.",
    "analyses_producing_rows counts BOTH achilles_results and achilles_results_dist;",
    "counting only the first undercounted it (104 against 129)."
  ),
  what_the_classes_mean = if (state == "empty") NULL else paste(
    "interpretable: in v1 scope and not keyed on calendar time.",
    "date-shifted-uninterpretable: MIMIC relocates each patient's dates into a random",
    "future window (demo visits span 2110-2201, birth years 2030-2149), so these",
    "describe de-identification rather than clinical reality and are NOT quotable —",
    "they are the one class that produces a plausible-looking trend rather than an",
    "obviously empty result.",
    "out-of-v1-scope: the CDM table the category describes holds no rows because v1",
    "does not load it. Empty by construction, not a finding. Scope is derived from",
    "actual row counts, so it follows v1 rather than a hardcoded list."
  ),
  note = if (state == "empty") {
    paste(
      "Toolchain smoke test against an empty CDM. It evidences one thing only:",
      "whether a second, independent OHDSI tool accepts this CDM's structure.",
      "Achilles does NOT run to completion against an empty CDM — analysis 2004",
      "divides by the number of persons, which is zero by construction. That is",
      "a consequence of the empty model, not a defect in it: no schema or column",
      "error occurred, so the model itself was accepted. Every analysis is empty",
      "by construction and no count from this run is quotable as a result. The",
      "substantive Achilles criterion belongs to Now #3."
    )
  } else {
    paste(
      "Achilles over the populated CDM. NO analysis-id filter was passed by this",
      "project — Achilles ran its own default set, 194 of the 294 catalogue entries.",
      "Not passing a filter is the deliberate part, per Now #2's amendment 2: using",
      "one to avoid awkward output is selecting the evidence to fit the criterion.",
      "But 'all 294 ran' would be false, and see what_the_counts_count for the",
      "reconciliation. What the run evidences is that a second, independent OHDSI",
      "tool computes its full descriptive battery over this model and completes.",
      "It evidences NOTHING about population-level epidemiology: 100 patients is",
      "not a population, scale_evidence is none, and the calendar axis is an",
      "artefact of de-identification. Read analysis_classification before quoting",
      "anything, and note that no value from any analysis appears in this file."
    )
  }
)

# The empty-CDM run is dated evidence closing a Now #2 criterion — 182 of 183
# analyses, 0 schema errors — and a populated run must never overwrite it. The
# target follows the CDM state rather than being fixed, so the two records
# coexist and each keeps saying what was true when it ran.
target <- file.path(
  root, "manifests",
  if (state == "empty") "achilles-smoke.json" else "achilles-populated.json"
)
writeLines(jsonlite::toJSON(manifest, auto_unbox = TRUE, pretty = TRUE), target)
message("wrote ", target)
message(sprintf("  outcome                 %s", outcome))
message(sprintf("  analyses completed      %d of %d", analyses_completed, analyses_started))
message(sprintf("  schema errors           %d", schema_errors))
message(sprintf("  failed analysis         %s", failed_analysis))
message(sprintf("  CDM structure accepted  %s", !structural_error))
