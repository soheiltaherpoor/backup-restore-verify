import os
import unittest

from brv.config import parse
from brv.engine import run_job
from tests.helpers import NOW, TmpCase, rb, wb


def job(path, **kw):
    d = {"name": "j", "path": path}
    d.update(kw)
    return parse({"jobs": [d]}).jobs[0]


def checks(res):
    return {c.name: c for c in res.checks}


class EngineTests(TmpCase):
    def run_job(self, **kw):
        return run_job(job(self.p("*"), **kw), self.scratch, NOW)

    def test_healthy_tar_with_restore(self):
        self.make_tar("b.tar.gz", {"etc/app.conf": b"x", "data/db.sql": b"select 1;"}, sidecar=True)
        r = self.run_job(max_age_hours=26, required_paths=["etc/app.conf", "data/db.sql"], min_files=2)
        self.assertTrue(r.ok, r.checks)
        self.assertEqual(checks(r)["checksum"].detail, "sha256 matches sidecar")
        self.assertIsNotNone(r.restore_seconds)
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "j")))  # cleaned up

    def test_no_backup(self):
        r = self.run_job()
        self.assertFalse(r.ok)
        self.assertEqual([c.name for c in r.checks], ["found"])

    def test_stale_backup(self):
        self.make_tar("b.tar.gz", {"a": b"x"}, age_hours=30)
        c = checks(self.run_job(max_age_hours=26))
        self.assertFalse(c["fresh"].ok)

    def test_newest_file_is_tested(self):
        self.make_tar("old.tar.gz", {"a": b"x"}, age_hours=50)
        self.make_tar("new.tar.gz", {"a": b"x"}, age_hours=2)
        r = self.run_job(max_age_hours=26)
        self.assertTrue(r.ok)
        self.assertTrue(r.backup.endswith("new.tar.gz"))

    def test_empty_file(self):
        open(self.p("b.dump"), "w").close()
        self.age(self.p("b.dump"), 1)
        self.assertFalse(checks(self.run_job())["size"].ok)

    def test_min_size(self):
        self.make_gz("b.sql.gz", b"x")
        self.assertFalse(checks(self.run_job(min_size_bytes=10_000))["size"].ok)

    def test_shrink(self):
        self.make_gz("old.sql.gz", os.urandom(4000), age_hours=30)
        self.make_gz("new.sql.gz", os.urandom(1000), age_hours=1)
        self.assertFalse(checks(self.run_job(max_shrink_percent=30))["shrink"].ok)
        self.assertTrue(checks(self.run_job(max_shrink_percent=90))["shrink"].ok)

    def test_shrink_skipped_with_single_backup(self):
        self.make_gz("only.sql.gz", b"data")
        self.assertNotIn("shrink", checks(self.run_job(max_shrink_percent=10)))

    def test_checksum_mismatch_and_required(self):
        p = self.make_tar("b.tar.gz", {"a": b"x"})
        self.write_sidecar(p, "0" * 64)
        self.assertFalse(checks(self.run_job())["checksum"].ok)

    def test_checksum_required_missing(self):
        self.make_tar("b.tar.gz", {"a": b"x"})
        self.assertFalse(checks(self.run_job(checksum="required"))["checksum"].ok)
        self.assertNotIn("checksum", checks(self.run_job(checksum="off")))
        self.assertNotIn("checksum", checks(self.run_job()))  # if-present, none present

    def test_truncated_archive_fails_integrity_and_skips_restore(self):
        p = self.make_tar("b.tar.gz", {"big": os.urandom(200_000)})
        data = rb(p)
        wb(p, data[: len(data) // 2])
        self.age(p, 1)
        r = self.run_job(required_paths=["big"])
        c = checks(r)
        self.assertFalse(c["integrity"].ok)
        self.assertNotIn("restore", c)

    def test_truncated_gzip(self):
        p = self.make_gz("b.sql.gz", os.urandom(100_000))
        data = rb(p)
        wb(p, data[:-2000])
        self.age(p, 1)
        self.assertFalse(checks(self.run_job())["integrity"].ok)

    def test_missing_required_path_and_min_files(self):
        self.make_tar("b.tar.gz", {"a": b"x"})
        c = checks(self.run_job(required_paths=["missing.txt"], min_files=5))
        self.assertFalse(c["path:missing.txt"].ok)
        self.assertFalse(c["min_files"].ok)

    def test_required_path_cannot_escape_scratch(self):
        self.make_tar("b.tar.gz", {"a": b"x"})
        c = checks(self.run_job(required_paths=["../../etc/passwd"]))
        self.assertFalse(c["path:../../etc/passwd"].ok)

    def test_path_traversal_member_is_refused(self):
        self.make_tar("b.tar.gz", {"../evil.txt": b"x"})
        r = self.run_job(required_paths=["x"])
        self.assertFalse(checks(r)["restore"].ok)
        self.assertFalse(os.path.exists(self.p("evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "evil.txt")))

    def test_absolute_member_is_refused(self):
        self.make_tar("b.tar.gz", {"/tmp/brv-abs-test": b"x"})
        self.assertFalse(checks(self.run_job(min_files=1))["restore"].ok)
        self.assertFalse(os.path.exists("/tmp/brv-abs-test"))

    def test_symlink_members_are_not_restored(self):
        import io
        import tarfile
        p = self.p("b.tar")
        with tarfile.open(p, "w") as tf:
            ln = tarfile.TarInfo("link")
            ln.type = tarfile.SYMTYPE
            ln.linkname = "/etc/passwd"
            tf.addfile(ln)
            f = tarfile.TarInfo("ok.txt")
            f.size = 1
            tf.addfile(f, io.BytesIO(b"x"))
        self.age(p, 1)
        r = self.run_job(required_paths=["ok.txt"])
        self.assertTrue(r.ok, r.checks)

    def test_restore_command_success_and_env(self):
        self.make_gz("b.sql.gz", b"select 1;")
        cmd = self.script("restore.py", (
            "import os,sys\n"
            "b=os.environ['BRV_BACKUP']; s=os.environ['BRV_SCRATCH']\n"
            "assert os.environ['BRV_JOB']=='j' and b.endswith('b.sql.gz')\n"
            "open(os.path.join(s,'restored.txt'),'w').write('ok')\n"))
        r = self.run_job(restore_command=cmd, required_paths=["restored.txt"])
        self.assertTrue(r.ok, r.checks)

    def test_restore_command_failure(self):
        self.make_gz("b.sql.gz", b"x")
        cmd = self.script("restore.py", "import sys; print('boom'); sys.exit(3)\n")
        c = checks(self.run_job(restore_command=cmd, verify_command=cmd))
        self.assertFalse(c["restore"].ok)
        self.assertIn("exit 3", c["restore"].detail)
        self.assertIn("boom", c["restore"].detail)
        self.assertNotIn("verify", c)  # verify does not run after a failed restore

    def test_restore_command_missing_and_timeout(self):
        self.make_gz("b.sql.gz", b"x")
        c = checks(self.run_job(restore_command=["/no/such/binary"]))
        self.assertIn("not found", c["restore"].detail)
        slow = self.script("slow.py", "import time; time.sleep(30)\n")
        c = checks(self.run_job(restore_command=slow, command_timeout_seconds=1))
        self.assertIn("timed out", c["restore"].detail)

    def test_verify_command(self):
        self.make_tar("b.tar.gz", {"data.csv": b"1,2\n"})
        good = self.script("v.py", "import os,sys\nsys.exit(0 if os.path.exists(os.path.join(os.environ['BRV_SCRATCH'],'data.csv')) else 1)\n")
        bad = self.script("v2.py", "import sys; sys.exit(1)\n")
        self.assertTrue(self.run_job(verify_command=good).ok)
        self.assertFalse(checks(self.run_job(verify_command=bad))["verify"].ok)

    def test_verify_command_can_inspect_the_backup_directly(self):
        self.make_gz("b.sql.gz", b"CREATE TABLE users ();")
        cmd = self.script("v.py", (
            "import gzip,os,sys\n"
            "data=gzip.open(os.environ['BRV_BACKUP']).read()\n"
            "sys.exit(0 if b'CREATE TABLE users' in data else 1)\n"))
        self.assertTrue(self.run_job(verify_command=cmd).ok)

    def test_scratch_replaced_between_runs(self):
        self.make_tar("b.tar.gz", {"a": b"x"})
        run_job(job(self.p("*"), min_files=1), self.scratch, NOW, keep_scratch=True)
        self.assertTrue(os.path.exists(os.path.join(self.scratch, "j", "a")))
        os.remove(os.path.join(self.scratch, "j", "a"))
        r = run_job(job(self.p("*"), min_files=1), self.scratch, NOW)
        self.assertTrue(r.ok)


if __name__ == "__main__":
    unittest.main()
