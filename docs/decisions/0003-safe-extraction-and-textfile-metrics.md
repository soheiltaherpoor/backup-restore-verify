# 3. Extract defensively; report through exit codes and a textfile

Status: accepted

## Context

An archive is data from a system that may be compromised, and the check is the moment it gets unpacked with the monitoring host's privileges. Separately, teams already scrape node_exporter and run cron or systemd timers.

## Decision

Extraction writes regular files and directories only. Absolute names, any name resolving outside the scratch directory, and special files fail the restore check; symbolic and hard links are skipped. The tool never writes next to the backups. Results are reported as an exit code (0 all passed, 1 a check failed, 2 usage or config error), as text or JSON, and optionally as a Prometheus textfile written atomically. `brv_last_success_timestamp_seconds` is carried over from the previous file when a job fails, so "no verified restore for 36h" alerts keep working.

## Consequences

- Backups that legitimately contain only links or special files will restore as empty; use a restore command for those.
- `--prom-file` replaces the whole file, so use one file per invocation. Do not combine `--job` runs into the same file.
- No daemon, no listener and no network access.
