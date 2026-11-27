"""Run the checks for one job. Nothing here modifies the backup itself."""

import gzip
import hashlib
import os
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from typing import List, Optional

from .config import Job, newest_matches

CHUNK = 1024 * 1024


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class JobResult:
    job: str
    backup: Optional[str] = None
    age_seconds: Optional[float] = None
    size_bytes: Optional[int] = None
    restore_seconds: Optional[float] = None
    checks: List[Check] = field(default_factory=list)

    @property
    def ok(self):
        return bool(self.checks) and all(c.ok for c in self.checks)

    def add(self, name, ok, detail=""):
        self.checks.append(Check(name, ok, detail))
        return ok


def detect_format(path, fmt):
    if fmt != "auto":
        return fmt
    p = path.lower()
    if p.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        return "tar"
    if p.endswith(".gz"):
        return "gzip"
    return "file"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def check_checksum(res, job, path):
    if job.checksum == "off":
        return
    side = path + ".sha256"
    if not os.path.isfile(side):
        if job.checksum == "required":
            res.add("checksum", False, "sidecar %s not found" % os.path.basename(side))
        return
    try:
        with open(side, "r", encoding="utf-8", errors="replace") as f:
            tokens = f.read().split()
        want = tokens[0].lower() if tokens else ""
    except OSError as e:
        res.add("checksum", False, "cannot read sidecar: %s" % e)
        return
    got = sha256_file(path)
    if got == want:
        res.add("checksum", True, "sha256 matches sidecar")
    else:
        res.add("checksum", False, "sha256 %s does not match sidecar %s" % (got[:12], want[:12]))


def check_integrity(res, path, fmt):
    """Read the whole file through its decompressor so corruption surfaces."""
    try:
        if fmt == "tar":
            n = 0
            with tarfile.open(path, "r:*") as tf:
                for m in tf:
                    n += 1
                    if m.isreg():
                        f = tf.extractfile(m)
                        while f.read(CHUNK):
                            pass
            res.add("integrity", True, "%d archive members read" % n)
        elif fmt == "gzip":
            size = 0
            with gzip.open(path, "rb") as f:
                for block in iter(lambda: f.read(CHUNK), b""):
                    size += len(block)
            res.add("integrity", True, "%d bytes uncompressed" % size)
        else:
            with open(path, "rb") as f:
                while f.read(CHUNK):
                    pass
            res.add("integrity", True, "file readable")
    except (tarfile.TarError, OSError, EOFError, ValueError) as e:
        res.add("integrity", False, "%s: %s" % (type(e).__name__, e))
        return False
    return True


def safe_extract(path, dest):
    """Extract regular files and directories only; refuse anything that could escape dest.

    Returns the number of regular files written. Raises ValueError on an unsafe member.
    """
    root = os.path.realpath(dest)
    files = 0
    with tarfile.open(path, "r:*") as tf:
        for m in tf:
            name = m.name
            target = os.path.realpath(os.path.join(root, name))
            if os.path.isabs(name) or not (target == root or target.startswith(root + os.sep)):
                raise ValueError("unsafe path in archive: %r" % name)
            if m.isdir():
                os.makedirs(target, exist_ok=True)
            elif m.isreg():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(m)
                with open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, m.mode & 0o755 | 0o600)
                files += 1
            elif m.issym() or m.islnk():
                continue  # not restored; links are the usual escape route
            else:
                raise ValueError("unsupported member type for %r" % name)
    return files


def run_command(cmd, env_extra, timeout):
    env = dict(os.environ)
    env.update(env_extra)
    try:
        p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
    except FileNotFoundError:
        return False, "command not found: %s" % cmd[0]
    except PermissionError:
        return False, "command not executable: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return False, "timed out after %ss" % timeout
    tail = p.stdout.decode("utf-8", "replace").strip().splitlines()[-3:]
    if p.returncode == 0:
        return True, "exit 0"
    return False, "exit %d: %s" % (p.returncode, " | ".join(tail))


def run_job(job: Job, scratch_root: str, now: float, keep_scratch=False) -> JobResult:
    res = JobResult(job=job.name)
    found = newest_matches(job.path, 2)
    if not found:
        res.add("found", False, "no file matches %s" % job.path)
        return res
    path = found[0]
    st = os.stat(path)
    res.backup = path
    res.size_bytes = st.st_size
    res.age_seconds = max(0.0, now - st.st_mtime)
    res.add("found", True, os.path.basename(path))

    if job.max_age_hours is not None:
        limit = job.max_age_hours * 3600
        res.add("fresh", res.age_seconds <= limit,
                "age %.1fh, limit %sh" % (res.age_seconds / 3600, job.max_age_hours))

    res.add("size", st.st_size >= max(1, job.min_size_bytes),
            "%d bytes, minimum %d" % (st.st_size, max(1, job.min_size_bytes)))

    if job.max_shrink_percent is not None and len(found) > 1:
        prev = os.path.getsize(found[1])
        if prev > 0:
            drop = (prev - st.st_size) * 100.0 / prev
            res.add("shrink", drop <= job.max_shrink_percent,
                    "%.1f%% vs previous backup (limit %s%%)" % (drop, job.max_shrink_percent))

    check_checksum(res, job, path)
    fmt = detect_format(path, job.format)
    if not check_integrity(res, path, fmt):
        return res  # nothing sensible to restore

    needs_restore = bool(job.restore_command or job.required_paths or job.min_files
                         or (fmt == "tar" and job.verify_command))
    if not needs_restore and not job.verify_command:
        return res

    os.makedirs(scratch_root, exist_ok=True)
    scratch = os.path.join(scratch_root, job.name)
    if os.path.lexists(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch)
    t0 = time.monotonic()
    try:
        ok = True
        if job.restore_command:
            ok, detail = run_command(
                job.restore_command,
                {"BRV_BACKUP": os.path.abspath(path), "BRV_SCRATCH": scratch, "BRV_JOB": job.name},
                job.command_timeout_seconds)
            res.add("restore", ok, detail)
        elif fmt == "tar":
            try:
                n = safe_extract(path, scratch)
                res.add("restore", True, "%d files extracted" % n)
            except (ValueError, tarfile.TarError, OSError) as e:
                ok = False
                res.add("restore", False, str(e))
        res.restore_seconds = time.monotonic() - t0
        if not ok:
            return res

        for rp in job.required_paths:
            full = os.path.realpath(os.path.join(scratch, rp))
            inside = full.startswith(os.path.realpath(scratch) + os.sep)
            res.add("path:" + rp, inside and os.path.exists(full),
                    "present" if inside and os.path.exists(full) else "missing after restore")
        if job.min_files:
            count = sum(len(fs) for _, _, fs in os.walk(scratch))
            res.add("min_files", count >= job.min_files,
                    "%d files restored, minimum %d" % (count, job.min_files))
        if job.verify_command:
            ok, detail = run_command(
                job.verify_command,
                {"BRV_BACKUP": os.path.abspath(path), "BRV_SCRATCH": scratch, "BRV_JOB": job.name},
                job.command_timeout_seconds)
            res.add("verify", ok, detail)
    finally:
        if not keep_scratch:
            shutil.rmtree(scratch, ignore_errors=True)
    return res
