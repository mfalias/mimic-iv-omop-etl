# Install the OHDSI R toolchain used as this project's acceptance instrument.
#
# R IS NOT OPTIONAL HERE, AND NEITHER IS A JVM.
# ---------------------------------------------
# DataQualityDashboard imports rJava directly, and both of its dependencies
# declare SystemRequirements: Java (>= 8):
#
#   DataQualityDashboard  Imports: ... rJava, SqlRender    Depends: DatabaseConnector
#   SqlRender             Imports: rJava                   SystemRequirements: Java (>= 8)
#   DatabaseConnector     Imports: rJava, SqlRender        SystemRequirements: Java (>= 8)
#
# So DatabaseConnector's DBI escape hatch (createDbiConnectionDetails, which
# avoids the JDBC driver) does not remove the JVM requirement — SqlRender's
# translation step needs it and DQD loads rJava itself.
#
# There is no Python reimplementation, and this project deliberately does not
# write one. Re-deriving ~4,000 checks from the check-description CSV would test
# this author's reading of those definitions, which is precisely the failure
# that pinning the CDM DDL and generating the source schema spec exist to
# prevent. The claim being evidenced is that *someone else's* tool runs against
# this model unmodified; a hand-rolled equivalent does not weaken that claim, it
# inverts it.
#
# Prerequisites, run once, both needing a password (hence not scripted here):
#
#   brew install --cask temurin@17     # arm64 JDK to match arm64 R
#   sudo R CMD javareconf
#
# The arm64 point is the one that costs an afternoon: an x86 JDK builds an rJava
# that will not load into arm64 R, and the error does not say so.

options(repos = c(CRAN = "https://cloud.r-project.org"))

# Pinned so a stranger installs what was actually run. DQD is on CRAN, but CRAN
# moves; the tag does not.
DQD_TAG <- "v2.8.9"

message("--- checking for a JVM")
java_home <- Sys.getenv("JAVA_HOME", unset = "")
java_found <- nzchar(Sys.which("java")) &&
  system2("java", "-version", stdout = FALSE, stderr = FALSE) == 0L

if (!java_found) {
  stop(
    "No usable Java runtime.\n\n",
    "  brew install --cask temurin@17\n",
    "  sudo R CMD javareconf\n\n",
    "Note that R may report a stale JAVA_HOME baked in by the CRAN build ",
    "machine (R CMD config JAVA_HOME), pointing at a JDK that is not installed ",
    "here. javareconf is what corrects that.",
    call. = FALSE
  )
}
message("    java found; JAVA_HOME=", if (nzchar(java_home)) java_home else "(unset)")

install_if_missing <- function(pkg) {
  if (requireNamespace(pkg, quietly = TRUE)) {
    message("    ", pkg, " ", as.character(utils::packageVersion(pkg)), " already present")
    return(invisible(TRUE))
  }
  message("    installing ", pkg)
  install.packages(pkg)
  if (!requireNamespace(pkg, quietly = TRUE)) {
    stop("failed to install ", pkg, call. = FALSE)
  }
  invisible(TRUE)
}

message("--- rJava (must compile against the installed JDK)")
install_if_missing("rJava")
rJava::.jinit()
message(
  "    JVM initialised: ",
  rJava::.jcall("java/lang/System", "S", "getProperty", "java.version")
)

message("--- OHDSI packages")
for (pkg in c("ParallelLogger", "SqlRender", "DatabaseConnector")) {
  install_if_missing(pkg)
}

if (!requireNamespace("DataQualityDashboard", quietly = TRUE)) {
  message("    installing DataQualityDashboard ", DQD_TAG)
  remotes::install_github(paste0("OHDSI/DataQualityDashboard@", DQD_TAG), upgrade = "never")
} else {
  message(
    "    DataQualityDashboard ",
    as.character(utils::packageVersion("DataQualityDashboard")), " already present"
  )
}

# Achilles is a smoke test only against an empty CDM — see docs/dqd-setup.md.
if (!requireNamespace("Achilles", quietly = TRUE)) {
  message("    installing Achilles")
  remotes::install_github("OHDSI/Achilles", upgrade = "never")
}

message("--- PostgreSQL JDBC driver")
jar_folder <- Sys.getenv("DATABASECONNECTOR_JAR_FOLDER", unset = "")
if (!nzchar(jar_folder)) {
  jar_folder <- file.path(path.expand("~"), ".jdbc-drivers")
  dir.create(jar_folder, showWarnings = FALSE, recursive = TRUE)
  Sys.setenv(DATABASECONNECTOR_JAR_FOLDER = jar_folder)
  message(
    "    DATABASECONNECTOR_JAR_FOLDER was unset; using ", jar_folder, "\n",
    "    Add this to ~/.Renviron so later runs find it:\n",
    "      DATABASECONNECTOR_JAR_FOLDER=", jar_folder
  )
}
if (length(list.files(jar_folder, pattern = "postgresql")) == 0) {
  DatabaseConnector::downloadJdbcDrivers("postgresql")
} else {
  message("    postgresql driver already present in ", jar_folder)
}

message("\n--- installed")
for (pkg in c(
  "rJava", "ParallelLogger", "SqlRender", "DatabaseConnector",
  "DataQualityDashboard", "Achilles"
)) {
  message(sprintf(
    "    %-22s %s", pkg,
    if (requireNamespace(pkg, quietly = TRUE)) {
      as.character(utils::packageVersion(pkg))
    } else {
      "MISSING"
    }
  ))
}
