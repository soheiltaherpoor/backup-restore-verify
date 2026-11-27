# Security policy

If you find a vulnerability in backup-restore-verify, please report it privately through GitHub's "Report a vulnerability" button on the Security tab of this repository, rather than in a public issue.

What the tool does with your data: it reads backup files, extracts tar archives into a scratch directory (regular files and directories only; absolute paths, `..` and links are refused), and runs the restore and verify commands you configure. Those commands run with your privileges and are executed directly, not through a shell, so only put commands you trust in the config. Restored data sits in the scratch directory until the run ends, so give the tool a scratch location with the same access controls as the backups themselves, or use `--keep-scratch` deliberately.
