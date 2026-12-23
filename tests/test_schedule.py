"""The maintenance schedule: Toyota's intervals, what counts toward an item, when it's due, and the estimated mileage."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_history import History as _Base  # noqa: E402
from toyota_manuals import garage, schedule, userdata  # noqa: E402

TODAY = datetime.date(2026, 12, 23)


def line(name, date, miles=0, items=None):
    return {"name": name, "date": date, "mileage": miles, "items": items, "kind": "service", "id": "x"}


class Rules(unittest.TestCase):
    def due(self, lines, mileage, use="normal", template="land-cruiser-2001", **edits):
        plan = dict(schedule.new(template, use), edits=edits)
        return {i["key"]: i for i in schedule.due(plan, lines, mileage, TODAY)}

    def test_template_is_only_for_the_car_it_is_for(self):
        for car, want in (({"model": "Land Cruiser", "year": "2001"}, "land-cruiser-2001"), ({"name": "2001 Toyota Land Cruiser"}, "land-cruiser-2001"),
                          ({"model": "Land Cruiser", "year": "2010"}, "general"), ({"model": "RAV4", "year": "2001"}, "general"), ({"name": "Truck"}, "general"),
                          ({"name": "2005 Toyota Camry"}, "camry-2005"), ({"name": "2005 Camry Solara"}, "general"), ({"name": "2016 Toyota RAV4"}, "rav4-2016"),
                          ({"name": "2016 RAV4 Hybrid"}, "general"), ({"name": "2018 Lexus LX570"}, "lx570-2018"), ({"model": "LX 570", "year": "2017"}, "lx570-2018"), ({"model": "LX 570", "year": "2015"}, "general")):
            self.assertEqual(schedule.template_for(car), want, car)

    def test_whichever_comes_first(self):
        d = self.due([line("Oil change", "2026-10-01", 180000)], 184000)
        self.assertEqual((d["oil"]["due_miles"], d["oil"]["due_date"], d["oil"]["state"]), (187500, "2027-04-01", "ok"))
        self.assertEqual(self.due([line("Oil change", "2026-10-01", 180000)], 186900)["oil"]["state"], "soon")
        late = self.due([line("Oil change", "2026-01-01", 180000)], 181000)["oil"]          # few miles, too long ago
        self.assertEqual((late["state"], schedule.due_text(late)), ("overdue", "overdue by 6 months"))
        self.assertEqual(self.due([line("Oil change", "2026-10-01", 180000)], 185500, "heavy")["oil"]["state"], "overdue")
        self.assertEqual(d["timing"]["state"], "unknown")

    def test_every_template(self):
        for key, t in schedule.TEMPLATES.items():
            keys = [i["key"] for i in t["items"]]
            self.assertEqual(len(keys), len(set(keys)), key)
            for i in t["items"]:
                self.assertTrue(i["normal"] or i["heavy"], (key, i))
                if i["normal"]:
                    self.assertTrue(i["heavy"][0] <= i["normal"][0] and i["heavy"][1] <= i["normal"][1], (key, i))
            on = [dict(i, off=False) for i in schedule.items_of(schedule.new(key, "heavy"))]
            for i in on:                # a job started from an item counts toward it, and toward no other
                if i["key"] in schedule.MATCH and i["key"] not in ("brakes", "belts"):
                    self.assertLessEqual(set(schedule.matches(on, i["name"])) - {i["key"]}, set(), (key, i["name"]))

    def test_moving_to_the_cars_own_guide(self):
        plan = dict(schedule.new("general", "heavy"), use="custom", edits={"oil": {"miles": 4000}, "brakefluid": {"last": {"date": "2025-01-01", "mileage": 9}}, "belts": {"off": True}})
        schedule.use_guide(plan, "camry-2005")
        items = {i["name"]: i for i in schedule.items_of(plan)}
        self.assertEqual((schedule.mode(plan)[1], items["Replace engine oil and filter"]["miles"], items["Inspect drive belts"]["off"]), ("heavy", 4000, True))
        self.assertEqual((items["Replace brake fluid"]["custom"], items["Replace brake fluid"]["last"]["date"]), (True, "2025-01-01"))

    def test_custom_leaves_the_factory_schedule_alone(self):
        plan = schedule.new("lx570-2018", "heavy")
        oil = lambda: next(i for i in schedule.items_of(plan) if i["key"] == "oil")
        schedule.save_item(plan, "oil", {"name": oil()["name"], "miles": "5,000", "months": 6, "last": {"date": "2026-01-01"}})
        self.assertEqual((schedule.mode(plan), oil()["last"]["date"]), (("heavy", "heavy"), "2026-01-01"))      # nothing changed but the date
        schedule.save_item(plan, "oil", {"miles": 4000, "months": 5})
        self.assertEqual((schedule.mode(plan), oil()["miles"], oil()["factory"], oil()["changed"]), (("custom", "heavy"), 4000, [5000, 6], True))
        schedule.set_use(plan, "normal")
        self.assertEqual((oil()["miles"], oil()["last"]["date"]), (10000, "2026-01-01"))
        schedule.set_use(plan, "custom")
        self.assertEqual((schedule.mode(plan), oil()["miles"], oil()["factory"]), (("custom", "heavy"), 4000, [5000, 6]))
        old = {"template": "lx570-2018", "use": "normal", "edits": {"oil": {"miles": 7000, "months": 12}}, "custom": []}     # from 1.1.5
        self.assertEqual((schedule.mode(old), schedule.items_of(old)[0]["miles"]), (("custom", "normal"), 7000))

    def test_inspections_are_one_visit(self):
        for key, t in schedule.TEMPLATES.items():
            for i in t["items"]:
                self.assertEqual(i["name"].startswith(("Inspect", "Check")), bool(i["checks"]), i["name"])
                self.assertTrue(all(c in schedule.CHECKS for c in i["checks"]))
        plan = schedule.new("rav4-2016", "normal")
        items = schedule.due(plan, [], 60000, TODAY)
        got = schedule.inspection(items)
        self.assertEqual((got["state"], got["due"], len(got["keys"])), ("unknown", 6, 6))
        self.assertEqual(len({s["text"] for s in got["steps"]}), len(got["steps"]))
        plan["edits"] = {k: {"last": {"date": "2026-01-01", "mileage": 50000}} for k in ("brakes", "basics", "belts")}
        items = schedule.due(plan, [], 60000, TODAY)
        self.assertEqual([n["name"] for n in schedule.needed(items)], ["Inspection"])
        self.assertEqual(schedule.inspection(items)["state"], "overdue")

    def test_heavy_use_items(self):
        self.assertEqual(self.due([], 1)["atf"]["state"], "off")
        self.assertEqual(self.due([], 1, "heavy")["atf"]["state"], "unknown")
        self.assertEqual(self.due([], 1, atf={"off": False})["atf"]["state"], "unknown")

    def test_typed_in_last_done(self):
        d = self.due([], 184000, timing={"last": {"date": "", "mileage": 100000}})
        self.assertEqual((d["timing"]["state"], d["timing"]["left_miles"]), ("ok", 6000))
        d = self.due([line("Timing belt", "2026-01-01", 170000)], 184000, timing={"last": {"date": "", "mileage": 100000}})
        self.assertEqual(d["timing"]["due_miles"], 260000)

    def test_names(self):
        items = schedule.items_of(schedule.new("land-cruiser-2001", "heavy"))
        for name, want in (("Oil and filter change", ["oil"]), ("Changed engine oil", ["oil"]), ("Oil pan gasket leak", []), ("Rear diff oil", ["diff"]),
                           ("Transmission fluid and filter", ["atf"]), ("Transfer case oil", ["transfer"]), ("Timing belt, water pump and idlers", ["timing"]),
                           ("Tire rotation", ["tires"]), ("Four new tires", []), ("Front brake pads and rotors", []), ("Coolant temp sensor", []),
                           ("Coolant leak", []), ("Oil change and tire rotation", ["oil", "tires"]), ("Spark plugs", ["plugs"]), ("Air filter", ["airfilter"])):
            self.assertEqual(schedule.matches(items, name), want, name)
        self.assertEqual(schedule.matches(items + [{"key": "own", "name": "Grease hinges", "off": False, "custom": True}], "Grease the door hinges"), ["own"])

    def test_months(self):
        self.assertEqual(schedule.add_months(datetime.date(2026, 8, 31), 6), datetime.date(2027, 2, 28))
        self.assertEqual(schedule.add_months(datetime.date(2026, 12, 23), 12), datetime.date(2027, 12, 23))

    def test_odometer(self):
        o = schedule.odometer({"mileage": "184000", "mileage_on": "2026-09-14"}, [line("a", "2026-03-18", 175000)], TODAY)     # 50 a day
        self.assertEqual((o["now"], o["estimated"], o["old"]), (189000, True, True))
        o = schedule.odometer({"mileage": "184000", "mileage_on": "2026-12-22"}, [line("a", "2026-03-18", 175000)], TODAY)
        self.assertEqual((o["now"], o["estimated"], o["old"]), (184000, False, False))
        self.assertFalse(schedule.odometer({"mileage": "184000", "mileage_on": "2026-01-01"}, [], TODAY)["estimated"])
        self.assertFalse(schedule.odometer({"mileage": "184000", "mileage_on": "2026-06-01"}, [line("typo", "2026-04-01", 1840)], TODAY)["estimated"])
        self.assertEqual(schedule.odometer({}, [], TODAY)["now"], 0)


class ThroughTheApp(_Base):
    test_finished_job_goes_in_and_undo_takes_it_out = test_services = test_exports = None

    def setUp(self):
        super().setUp()
        self.gid = self.car["id"]
        self.g.update(self.gid, {"model": "Land Cruiser", "year": "2001"})
        self.api._core.library.get = lambda p: None

    def item(self, key, gid=None):
        car, = self.call("maintenance", gid or self.gid)
        return next(i for i in car["items"] if i["key"] == key)

    def test_a_job_resets_its_items_and_undo_puts_them_back(self):
        self.assertFalse(self.call("maintenance", self.gid)[0]["set"])
        self.call("schedule_use", self.gid, "normal")
        self.assertEqual(self.item("oil")["state"], "unknown")
        j = self.call("new_job", "Weekend service", self.gid, {"items": ["oil"]})
        self.assertEqual([i["key"] for i in self.call("schedule_match", self.gid, j["name"], "job", j["id"]) if i["on"]], ["oil"])
        today = datetime.date.today().isoformat()
        token = self.call("finish_jobs", {j["id"]: []}, {j["id"]: {"completed": today, "mileage": "185000", "items": ["oil", "tires"]}})
        self.assertEqual((self.item("oil")["state"], self.item("tires")["due_miles"]), ("ok", 192500))
        self.assertEqual(self.call("history", self.gid)[0]["counts"], ["Replace engine oil and filter", "Rotate tires"])
        self.call("undo", token)
        self.assertEqual((self.item("oil")["state"], self.item("tires")["state"]), ("unknown", "unknown"))
        self.assertEqual(self.ud.job(j["id"])["items"], ["oil"])

    def test_two_of_the_same_car_have_their_own_schedule(self):
        self.call("schedule_use", self.gid, "normal")
        self.call("schedule_save", self.gid, "oil", {"miles": "5,000", "months": 6, "last": {"date": "2026-01-01", "mileage": "183000"}})
        self.assertFalse(self.call("maintenance", self.other["id"])[0]["set"])
        self.assertEqual((self.item("oil")["miles"], self.item("oil")["changed"]), (5000, True))
        self.call("schedule_delete", self.gid, "oil")
        self.assertEqual((self.item("oil")["miles"], self.item("oil")["last_miles"]), (7500, 183000))

    def test_inspection_job(self):
        self.call("schedule_use", self.gid, "normal")
        job = self.call("start_inspection", self.gid)
        self.assertEqual(self.call("start_inspection", self.gid), job)          # still open
        self.assertEqual(self.call("jobs"), [])                 # it stays out of Jobs, and on the Maintenance page
        self.assertEqual(self.call("maintenance", self.gid)[0]["started"]["id"], job)
        self.assertEqual(sum(c["jobs_open"] for c in self.call("cars")), 0)
        steps = self.call("job", job)["checklist"]
        self.assertTrue(all(s["hint"] for s in steps))
        steps[0].update(done=True, found="abc")
        self.call("update_job", job, {"checklist": steps})
        self.assertEqual(self.call("job", job)["checklist"][0]["found"], "abc")
        self.call("finish_jobs", {job: []}, {job: {"completed": datetime.date.today().isoformat(), "mileage": "185000"}})
        self.assertEqual((self.item("brakes")["state"], self.item("oil")["state"]), ("ok", "unknown"))
        self.assertIsNone(self.call("maintenance", self.gid)[0]["started"])
        self.assertEqual(self.call("history", self.gid)[0]["name"], "Inspection")
        self.assertNotEqual(self.call("start_inspection", self.gid), job)

    def test_your_own_item(self):
        self.call("schedule_use", self.gid, "normal")
        key = self.call("schedule_save", self.gid, "", {"name": "Grease hinges", "miles": 0, "months": 12})
        self.call("save_service", {"car": self.gid, "name": "Greased things", "date": datetime.date.today().isoformat(), "items": [key]})
        self.assertEqual(self.item(key)["state"], "ok")
        self.assertEqual(userdata.UserData().schedules()[self.gid]["custom"][0]["name"], "Grease hinges")
        token = self.call("schedule_delete", self.gid, key)
        self.call("undo", token)
        self.assertEqual(self.item(key)["state"], "ok")
        for bad in ({"name": "", "months": 1}, {"name": "x", "miles": "", "months": ""}):
            self.assertFalse(self.api.schedule_save(self.gid, "", bad)["ok"])


del _Base

if __name__ == "__main__":
    unittest.main()
