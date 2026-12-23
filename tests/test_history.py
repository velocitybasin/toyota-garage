"""The service history: finished jobs and logged services, and the car's mileage kept up to date."""
import csv
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.modules.setdefault("webview", types.ModuleType("webview"))
from test_data import Base  # noqa: E402
from toyota_manuals import garage, history, main, userdata  # noqa: E402


class History(Base):
    def setUp(self):
        super().setUp()
        self.ud, self.g = userdata.UserData(), garage.Garage()
        self.car = self.g.add({"name": "My LC", "mileage": "184,000"}, "/m/lc")
        self.other = self.g.add({"name": "Her LC", "mileage": ""})
        self.g.share(self.other["id"], self.car["id"])
        core = types.SimpleNamespace(userdata=self.ud, garage=self.g, library=types.SimpleNamespace(cars=lambda: []))
        self.api = main.Api(core)

    def call(self, name, *a):
        r = getattr(self.api, name)(*a)
        self.assertTrue(r["ok"], r)
        return r["result"]

    def test_finished_job_goes_in_and_undo_takes_it_out(self):
        j = self.call("new_job", "Front brakes", self.car["id"])
        self.ud.add_job_part(j["id"], {"name": "Pads", "num": "04465-1", "qty": 1, "cost": "70"})
        used = self.ud.job(j["id"])["parts"][0]["id"]
        self.ud.add_job_part(j["id"], {"name": "Rotor", "qty": 2, "cost": "50"})
        self.assertEqual(self.call("history"), [])
        token = self.call("finish_jobs", {j["id"]: [used]}, {j["id"]: {"completed": "2026-12-01", "mileage": "184,900"}})
        line, = self.call("history", self.car["id"])
        self.assertEqual((line["date"], line["mileage"], line["cost"], line["parts"]), ("2026-12-01", 184900, 70, ["Pads (04465-1)"]))
        self.assertEqual(self.g.get(self.car["id"])["mileage"], "184900")
        self.assertEqual(self.call("history", self.other["id"]), [])
        self.call("undo", token)
        self.assertEqual(self.call("history"), [])
        self.assertEqual(self.g.get(self.car["id"])["mileage"], "184,000")

    def test_services(self):
        sid = self.call("save_service", {"car": self.other["id"], "name": "Oil change", "date": "2025-03-01", "shop": "Dealer",
                                         "mileage": "90,000 mi", "cost": "$1,089.50", "parts": "Filter\n\nOil"})
        line, = self.call("history", self.other["id"])
        self.assertEqual((line["shop"], line["cost"], line["parts"]), ("Dealer", 1089.5, ["Filter", "Oil"]))
        self.assertEqual(self.g.get(self.other["id"])["mileage"], "90000")
        self.call("save_service", {"car": self.other["id"], "name": "Old work", "date": "2020-01-01", "mileage": "40000"})
        self.assertEqual(self.g.get(self.other["id"])["mileage"], "90000")       # older work doesn't turn it back
        self.assertEqual([x["name"] for x in self.call("history")], ["Oil change", "Old work"])
        token = self.call("delete_service", sid)
        self.assertEqual(len(userdata.UserData().services()), 1)
        self.call("undo", token)
        self.assertEqual(len(userdata.UserData().services()), 2)
        for bad in ({"car": self.other["id"], "date": "2025-01-01"}, {"car": self.other["id"], "name": "x"},
                    {"car": self.other["id"], "name": "x", "date": "3/1/25"}):
            self.assertFalse(self.api.save_service(bad)["ok"])

    def test_exports(self):
        lines = [dict(history.from_service({"id": "1", "name": "<b>Belt</b>", "date": "2025-01-02", "cost": "12"}, "g", "LC"))]
        path = self.path("h.csv")
        history.export_csv(path, lines)
        with open(path, encoding="utf-8-sig", newline="") as fh:
            self.assertEqual(list(csv.DictReader(fh))[0]["Done by"], "Me")
        page = history.page("LC", ["VIN 1"], lines, False)
        self.assertIn("&lt;b&gt;Belt", page)
        self.assertIn("$12.00", page)


if __name__ == "__main__":
    unittest.main()
