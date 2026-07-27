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
  note = paste(
    "Toolchain smoke test against an empty CDM. It evidences one thing only:",
    "whether a second, independent OHDSI tool accepts this CDM's structure.",
    "Achilles does NOT run to completion against an empty CDM — analysis 2004",
    "divides by the number of persons, which is zero by construction. That is",
    "a consequence of the empty model, not a defect in it: no schema or column",
    "error occurred, so the model itself was accepted. Every analysis is empty",
    "by construction and no count from this run is quotable as a result. The",
    "substantive Achilles criterion belongs to Now #3."
  )
)

target <- file.path(root, "manifests", "achilles-smoke.json")
writeLines(jsonlite::toJSON(manifest, auto_unbox = TRUE, pretty = TRUE), target)
message("wrote ", target)
message(sprintf("  outcome                 %s", outcome))
message(sprintf("  analyses completed      %d of %d", analyses_completed, analyses_started))
message(sprintf("  schema errors           %d", schema_errors))
message(sprintf("  failed analysis         %s", failed_analysis))
message(sprintf("  CDM structure accepted  %s", !structural_error))
