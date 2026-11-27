import io
import json
import os
import unittest

from brv import report
from brv.cli import main
from tests.helpers import NOW, TmpCase


class CliTests(TmpCase):
    def cfg(self, **job):
        d = {"name": "db", "path": self.p("*.sql.gz"), "max_age_hours": 26}
        d.update(job)
        path = self.p("cfg.json")
        with open(path, "w") as f:
            json.dump({"jobs": [d]}, f)
        return path

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = main(list(argv), out=out, err=err, now=NOW)
        return code, out.getvalue(), err.getvalue()

    def test_ok_exit_0_and_text(self):
        self.make_gz("a.sql.gz", b"select 1;")
        code, out, _ = self.run_cli("run", "-c", self.cfg())
        self.assertEqual(code, 0)
        self.assertIn("[ OK ] db", out)

    def test_failing_check_exit_1(self):
        self.make_gz("a.sql.gz", b"select 1;", age_hours=40)
        code, out, _ = self.run_cli("run", "-c", self.cfg())
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] db", out)
        self.assertIn("FAIL fresh", out)

    def test_json_output(self):
        self.make_gz("a.sql.gz", b"select 1;")
        code, out, _ = self.run_cli("run", "-c", self.cfg(), "--json")
        data = json.loads(out)
        self.assertTrue(data[0]["ok"])
        self.assertEqual(data[0]["job"], "db")

    def test_usage_errors_exit_2(self):
        self.assertEqual(self.run_cli("run", "-c", self.p("missing.json"))[0], 2)
        self.assertEqual(self.run_cli("bogus")[0], 2)
        self.assertEqual(self.run_cli()[0], 2)
        bad = self.p("bad.json")
        with open(bad, "w") as f:
            f.write('{"jobs": [{"name": "x"}]}')
        code, _, err = self.run_cli("validate", "-c", bad)
        self.assertEqual(code, 2)
        self.assertIn("config error", err)
        self.assertEqual(self.run_cli("run", "-c", self.cfg(), "--job", "nope")[0], 2)

    def test_validate_and_version(self):
        self.assertEqual(self.run_cli("validate", "-c", self.cfg())[0], 0)
        self.assertIn("brv ", self.run_cli("version")[1])

    def test_prom_file_and_last_success_retained(self):
        prom = self.p("brv.prom")
        gz = self.make_gz("a.sql.gz", b"select 1;")
        self.run_cli("run", "-c", self.cfg(), "--prom-file", prom)
        with open(prom) as f:
            text = f.read()
        self.assertIn('brv_job_success{job="db"} 1', text)
        self.assertIn('brv_check_success{job="db",check="fresh"} 1', text)
        self.assertIn('brv_last_success_timestamp_seconds{job="db"} %d' % NOW, text)
        # now the backup goes stale: success flips, last-success stays
        self.age(gz, 40)
        self.run_cli("run", "-c", self.cfg(), "--prom-file", prom)
        with open(prom) as f:
            text = f.read()
        self.assertIn('brv_job_success{job="db"} 0', text)
        self.assertIn('brv_last_success_timestamp_seconds{job="db"} %d' % NOW, text)
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".brv-")], [])

    def test_no_backup_gives_failure_without_age_metrics(self):
        prom = self.p("brv.prom")
        code, _, _ = self.run_cli("run", "-c", self.cfg(), "--prom-file", prom)
        self.assertEqual(code, 1)
        with open(prom) as f:
            text = f.read()
        self.assertIn('brv_job_success{job="db"} 0', text)
        self.assertNotIn("brv_backup_age_seconds{", text)
        self.assertNotIn("brv_last_success_timestamp_seconds{", text)

    def test_unwritable_prom_exit_2(self):
        self.make_gz("a.sql.gz", b"x")
        code, _, err = self.run_cli("run", "-c", self.cfg(), "--prom-file", self.p("no", "dir", "x.prom"))
        self.assertEqual(code, 2)
        self.assertIn("cannot write", err)

    def test_keep_scratch(self):
        self.make_tar("a.tar.gz", {"f": b"x"})
        cfg = self.cfg(path=self.p("*.tar.gz"), min_files=1)
        code, _, err = self.run_cli("run", "-c", cfg, "--scratch-dir", self.scratch, "--keep-scratch")
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.scratch, "db", "f")))


class ReportTests(unittest.TestCase):
    def test_label_escaping_and_read_back(self):
        from brv.engine import JobResult
        r = JobResult(job='a"b\\c')
        r.add("x", True)
        text = report.to_prom([r], 100.0, {})
        self.assertIn('job="a\\"b\\\\c"', text)
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".prom", delete=False) as f:
            f.write(text)
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(report.read_last_success(f.name), {'a"b\\c': 100.0})

    def test_read_last_success_missing_file(self):
        self.assertEqual(report.read_last_success("/no/such/file"), {})


if __name__ == "__main__":
    unittest.main()
