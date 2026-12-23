"""Searching one manual: the words side by side first, pages that only have them here and there kept apart."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from toyota_manuals import search, settings  # noqa: E402

NAV = "/t3Portal/external/en/rm/RM1U/toc.html"


class ManualSearch(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        env = mock.patch.dict(os.environ, {"APPDATA": self.home})
        env.start()
        self.addCleanup(env.stop)
        settings._APP_DIR = None
        self.addCleanup(setattr, settings, "_APP_DIR", None)
        self.s = search.Search()
        self.car = os.path.normcase("/cars/lc")
        toc = "t3Portal\\external\\en\\rm\\RM1U\\toc.xml"         # as Windows stores it
        with self.s.connect() as db:
            db.execute("INSERT INTO tocs VALUES (?,?,1)", (self.car, toc))
            for i, (title, text) in enumerate([
                    ("Spark plug", "drain the coolant then remove the spark plug"),
                    ("Engine oil", "remove the drain plug"),
                    ("Differential", "clean both drain plugs"),
                    ("Radiator", "drain the coolant")]):
                db.execute("INSERT INTO pages VALUES (?,'',?,?,'LC','RM','Repair',?,?,'')", (title, text, self.car, "/p%d" % i, toc))
            db.execute("INSERT INTO pages VALUES ('Other manual','','drain plug',?,'LC','X','Repair','/x','other/toc.xml','')", (self.car,))

    def titles(self, q, **kw):
        return sorted(r["title"] for r in self.s.manual(q, self.car, NAV, **kw)["results"])

    def test_phrase_only(self):
        r = self.s.manual("drain plug", self.car, NAV)
        self.assertEqual((r["total"], r["apart"]), (2, 1))
        self.assertEqual(self.titles("drain plug"), ["Differential", "Engine oil"])
        self.assertEqual(self.titles("drain plug", apart=True), ["Spark plug"])

    def test_other_inputs(self):
        self.assertEqual(self.titles("drain pl"), ["Differential", "Engine oil"])
        self.assertEqual(self.titles('"drain plug"'), ["Engine oil"])
        self.assertEqual(len(self.titles("drain")), 4)
        for q in ("", "-", '"', "drain -plug", "a/c *(", "NOT", "drain AND"):
            self.s.manual(q, self.car, NAV)
        self.assertFalse(self.s.manual("drain", self.car, "/t3Portal/external/en/rm/NOPE/toc.html")["indexed"])

    def test_whole_car_search_puts_the_phrase_first(self):
        r = self.s.query("drain plug", self.car)
        self.assertNotEqual(r["results"][-1]["title"], "Engine oil")
        self.assertEqual(r["results"][-1]["title"], "Spark plug")


if __name__ == "__main__":
    unittest.main()
