"""`neon-ash update` with a pretended GitHub: a copy of the starter in a folder of its own, the real game is not touched."""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD, NEW = "a" * 40, "b" * 40


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.top = os.path.join(tempfile.mkdtemp(), "my home")
        self.addCleanup(shutil.rmtree, os.path.dirname(self.top), True)
        self.game, self.web = os.path.join(self.top, "neon-ash"), os.path.join(self.top, "web")
        os.makedirs(os.path.join(self.game, "game"))
        os.makedirs(os.path.join(self.web, "commits"))
        for name in ("start.py", "game/update.py"):
            shutil.copy(os.path.join(ROOT, name), os.path.join(self.game, name))
        self.write("neon-ash/game/server.py", "OLD = 1\n")
        self.write("neon-ash/.version", OLD + "\n")
        self.write("web/commits/main", NEW)
        self.write(f"web/compare/{OLD}...{NEW}", json.dumps({"commits": [{"commit": {"message": "First\n\nmore"}}, {"commit": {"message": "Merge x"}}, {"commit": {"message": "Second"}}]}))
        self.offer({"start.py": self.read("neon-ash/start.py"), "game/server.py": "NEW = 1\n", "game/update.py": self.read("neon-ash/game/update.py")})

    def write(self, name, text):
        path = os.path.join(self.top, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.top, name), encoding="utf-8") as f:
            return f.read()

    def offer(self, files, commit=NEW):
        with tarfile.open(os.path.join(self.web, "main.tar.gz"), "w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit}) as t:
            for name, text in files.items():
                info = tarfile.TarInfo("Neon-Ash-main/" + name)
                info.size = len(text.encode())
                t.addfile(info, io.BytesIO(text.encode()))

    def update(self, code=0, *args):
        web = Path(self.web).as_uri()
        p = subprocess.run([sys.executable, os.path.join(self.game, "start.py"), *(args or ("update",)), "--port", "18977"], cwd=self.game, capture_output=True, text=True, timeout=60,
                           env=os.environ | {"NEON_ASH_SOURCE": web + "/main.tar.gz", "NEON_ASH_API": web, "NEON_ASH_SAVE": os.path.join(self.top, "save")})
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def unchanged(self):
        self.assertEqual((self.read("neon-ash/game/server.py"), self.read("neon-ash/.version").strip()), ("OLD = 1\n", OLD))
        self.assertFalse(os.path.exists(self.game + ".new"))

    def test_a_new_version_takes_the_place_of_the_old_one(self):
        said = self.update()
        self.assertIn("is updated.\n- Second\n- First\n", said)
        self.assertEqual((self.read("neon-ash/game/server.py"), self.read("neon-ash/.version").strip(), self.read("neon-ash.old/game/server.py")), ("NEW = 1\n", NEW, "OLD = 1\n"))
        self.assertFalse(os.path.exists(os.path.join(self.top, "save")))
        os.remove(os.path.join(self.web, "main.tar.gz"))
        self.assertIn("up to date", self.update(0, "--update"))  # and nothing is loaded a second time

    def test_a_broken_version_changes_nothing(self):
        good = {"start.py": "", "game/server.py": "NEW = 1\n"}
        for files, why in (({"start.py": ""}, "incomplete"), (good | {"game/server.py": "import nowhere_to_be_found\n"}, "does not start here")):
            self.offer(files)
            self.assertIn(why, self.update(1))
            self.unchanged()
        with open(os.path.join(self.web, "main.tar.gz"), "r+b") as f:  # the connection broke off
            f.truncate(120)
        self.assertIn("nothing was changed", self.update(1))
        self.unchanged()
        os.remove(os.path.join(self.web, "main.tar.gz"))
        self.update(1)
        self.unchanged()

    def test_nothing_lands_outside_and_nothing_foreign_is_deleted(self):
        self.offer({"start.py": "", "game/server.py": "", "../../evil.txt": "x", "game/../../evil.txt": "x"})
        self.write("neon-ash.old/letter.txt", "mine")
        self.assertIn("not an older Neon Ash", self.update(1))
        self.assertEqual(self.read("neon-ash.old/letter.txt"), "mine")
        self.unchanged()
        shutil.rmtree(self.game + ".old")
        self.update()
        self.assertEqual([x for _, _, names in os.walk(self.top) for x in names if x == "evil.txt"], [])

    def test_github_does_not_say_what_is_new(self):
        os.remove(os.path.join(self.web, "commits", "main"))
        self.assertIn("is updated", self.update())  # better once too often


if __name__ == "__main__":
    unittest.main()
