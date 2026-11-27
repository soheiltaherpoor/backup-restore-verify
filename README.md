# backup-restore-verify

[![CI](https://github.com/soheiltaherpoor/backup-restore-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/soheiltaherpoor/backup-restore-verify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Restores your newest backups into a scratch directory on a schedule and tells you when one can't be restored. Python standard library only, no daemon. Exit codes for cron, Prometheus textfile metrics for alerting.

## Why

A backup you have never restored is a hope. The usual failures are boring: an empty or truncated file, a database dump that stopped at the first error, a directory missing from the include list, an archive whose corruption only shows when you read to the end. This runs those checks every day, so you find out in the morning, not during the outage.

## Quick start

Python 3.9 or newer, nothing to install:

```sh
git clone https://github.com/soheiltaherpoor/backup-restore-verify /opt/brv
cd /opt/brv
cp examples/config.example.json /etc/brv/config.json   # edit paths and limits
python3 -m brv validate -c /etc/brv/config.json
python3 -m brv run -c /etc/brv/config.json
```

```text
[ OK ] etc-files  /var/backups/etc/etc-2026-11-27.tar.gz
       ok   found        etc-2026-11-27.tar.gz
       ok   fresh        age 6.2h, limit 26.0h
       ok   size         48213377 bytes, minimum 10000
       ok   shrink       0.4% vs previous backup (limit 40.0%)
       ok   checksum     sha256 matches sidecar
       ok   integrity    1840 archive members read
       ok   restore      1612 files extracted
       ok   path:etc/hosts  present
       ok   min_files    1612 files restored, minimum 50
[FAIL] postgres-app  /var/backups/postgres/app-2026-11-27.sql.gz
       ok   found        app-2026-11-27.sql.gz
       FAIL restore      exit 3: ERROR: relation "orders" already exists | psql: ... 
```

(Illustrative output; the numbers are made up.)

Exit code: `0` every job passed, `1` at least one check failed, `2` usage or config error.

## What gets checked

For each job, the newest file matching `path` is tested, in order:

| Check | Fails when |
|---|---|
| `found` | nothing matches the glob |
| `fresh` | older than `max_age_hours` |
| `size` | smaller than `min_size_bytes` (at least 1 byte) |
| `shrink` | more than `max_shrink_percent` smaller than the previous backup |
| `checksum` | the `<file>.sha256` sidecar disagrees (or is missing with `"checksum": "required"`) |
| `integrity` | reading the whole file through tar/gzip raises an error. Stops the job: nothing is restored from a bad file |
| `restore` | tar: unsafe or unreadable member. Otherwise: your `restore_command` exits non-zero or times out |
| `path:<p>` / `min_files` | a required path is missing, or too few files, after the restore |
| `verify` | your `verify_command` exits non-zero |

Tar archives (`.tar`, `.tar.gz`, `.tgz`, `.tar.bz2`, `.tar.xz`) are restored by the tool itself. Everything else, such as database dumps, needs a `restore_command`.

## Configuration

JSON, unknown keys are rejected so a typo can't silently disable a check.

| Key | Default | Notes |
|---|---|---|
| `name` | | Letters, digits, `_ . -`, unique. |
| `path` | | Glob pattern. The newest match by modification time is tested; the second newest is the "previous backup" for `shrink`. |
| `format` | `auto` | `tar`, `gzip`, `file` or `auto` (by file name). |
| `max_age_hours` | unset | |
| `min_size_bytes` | `1` | |
| `max_shrink_percent` | unset | 0 to 100. Skipped when there is only one backup. |
| `checksum` | `if-present` | `off`, `if-present`, `required`. Sidecar format is `sha256sum` output. |
| `required_paths` | `[]` | Relative to the restored tree. |
| `min_files` | `0` | Count of files in the restored tree. |
| `restore_command` | unset | JSON array, run without a shell. See below. |
| `verify_command` | unset | Same, runs after the restore and the path checks. |
| `command_timeout_seconds` | `600` | Per command. |

### Restore and verify commands

They are argument lists (`["/opt/brv/examples/restore-postgres.sh"]`), never shell strings, and get their inputs as environment variables:

| Variable | Value |
|---|---|
| `BRV_BACKUP` | absolute path of the backup under test |
| `BRV_SCRATCH` | an empty scratch directory for this job, deleted afterwards |
| `BRV_JOB` | the job name |

The last lines of the output end up in the report. `verify_command` can also work directly on `BRV_BACKUP` when there is nothing to restore, for example grep a dump for the table you expect.

[`examples/restore-postgres.sh`](examples/restore-postgres.sh) and [`examples/restore-mysql.sh`](examples/restore-mysql.sh) restore a gzip'd SQL dump into a throwaway container and optionally require a table to have rows (`BRV_EXPECT_TABLE`). They need Docker and clean up their container on exit. Treat them as templates: adjust the image to your server version.

## Scheduling and alerting

```sh
cp examples/brv.service examples/brv.timer /etc/systemd/system/
systemctl enable --now brv.timer
```

The unit writes `/var/lib/node_exporter/textfile/brv.prom` for node_exporter's textfile collector (adjust the path to your setup). A failed check also marks the unit failed.

| Metric | Meaning |
|---|---|
| `brv_job_success{job}` | 1 if every check passed in the latest run |
| `brv_check_success{job,check}` | per check |
| `brv_backup_age_seconds{job}`, `brv_backup_size_bytes{job}` | the newest backup |
| `brv_restore_duration_seconds{job}` | how long the restore step took (a useful RTO signal) |
| `brv_last_success_timestamp_seconds{job}` | kept across failing runs |
| `brv_last_run_timestamp_seconds` | catches "the check itself stopped running" |

[`examples/alerts.yml`](examples/alerts.yml) alerts on a failing job, no verified restore for 36 hours, and no run for 36 hours. Chat delivery is Alertmanager's job; [alert-chatops-bridge](https://github.com/soheiltaherpoor/alert-chatops-bridge) fits there.

`--prom-file` replaces the whole file, so use one file per invocation (don't mix `--job` runs into the same file). Other flags: `--json`, `--job NAME` (repeatable), `--scratch-dir DIR`, `--keep-scratch`.

## Safety

- Backups are only read. Restores go to a scratch directory under the system temp dir (or `--scratch-dir`).
- Tar extraction refuses absolute paths, `..` and anything resolving outside the scratch directory, and special files. Links are skipped.
- Restored data is as sensitive as the backup: point `--scratch-dir` at storage with equal access controls, and don't use `--keep-scratch` casually.
- Commands in the config run with the privileges of whoever runs the tool. Treat the config as code.

## How it was tested

The unit tests build real archives and dumps in temporary directories and cover: healthy and stale backups, newest-file selection, empty and undersized files, shrink detection, checksum match, mismatch and required-but-missing, truncated tar and gzip files, missing required paths, path-traversal, absolute-path and symlink members, restore and verify commands (success, failure, missing binary, timeout, environment), config validation, exit codes and the Prometheus output including carry-over of the last success. They run on Python 3.9 to 3.13 in CI.

The Docker restore scripts are **not** exercised by the test suite or CI (ShellCheck only); try them against a copy of your own dump before relying on them.

## Limitations

- It proves a backup restores and passes your checks, not that the restored data is complete or recent. The `verify_command` is where that assurance lives: have it query something that must be there, such as a table's row count or yesterday's newest record.
- Whole-file reads and full restores cost I/O and time proportional to the backup size; schedule outside backup windows (the example unit runs at idle I/O priority).
- Only local files. For backups in object storage, sync or mount them first, or fetch them in your `restore_command`.
- Checks the newest file per job; older backups are not retested.

## Design decisions

[docs/decisions](docs/decisions): why the restore is the test, why commands are argument lists, safe extraction and metrics.

## License

MIT, see [LICENSE](LICENSE).
