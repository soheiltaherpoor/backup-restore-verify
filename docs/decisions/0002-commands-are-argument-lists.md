# 2. Restore and verify commands are argument lists, run without a shell

Status: accepted

## Context

The commands run on a schedule, often as root, and take a path to a backup file. A shell string with substituted paths invites quoting bugs and injection through file names.

## Decision

`restore_command` and `verify_command` must be JSON arrays, executed directly. The backup path and scratch directory are passed as the environment variables `BRV_BACKUP`, `BRV_SCRATCH` and `BRV_JOB`, never spliced into a command line. A string is rejected when the config is loaded. Commands have a timeout (default 10 minutes), and the last lines of their output are kept in the report.

## Consequences

- To use pipes or redirects, write a small script and point the config at it; the examples do this.
- Config files remain trusted input: whoever can edit the config can run commands as the user running the tool.
