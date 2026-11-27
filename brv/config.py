"""Configuration loading and validation. JSON only, unknown keys rejected."""

import glob as _glob
import json
import re
from dataclasses import dataclass, field
from typing import List, Optional

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
FORMATS = ("auto", "tar", "gzip", "file")
CHECKSUM_MODES = ("off", "if-present", "required")

_JOB_KEYS = {
    "name", "path", "format", "max_age_hours", "min_size_bytes",
    "max_shrink_percent", "checksum", "required_paths", "min_files",
    "restore_command", "verify_command", "command_timeout_seconds",
}


class ConfigError(ValueError):
    pass


@dataclass
class Job:
    name: str
    path: str  # glob pattern; newest match is the backup under test
    format: str = "auto"
    max_age_hours: Optional[float] = None
    min_size_bytes: int = 1
    max_shrink_percent: Optional[float] = None
    checksum: str = "if-present"
    required_paths: List[str] = field(default_factory=list)
    min_files: int = 0
    restore_command: Optional[List[str]] = None
    verify_command: Optional[List[str]] = None
    command_timeout_seconds: float = 600.0


@dataclass
class Config:
    jobs: List[Job]


def _num(v, key, job, minimum=0.0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < minimum:
        raise ConfigError("job %r: %s must be a number >= %s" % (job, key, minimum))
    return v


def _cmd(v, key, job):
    if (not isinstance(v, list) or not v
            or not all(isinstance(x, str) and x for x in v)):
        raise ConfigError(
            "job %r: %s must be a non-empty list of strings (no shell string)" % (job, key))
    return list(v)


def _job(raw, idx):
    if not isinstance(raw, dict):
        raise ConfigError("jobs[%d] must be an object" % idx)
    unknown = set(raw) - _JOB_KEYS
    if unknown:
        raise ConfigError("jobs[%d]: unknown keys: %s" % (idx, ", ".join(sorted(unknown))))
    name = raw.get("name", "")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ConfigError("jobs[%d]: name must match %s" % (idx, NAME_RE.pattern))
    path = raw.get("path")
    if not isinstance(path, str) or not path:
        raise ConfigError("job %r: path (a glob pattern) is required" % name)
    j = Job(name=name, path=path)
    fmt = raw.get("format", "auto")
    if fmt not in FORMATS:
        raise ConfigError("job %r: format must be one of %s" % (name, ", ".join(FORMATS)))
    j.format = fmt
    if "max_age_hours" in raw:
        j.max_age_hours = float(_num(raw["max_age_hours"], "max_age_hours", name, 0.01))
    if "min_size_bytes" in raw:
        j.min_size_bytes = int(_num(raw["min_size_bytes"], "min_size_bytes", name))
    if "max_shrink_percent" in raw:
        v = float(_num(raw["max_shrink_percent"], "max_shrink_percent", name))
        if v > 100:
            raise ConfigError("job %r: max_shrink_percent must be 0-100" % name)
        j.max_shrink_percent = v
    cs = raw.get("checksum", "if-present")
    if cs not in CHECKSUM_MODES:
        raise ConfigError("job %r: checksum must be one of %s" % (name, ", ".join(CHECKSUM_MODES)))
    j.checksum = cs
    rp = raw.get("required_paths", [])
    if not isinstance(rp, list) or not all(isinstance(x, str) and x for x in rp):
        raise ConfigError("job %r: required_paths must be a list of strings" % name)
    j.required_paths = rp
    if "min_files" in raw:
        j.min_files = int(_num(raw["min_files"], "min_files", name))
    if "restore_command" in raw:
        j.restore_command = _cmd(raw["restore_command"], "restore_command", name)
    if "verify_command" in raw:
        j.verify_command = _cmd(raw["verify_command"], "verify_command", name)
    if "command_timeout_seconds" in raw:
        j.command_timeout_seconds = float(
            _num(raw["command_timeout_seconds"], "command_timeout_seconds", name, 1))
    return j


def parse(data):
    if not isinstance(data, dict):
        raise ConfigError("top level must be an object")
    unknown = set(data) - {"jobs"}
    if unknown:
        raise ConfigError("unknown top-level keys: %s" % ", ".join(sorted(unknown)))
    raw_jobs = data.get("jobs")
    if not isinstance(raw_jobs, list) or not raw_jobs:
        raise ConfigError("jobs must be a non-empty list")
    jobs = [_job(r, i) for i, r in enumerate(raw_jobs)]
    names = [j.name for j in jobs]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise ConfigError("duplicate job names: %s" % ", ".join(sorted(dup)))
    return Config(jobs=jobs)


def load(fp):
    try:
        data = json.load(fp)
    except json.JSONDecodeError as e:
        raise ConfigError("invalid JSON: %s" % e)
    return parse(data)


def newest_matches(pattern, n=2):
    """Return up to n regular files matching pattern, newest first."""
    import os
    files = [p for p in _glob.glob(pattern) if os.path.isfile(p)]
    files.sort(key=lambda p: (os.path.getmtime(p), p), reverse=True)
    return files[:n]
