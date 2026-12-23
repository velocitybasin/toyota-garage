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
            u.finish_jobs({j["id"]: [used["id"]]})
            self.assertEqual(u.inv_item(inv["id"])["qty"], 2)
        self.assertEqual((u.job(j["id"])["status"], used["status"], left["status"]), ("done", "installed", "stock"))
        self.assertEqual(u.held(), {})

    def test_undo_finish(self):
        u = userdata.UserData()
        inv = u.save_inv({"name": "pad", "num": "1", "qty": 3})
        j = u.new_job("brakes", status="in_progress")
        a = u.add_job_part(j["id"], {"num": "1", "qty": 2})
        b = u.add_job_part(j["id"], {"num": "2", "qty": 1})
        token = u.finish_jobs({j["id"]: [a["id"], b["id"]]})
        self.assertEqual(u.inv_item(inv["id"])["qty"], 1)
        self.assertTrue(u.undo(token))
        self.assertEqual((j["status"], j["completed"], a["status"], b["status"], u.inv_item(inv["id"])["qty"]),
                         ("in_progress", "", "stock", "needed", 3))
        self.assertFalse(u.undo(token))

    def test_reopen_and_planned(self):
        u = userdata.UserData()
        j = u.new_job("brakes")
        u.finish_jobs({j["id"]: []})
        j["done"], day = True, j["completed"]           # done by an old version
        token = u.reopen_job(j["id"])
        self.assertEqual(u.job_view(j)["status"], "in_progress")
        u.undo(token)
        self.assertEqual((j["status"], j["completed"]), ("done", day))
        u.update_job(j["id"], status="planned")
        self.assertEqual(u.job_view(j)["status"], "planned")


class Undo(Base):
    def test_deleted_jobs_and_their_photos(self):
        u = userdata.UserData()
        ids = [u.new_job(n)["id"] for n in "abc"]
        src = os.path.join(self.home, "x.jpg")
        open(src, "wb").close()
        photo = os.path.join(u.photos, u.add_job_photo(ids[0], src))
        names = [j["name"] for j in u.jobs()]
        token = u.delete_jobs([ids[0], ids[2]])
        self.assertEqual([j["name"] for j in u.jobs()], ["b"])
        self.assertTrue(u.undo(token) and os.path.exists(photo))
        self.assertEqual([j["name"] for j in userdata.UserData().jobs()], names)
        token = u.delete_jobs([ids[0]])
        u.delete_jobs([ids[1]])                         # the first can't come back now, so its photo goes
        self.assertFalse(u.undo(token) or os.path.exists(photo))

    def test_removed_part_and_inventory_links(self):
        u = userdata.UserData()
        inv = u.save_inv({"name": "pad", "num": "1", "qty": 3})
        j = u.new_job("brakes")
        parts = [u.add_job_part(j["id"], {"num": "1", "name": n}) for n in "ab"]
        u.undo(u.remove_job_part(j["id"], parts[0]["id"]))
        self.assertEqual([p["name"] for p in j["parts"]], ["a", "b"])
        token = u.delete_invs([inv["id"]])
        self.assertEqual((u.inventory(), parts[0]["inv"]), ([], ""))
        u.undo(token)
        self.assertEqual((len(u.inventory()), parts[0]["inv"]), (1, inv["id"]))


class TwoOfTheSameCar(Base):
    def setUp(self):
        super().setUp()
        self.g = garage.Garage()
        self.his = self.g.add({"name": "My LC"}, "/m/lc")
        self.hers = self.g.add({"name": "Her LC"})

    def test_share(self):
        self.g.share(self.hers["id"], self.his["id"])
        again = garage.Garage()                 # and after a restart
        self.assertEqual(again.get("/m/lc")["name"], "My LC")
        self.assertEqual(again.get(self.hers["id"])["manuals"], "/m/lc")
        self.assertEqual(len(again.all_by_manuals("/m/lc")), 2)

    def test_the_first_car_goes(self):
        self.g.share(self.hers["id"], self.his["id"])
        self.g.remove(self.his["id"])
        self.assertEqual(self.g.by_manuals("/m/lc")["name"], "Her LC")

    def test_linking_the_same_folder_shares_it(self):
        self.g.attach(self.hers["id"], "/m/lc")
        self.assertEqual([c["name"] for c in self.g.all_by_manuals("/m/lc")], ["My LC", "Her LC"])

    def test_a_placeholder_gives_way_unless_used(self):
        auto = self.g.add({"name": "2016 RAV4"}, "/m/rav")
        auto["auto"] = True
        self.g.attach(self.hers["id"], "/m/rav", lambda c: True)
        self.assertEqual(len(self.g.all_by_manuals("/m/rav")), 2)
        self.g.detach(self.hers["id"])
        self.g.attach(self.hers["id"], "/m/rav", lambda c: False)
        self.assertEqual([c["name"] for c in self.g.all_by_manuals("/m/rav")], ["Her LC"])


if __name__ == "__main__":
    unittest.main()
