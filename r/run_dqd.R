# Run the OHDSI Data Quality Dashboard against the built CDM.
#
# WHAT AN EMPTY-CDM RUN DOES AND DOES NOT EVIDENCE
# ------------------------------------------------
# DQD marks a check notApplicable when its table is empty. From the package's
# own calculateNotApplicableStatus.R, tableIsEmpty is derived from
# measureValueCompleteness returning numDenominatorRows == 0, and any check on
# an empty table returns 1 (not applicable) before any other rule is consulted.
#
# So on an empty CDM essentially every row-level check resolves to Not
# Applicable — NOT to Pass. What remains genuinely evaluated is the two check
# types the package special-cases so they never go NA while their table exists:
#
#   cdmTable   is every expected table present   (never NA, explicitly)
#   cdmField   is every expected field present   (NA only if the table is gone)
#
# Everything else — isRequired, cdmDatatype, isPrimaryKey, isForeignKey,
# standardConceptRecordCompleteness, plausibility and temporal checks — has a
# zero denominator and returns NA.
#
# The empty run is therefore a STRUCTURAL conformance test and is recorded as
# one. This script prints and stores counts, never a pass rate: a pass rate over
# an empty CDM approaches 100% and means nothing, which is exactly the class of
# number this project refuses to produce. The result carries
# dqd_evidence: structural-only, which will be retired by a populated DQD run.
# NOT YET DONE as of 2026-08-06 — Achilles has been re-run over the populated
# CDM and DQD has not, so this label still stands. Phrased in the future tense
# deliberately: the same sentence in docs/dqd-setup.md was written as though the
# retirement had already happened and had to be corrected.
#
# The vocabulary tables are empty here too — the Athena download is gated on a
# UMLS licence — so concept-level checks resolve NA via conceptIsMissing. That
# is recorded rather than glossed, because a reader seeing "not applicable"
# against a concept check will otherwise assume it passed.

suppressPackageStartupMessages({
  library(DatabaseConnector)
  library(DataQualityDashboard)
})

source(file.path(dirname(sub("^--file=", "", commandArgs(trailingOnly = FALSE)[
  grep("^--file=", commandArgs(trailingOnly = FALSE))
][1])), "config.R"))

cfg <- load_config()
root <- cfg$repo_root
cdm_schema <- cfg$cdm$schema
cdm_version <- cfg$cdm$version

conn_details <- connection_details(cfg)

# Name the output by the state actually observed, not by a flag someone forgets
# to flip. An empty CDM and a populated one produce very different evidence and
# must never land in the same file.
conn <- DatabaseConnector::connect(conn_details)
person_rows <- DatabaseConnector::querySql(
  conn, sprintf("SELECT COUNT(*) AS N FROM %s.person", cdm_schema)
)$N[1]
DatabaseConnector::disconnect(conn)

state <- if (person_rows == 0) "empty" else "populated"
message(sprintf("CDM state: %s (person rows = %d)", state, person_rows))

output_folder <- file.path(tempdir(), "dqd")
dir.create(output_folder, showWarnings = FALSE, recursive = TRUE)
output_file <- sprintf("dqd-cdm-%s-%s.json", cfg$cdm$ddl_source_tag, state)

message("running DQD — this takes a while even against an empty CDM")
DataQualityDashboard::executeDqChecks(
  connectionDetails = conn_details,
  cdmDatabaseSchema = cdm_schema,
  resultsDatabaseSchema = cdm_schema,
  cdmSourceName = sprintf("MIMIC-IV %s -> OMOP CDM %s", cfg$mimic$version, cdm_version),
  cdmVersion = cdm_version,
  outputFolder = output_folder,
  outputFile = output_file,
  writeToTable = FALSE,
  verboseMode = FALSE
)

produced <- file.path(output_folder, output_file)
target <- file.path(root, "manifests", output_file)
file.copy(produced, target, overwrite = TRUE)
message("wrote ", target)

# --- Summarise as counts. Never as a rate. -----------------------------------
results <- jsonlite::fromJSON(target)
checks <- results$CheckResults

count_of <- function(column) {
  if (is.null(checks[[column]])) {
    return(0L)
  }
  sum(checks[[column]] == 1, na.rm = TRUE)
}

