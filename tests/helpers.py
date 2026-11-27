import gzip
import hashlib
import io
import os
import sys
import tarfile
import tempfile
import unittest

NOW = 1_800_000_000.0


def rb(path):
    with open(path, "rb") as f:
        return f.read()


def wb(path, data):
    with open(path, "wb") as f:
        f.write(data)


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = self._td.name
        self.scratch = os.path.join(self.dir, "scratch")

    def p(self, *parts):
        return os.path.join(self.dir, *parts)

    def make_tar(self, name, files, age_hours=1.0, mode="w:gz", sidecar=False):
        path = self.p(name)
        with tarfile.open(path, mode) as tf:
            for fname, data in files.items():
                info = tarfile.TarInfo(fname)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        self.age(path, age_hours)
        if sidecar:
            self.write_sidecar(path)
        return path

    def write_sidecar(self, path, digest=None):
        if digest is None:
            digest = hashlib.sha256(rb(path)).hexdigest()
        with open(path + ".sha256", "w") as f:
            f.write("%s  %s\n" % (digest, os.path.basename(path)))

    def make_gz(self, name, data, age_hours=1.0):
        path = self.p(name)
        with gzip.open(path, "wb") as f:
            f.write(data)
        self.age(path, age_hours)
        return path

    def age(self, path, hours):
        t = NOW - hours * 3600
        os.utime(path, (t, t))

    def script(self, name, body):
        """A tiny Python script used as a restore/verify command."""
        path = self.p(name)
        with open(path, "w") as f:
            f.write(body)
        return [sys.executable, path]
