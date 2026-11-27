# 1. A backup is verified by restoring it

Status: accepted

## Context

"The backup job exited 0" and "the file exists" say little. Backups fail silently in familiar ways: an empty or truncated file, a dump that stopped at the first error, a directory that was dropped from the include list, a corrupt archive that only fails when read to the end.

## Decision

Each job runs a ladder of checks and stops where the next step would be meaningless:

1. found, fresh, big enough, not much smaller than the previous backup
2. checksum against a `.sha256` sidecar when there is one
3. integrity: the whole file is read through its decompressor
4. restore into a scratch directory (built in for tar; a command for everything else)
5. required paths and minimum file count in the restored tree
6. an optional verify command

Anything the built-in checks cannot know, such as whether a database restores, is delegated to a command that you write and that exits non-zero on failure.

## Consequences

- The tool has no database drivers or cloud SDKs and cannot be broken by their versions.
- The restore and verify commands are where the real assurance comes from, so the README shows full examples for PostgreSQL and MySQL.
- A job passes only if every check passes; there is no partial credit.
