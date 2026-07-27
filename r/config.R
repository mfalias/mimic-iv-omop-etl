# Shared configuration for the R side.
#
# The same boundary that governs src/ governs here: no path literal, no version
# literal and no URL. Everything comes from config/config.yaml, so swapping the
# demo for full MIMIC-IV stays a change to one file — including for the
# acceptance tooling, which would otherwise quietly hardcode a schema name and
# make the claim false.

repo_root <- function() {
  # Resolved from this file's own location so a run works from any directory.
  args <- commandArgs(trailingOnly = FALSE)
  this <- sub("^--file=", "", args[grep("^--file=", args)])
  if (length(this) == 0) {
    return(normalizePath("."))
  }
  normalizePath(file.path(dirname(this[1]), ".."))
}

load_config <- function() {
  root <- repo_root()
  cfg <- yaml::read_yaml(file.path(root, "config", "config.yaml"))
  cfg$repo_root <- root
  cfg
}

# Password is environment-only, never in the config file — same rule as Python.
db_password <- function() {
  Sys.getenv("MIMIC_OMOP_DB_PASSWORD", unset = "")
}

# DatabaseConnector finds its JDBC driver through this variable. install.R
# downloads the driver to ~/.jdbc-drivers when the variable is unset, but that
# only holds for the installing session — so the default is re-applied here
# rather than requiring an edit to ~/.Renviron before anything runs. A machine
# path for a driver, not a data path: the config boundary this project defends
# is about the dataset, and a JDBC jar is neither versioned with it nor moved
# when it changes.
ensure_jdbc_driver <- function() {
  folder <- Sys.getenv("DATABASECONNECTOR_JAR_FOLDER", unset = "")
  if (!nzchar(folder)) {
    folder <- file.path(path.expand("~"), ".jdbc-drivers")
    Sys.setenv(DATABASECONNECTOR_JAR_FOLDER = folder)
  }
  if (length(list.files(folder, pattern = "postgresql")) == 0) {
    stop(
      "No PostgreSQL JDBC driver in ", folder, ".\n",
      "Run: make r-install",
      call. = FALSE
    )
  }
  invisible(folder)
}

connection_details <- function(cfg) {
  ensure_jdbc_driver()
  DatabaseConnector::createConnectionDetails(
    dbms = "postgresql",
    server = sprintf("%s/%s", cfg$database$host, cfg$database$name),
    user = cfg$database$user,
    password = db_password(),
    port = cfg$database$port
  )
}

# Everything the run record needs to be reproducible by a stranger. Captured at
# run time rather than written down, because a recorded version that nobody
# re-derives decays exactly like an unenforced convention.
environment_manifest <- function() {
  pkgs <- c(
    "DataQualityDashboard", "DatabaseConnector", "SqlRender",
    "Achilles", "ParallelLogger", "rJava"
  )
  versions <- list()
  for (p in pkgs) {
    versions[[p]] <- if (requireNamespace(p, quietly = TRUE)) {
      as.character(utils::packageVersion(p))
    } else {
      NA_character_
    }
  }

  # Asked of the JVM itself rather than read from JAVA_HOME. The environment
  # variable is frequently unset even when R is correctly configured — R CMD
  # javareconf writes the path into R's own config, not into the shell — so
  # recording the variable would report "unknown" for a working install.
  jvm <- tryCatch(
    {
      rJava::.jinit()
      list(
        version = rJava::.jcall("java/lang/System", "S", "getProperty", "java.version"),
        home = rJava::.jcall("java/lang/System", "S", "getProperty", "java.home")
      )
    },
    error = function(e) list(version = NA_character_, home = NA_character_)
  )

  list(
    r_version = paste(R.version$major, R.version$minor, sep = "."),
    platform = R.version$platform,
    java_version = jvm$version,
    java_home = jvm$home,
    packages = versions
  )
}
