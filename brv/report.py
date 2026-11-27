"""Text, JSON and Prometheus textfile output."""

import json
import os
import re
import tempfile


def to_text(results):
    lines = []
    for r in results:
        head = "[ OK ]" if r.ok else "[FAIL]"
        lines.append("%s %s  %s" % (head, r.job, r.backup or "(no backup found)"))
        for c in r.checks:
            lines.append("       %s %-12s %s" % ("ok  " if c.ok else "FAIL", c.name, c.detail))
    return "\n".join(lines)


def to_json(results):
    return json.dumps([{
        "job": r.job, "ok": r.ok, "backup": r.backup,
        "age_seconds": r.age_seconds, "size_bytes": r.size_bytes,
        "restore_seconds": r.restore_seconds,
        "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in r.checks],
    } for r in results], indent=2)


def _esc(v):
    return v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


_LAST_RE = re.compile(r'^brv_last_success_timestamp_seconds\{job="((?:[^"\\]|\\.)*)"\} (\S+)$')


def read_last_success(path):
    """Previous last-success timestamps, so a failing run does not erase them."""
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                m = _LAST_RE.match(line.strip())
                if m:
                    out[m.group(1).replace('\\"', '"').replace("\\\\", "\\")] = float(m.group(2))
    except (OSError, ValueError):
        pass
    return out


def to_prom(results, now, previous):
    L = []

    def metric(name, help_, typ):
        L.append("# HELP %s %s" % (name, help_))
        L.append("# TYPE %s %s" % (name, typ))

    metric("brv_job_success", "1 if every check of the job passed in the latest run.", "gauge")
    for r in results:
        L.append('brv_job_success{job="%s"} %d' % (_esc(r.job), 1 if r.ok else 0))
    metric("brv_check_success", "1 if the named check passed in the latest run.", "gauge")
    for r in results:
        for c in r.checks:
            L.append('brv_check_success{job="%s",check="%s"} %d'
                     % (_esc(r.job), _esc(c.name), 1 if c.ok else 0))
    metric("brv_backup_age_seconds", "Age of the newest backup file.", "gauge")
    for r in results:
        if r.age_seconds is not None:
            L.append('brv_backup_age_seconds{job="%s"} %.0f' % (_esc(r.job), r.age_seconds))
    metric("brv_backup_size_bytes", "Size of the newest backup file.", "gauge")
    for r in results:
        if r.size_bytes is not None:
            L.append('brv_backup_size_bytes{job="%s"} %d' % (_esc(r.job), r.size_bytes))
    metric("brv_restore_duration_seconds", "Time the restore step took.", "gauge")
    for r in results:
        if r.restore_seconds is not None:
            L.append('brv_restore_duration_seconds{job="%s"} %.3f' % (_esc(r.job), r.restore_seconds))
    metric("brv_last_success_timestamp_seconds",
           "Unix time of the last run in which every check of the job passed.", "gauge")
    for r in results:
        ts = now if r.ok else previous.get(r.job)
        if ts is not None:
            L.append('brv_last_success_timestamp_seconds{job="%s"} %.0f' % (_esc(r.job), ts))
    metric("brv_last_run_timestamp_seconds", "Unix time of the latest run.", "gauge")
    L.append("brv_last_run_timestamp_seconds %.0f" % now)
    return "\n".join(L) + "\n"


def write_atomic(path, text):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".brv-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
