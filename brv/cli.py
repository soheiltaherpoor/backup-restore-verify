import argparse
import sys
import tempfile
import time

from . import __version__, report
from .config import ConfigError, load
from .engine import run_job

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2


def _parser():
    p = argparse.ArgumentParser(prog="brv", description="Verify that backups can be restored.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "validate"):
        s = sub.add_parser(name)
        s.add_argument("-c", "--config", required=True)
    r = sub.choices["run"]
    r.add_argument("--job", action="append", help="only this job (repeatable)")
    r.add_argument("--json", action="store_true", help="print JSON instead of text")
    r.add_argument("--prom-file", help="write Prometheus textfile metrics here")
    r.add_argument("--scratch-dir", help="restore here instead of a temp dir")
    r.add_argument("--keep-scratch", action="store_true", help="do not delete restored data")
    sub.add_parser("version")
    return p


def main(argv=None, out=None, err=None, now=None):
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_OK
    if args.cmd == "version":
        print("brv " + __version__, file=out)
        return EXIT_OK
    try:
        with open(args.config, "r", encoding="utf-8") as f:
            cfg = load(f)
    except (OSError, ConfigError) as e:
        print("config error: %s" % e, file=err)
        return EXIT_USAGE
    if args.cmd == "validate":
        print("config ok: %d job(s)" % len(cfg.jobs), file=out)
        return EXIT_OK

    jobs = cfg.jobs
    if args.job:
        known = {j.name for j in jobs}
        missing = [n for n in args.job if n not in known]
        if missing:
            print("unknown job(s): %s" % ", ".join(missing), file=err)
            return EXIT_USAGE
        jobs = [j for j in jobs if j.name in args.job]

    t = time.time() if now is None else now
    scratch_ctx = None
    scratch = args.scratch_dir
    if not scratch:
        scratch_ctx = tempfile.TemporaryDirectory(prefix="brv-")
        scratch = scratch_ctx.name
    try:
        results = [run_job(j, scratch, t, args.keep_scratch) for j in jobs]
    finally:
        if scratch_ctx and not args.keep_scratch:
            scratch_ctx.cleanup()
        elif scratch_ctx:
            scratch_ctx._finalizer.detach()  # keep the directory
            print("scratch kept at %s" % scratch, file=err)
    print(report.to_json(results) if args.json else report.to_text(results), file=out)
    if args.prom_file:
        try:
            prev = report.read_last_success(args.prom_file)
            report.write_atomic(args.prom_file, report.to_prom(results, t, prev))
        except OSError as e:
            print("cannot write %s: %s" % (args.prom_file, e), file=err)
            return EXIT_USAGE
    return EXIT_OK if all(r.ok for r in results) else EXIT_FAIL