n_total <- nrow(checks)
n_na <- count_of("notApplicable")
n_failed <- count_of("failed")
n_error <- count_of("isError")
n_evaluated <- n_total - n_na

tables_present <- sum(
  checks$checkName == "cdmTable" & checks$failed == 0,
  na.rm = TRUE
)
fields_present <- sum(
  checks$checkName == "cdmField" & checks$failed == 0 & checks$notApplicable == 0,
  na.rm = TRUE
)

# Everything evaluated that is not a presence check — on an empty CDM this is
# the interesting residue, and it is reported rather than rounded away.
beyond_presence <- checks[
  checks$notApplicable != 1 & !(checks$checkName %in% c("cdmTable", "cdmField")),
]
n_beyond <- nrow(beyond_presence)

message("\n=== DQD result: counts, not a rate ===")
message(sprintf("  CDM state            %s", state))
message(sprintf("  checks executed      %d", n_total))
message(sprintf("  not applicable       %d", n_na))
message(sprintf("  evaluated            %d", n_evaluated))
message(sprintf("    of which presence  %d tables + %d fields", tables_present, fields_present))
message(sprintf("    of which other     %d", n_beyond))
message(sprintf("  failed               %d", n_failed))
message(sprintf("  errored              %d", n_error))
message(sprintf(
  "\n  DQD's own Overview reports percentPassed = %s — NOT QUOTED ANYWHERE.",
  format(results$Overview$percentPassed[1])
))
message("  It counts Not Applicable as passed. See the note in the manifest.")

# State-named, for the same reason the result file is. Until 2026-08-06 this
# was the fixed string "dqd-environment.json", so a populated run would have
# OVERWRITTEN the empty run's counts, its do_not_quote note and its note — the
# structural evidence closing a Now #2 criterion. The result JSON beside it was
# always state-named; this companion was not.
env_path <- file.path(root, "manifests", sprintf("dqd-environment-%s.json", state))
manifest <- environment_manifest()
manifest$cdm_state <- state
manifest$cdm_ddl_tag <- cfg$cdm$ddl_source_tag
manifest$cdm_version <- cdm_version
manifest$dqd_evidence <- if (state == "empty") "structural-only" else "populated"
manifest$result_file <- basename(target)
manifest$counts <- list(
  checks_executed = n_total,
  not_applicable = n_na,
  evaluated = n_evaluated,
  evaluated_tables_present = tables_present,
  evaluated_fields_present = fields_present,
  evaluated_beyond_presence = n_beyond,
  failed = n_failed,
  errored = n_error
)

# Recorded so it cannot be quoted by accident later, and so the reason it is
# wrong is attached to the number itself rather than living only in a doc.
manifest$dqd_reported_percent_passed <- results$Overview$percentPassed[1]
manifest$do_not_quote <- paste(
  "dqd_reported_percent_passed is DQD's own Overview figure and is MEANINGLESS",
  "for this run: it counts Not Applicable checks as passed, so",
  n_na, "of", n_total, "checks that were never evaluated are folded into it.",
  "It is recorded here only to make it identifiable, never to be cited."
)

manifest$note <- paste(
  "Counts, never a rate. Of", n_total, "checks,", n_na, "are Not Applicable",
  "because their table is empty. The", n_evaluated, "evaluated are dominated by",
  "presence checks (", tables_present, "tables +", fields_present, "fields );",
  "the remaining", n_beyond, "are mostly checks against cdm_source, the one",
  "table carrying a row, plus measurePersonCompleteness which DQD never marks",
  "Not Applicable while its table exists.",
  "DQD checks 31 of the CDM's 39 tables — it does not apply table-level checks",
  "to the 8 vocabulary tables. That 31 is unrelated to the 31 MIMIC source",
  "tables in the staging schema; the coincidence is noted so the two are never",
  "conflated. Vocabulary tables are empty, so concept-level checks are Not",
  "Applicable for that reason rather than having passed."
)

writeLines(jsonlite::toJSON(manifest, auto_unbox = TRUE, pretty = TRUE), env_path)
message("wrote ", env_path)
