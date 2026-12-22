"""Your data survives damaged files, and finished jobs use up their parts.  Run: python -m unittest discover -s tests"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from toyota_manuals import datafile, garage, settings, userdata  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        env = mock.patch.dict(os.environ, {"APPDATA": self.home})
        env.start()
        self.addCleanup(env.stop)
        settings._APP_DIR = None
        self.addCleanup(setattr, settings, "_APP_DIR", None)
        datafile.issues.clear()
        self.dir = settings.app_dir()

    def path(self, name):
        return os.path.join(self.dir, name)

    def damage(self, name, raw=None):
        with open(self.path(name), "rb") as fh:
            data = fh.read()
        with open(self.path(name), "wb") as fh:
            fh.write(data[:len(data) // 2] if raw is None else raw)

    def kept(self):
        return [n for n in os.listdir(self.dir) if "(damaged" in n]


class DamagedFiles(Base):
    def test_first_run_is_quiet(self):
        self.assertEqual(userdata.UserData().jobs(), [])
        self.assertEqual(datafile.issues, [])

    def test_recovers_from_the_daily_copy(self):
        for raw in (None, b"", b"\0" * 500, b"null", b'{"jobs": 5}', b"\xff\xfe"):
            with self.subTest(raw=raw):
                datafile.issues.clear()
                shutil.rmtree(self.path(datafile.FOLDER), ignore_errors=True)
                u = userdata.UserData()
                u.data["jobs"] = []
                u.new_job("brakes")
                datafile.daily_copy(self.dir, "2026-01-02")
                before = len(self.kept())
                self.damage("userdata.json", raw)
                again = userdata.UserData()
                self.assertEqual([j["name"] for j in again.jobs()], ["brakes"])
                self.assertEqual(datafile.issues[0]["restored_from"], "2026-01-02")
                self.assertEqual(len(self.kept()), before + 1)

    def test_no_copy_keeps_the_damaged_file(self):
        userdata.UserData().new_job("brakes")
        self.damage("userdata.json")
        u = userdata.UserData()
        u.new_job("new one")
        with open(self.path(self.kept()[0]), encoding="utf-8") as fh:
            self.assertIn("brakes", fh.read())
        self.assertEqual(datafile.issues[0]["restored_from"], "")

    def test_garage_missing_file_comes_back(self):
        garage.Garage().add({"name": "2001 Land Cruiser"})
        datafile.daily_copy(self.dir, "2026-01-02")
        os.remove(self.path("garage.json"))
        self.assertEqual([c["name"] for c in garage.Garage().cars], ["2001 Land Cruiser"])

    def test_skips_a_bad_copy(self):
        userdata.UserData().new_job("brakes")
        datafile.daily_copy(self.dir, "2026-01-02")
        with open(os.path.join(self.path(datafile.FOLDER), "2026-01-03.zip"), "wb") as fh:
            fh.write(b"not a zip")
        self.damage("userdata.json")
        self.assertEqual(len(userdata.UserData().jobs()), 1)

    def test_unreadable_file_is_not_replaced(self):
        userdata.UserData().new_job("brakes")
        with mock.patch.object(datafile, "_read", side_effect=PermissionError), mock.patch.object(datafile.time, "sleep"):
            self.assertRaises(PermissionError, userdata.UserData)
        self.assertEqual(len(userdata.UserData().jobs()), 1)


class DailyCopy(Base):
    def test_once_a_day_and_keeps_14(self):
        settings.Settings()
        userdata.UserData().new_job("x")
        for d in range(1, 21):
            self.assertTrue(datafile.daily_copy(self.dir, "2026-01-%02d" % d))
        self.assertIsNone(datafile.daily_copy(self.dir, "2026-01-20"))
        names = [os.path.basename(p) for p in datafile.copies(self.dir)]
        self.assertEqual((len(names), names[0], names[-1]), (14, "2026-01-20.zip", "2026-01-07.zip"))
        self.assertNotIn("siid", datafile.from_copies(self.dir, "settings.json")[0])


class FinishJob(Base):
    def test_used_parts_leave_the_inventory(self):
        u = userdata.UserData()
        inv = u.save_inv({"name": "pad", "num": "1", "qty": 3})
        j = u.new_job("brakes")
        used = u.add_job_part(j["id"], {"num": "1", "qty": 1})
        left = u.add_job_part(j["id"], {"num": "1", "qty": 1})
        for _ in range(2):          # saying it twice doesn't take them out twice
            u.finish_job(j["id"], [used["id"]])
            self.assertEqual(u.inv_item(inv["id"])["qty"], 2)
        self.assertEqual((u.job(j["id"])["status"], used["status"], left["status"]), ("done", "installed", "stock"))
        self.assertEqual(u.held(), {})


if __name__ == "__main__":
    unittest.main()
