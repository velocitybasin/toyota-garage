"""Swapping in a new version, and putting the old one back when that fails"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from toyota_manuals import updater  # noqa: E402


def write(root, files):
    for name, text in files.items():
        p = os.path.join(root, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)


def read(root):
    out = {}
    for d, _, names in os.walk(root):
        for n in names:
            with open(os.path.join(d, n)) as fh:
                out[os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")] = fh.read()
    return out


class Swap(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.old = {"Toyota Garage.exe": "old", "app files/a.dll": "old", "app files/gone.dll": "old",
                    "data/garage.json": "mine", "my notes.txt": "mine", "Read me.txt": "old"}
        self.new = {"Toyota Garage.exe": "new", "app files/a.dll": "new", "Read me.txt": "new"}
        write(self.folder, self.old)
        self.stage = os.path.join(self.folder, updater.STAGE)
        write(self.stage, self.new)

    def test_swap(self):
        write(self.folder, {"Previous version/older.txt": "x"})
        updater.swap(self.stage, self.folder)
        shutil.rmtree(self.stage)
        self.assertEqual(read(self.folder), {
            **self.new, "data/garage.json": "mine", "my notes.txt": "mine", "Previous version/Toyota Garage.exe": "old",
            "Previous version/app files/a.dll": "old", "Previous version/app files/gone.dll": "old"})

    def check_failure(self, module, name, fails):
        real = getattr(module, name)

        def broken(src, dst, *a, **k):
            if fails(src, dst):
                raise PermissionError("locked")
            return real(src, dst, *a, **k)
        with mock.patch.object(module, name, broken), mock.patch.object(updater, "_retry", lambda fn, s=0: fn()):
            self.assertRaises(OSError, updater.swap, self.stage, self.folder)
        shutil.rmtree(self.stage)
        got = read(self.folder)
        got["Read me.txt"] = "old"          # the one file that may already be the new one
        self.assertEqual(got, self.old)

    def test_locked_app_files(self):
        self.check_failure(os, "rename", lambda s, d: s.endswith("app files") and updater.PREVIOUS in d)

    def test_failed_copy(self):
        self.check_failure(shutil, "copyfile", lambda s, d: str(s).endswith(".exe"))


if __name__ == "__main__":
    unittest.main()
