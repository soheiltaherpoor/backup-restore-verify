import io
import unittest

from brv.config import ConfigError, load, parse


def j(**kw):
    d = {"name": "db", "path": "/x/*.gz"}
    d.update(kw)
    return {"jobs": [d]}


class ConfigTests(unittest.TestCase):
    def test_minimal(self):
        job = parse(j()).jobs[0]
        self.assertEqual((job.format, job.checksum, job.min_size_bytes), ("auto", "if-present", 1))

    def test_full(self):
        job = parse(j(format="tar", max_age_hours=26, min_size_bytes=100, max_shrink_percent=30,
                      checksum="required", required_paths=["a"], min_files=2,
                      restore_command=["/bin/true"], verify_command=["/bin/true"],
                      command_timeout_seconds=5)).jobs[0]
        self.assertEqual(job.max_age_hours, 26.0)
        self.assertEqual(job.restore_command, ["/bin/true"])

    def test_rejections(self):
        bad = [
            {}, {"jobs": []}, {"jobs": [1]}, {"jobs": [{"name": "a"}]},
            j(name="bad name"), j(name=""), j(nope=1), j(format="zip"),
            j(checksum="maybe"), j(max_age_hours=0), j(max_age_hours=True),
            j(max_shrink_percent=101), j(min_files=-1),
            j(restore_command="pg_restore -d x"),   # shell strings are refused
            j(restore_command=[]), j(required_paths="a"),
            j(command_timeout_seconds=0), {"jobs": j()["jobs"], "extra": 1},
            {"jobs": [j()["jobs"][0], j()["jobs"][0]]},
        ]
        for data in bad:
            with self.subTest(data=data):
                with self.assertRaises(ConfigError):
                    parse(data)

    def test_invalid_json(self):
        with self.assertRaises(ConfigError):
            load(io.StringIO("{nope"))


if __name__ == "__main__":
    unittest.main()
