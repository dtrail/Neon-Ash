"""install.sh in a home folder of its own, with a pretended download. Nothing outside of it is touched."""
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "install.sh")


@unittest.skipIf(os.name == "nt" or not shutil.which("curl") or not shutil.which("tar"), "needs sh, curl and tar")
class InstallTests(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(tempfile.mkdtemp(), "my home")  # a space in the path
        self.tools = os.path.join(self.home, "tools")
        os.makedirs(self.tools)
        self.addCleanup(shutil.rmtree, os.path.dirname(self.home), True)
        self.source = os.path.join(self.home, "game.tar.gz")
        with tarfile.open(self.source, "w:gz") as t:
            code = b"import sys\nprint('GAME', *sys.argv[1:])\n"
            info = tarfile.TarInfo("Neon-Ash-main/start.py")
            info.size = len(code)
            t.addfile(info, io.BytesIO(code))

    def tool(self, name, text):
        path = os.path.join(self.tools, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + text + "\n")
        os.chmod(path, 0o755)

    def sh(self, script=None, system="Linux", user=1000, path=(), **env):
        self.tool("uname", f"echo {system}")
        self.tool("id", f"echo {user}")
        self.tool("xdg-user-dir", 'echo "$HOME/Desktop"')
        env = {"HOME": self.home, "PATH": os.pathsep.join([self.tools, *path, os.environ["PATH"]]), "NEON_ASH_NO_START": "1",
               "NEON_ASH_SOURCE": "file://" + self.source.replace(" ", "%20")} | env
        p = subprocess.run(["sh", "-c", script] if script else ["sh", SCRIPT], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def at(self, *parts):
        return os.path.join(self.home, *parts)

    def folder(self, **kw):
        with open(SCRIPT, encoding="utf-8") as f:
            functions = f.read().rsplit("\nmain\n", 1)[0]
        return self.sh(functions + "\ncommand_folder", **kw).strip()

    def test_command_works_without_a_desktop(self):
        local = self.at(".local", "bin")
        out = self.sh(path=[local], NEON_ASH_BIN=local)
        self.assertIn("with: neon-ash\n", out)
        self.assertFalse(os.path.exists(self.at(".local", "share")))  # no desktop: no icon
        run = subprocess.run([os.path.join(local, "neon-ash"), "--stop"], capture_output=True, text=True)
        self.assertEqual(run.stdout, "GAME --stop\n")
        self.sh(path=[local], NEON_ASH_BIN=local)  # an update
        self.assertTrue(os.path.exists(self.at("neon-ash.old", "start.py")))

    def test_icons(self):
        os.makedirs(self.at("Desktop"))
        command = self.at(".local", "bin", "neon-ash")
        self.sh(NEON_ASH_BIN=os.path.dirname(command))
        for place in (self.at(".local", "share", "applications"), self.at("Desktop")):
            with open(os.path.join(place, "neon-ash.desktop")) as f:
                self.assertIn(f'\nExec="{command}" --background\n', f.read())
        self.sh(system="Darwin", NEON_ASH_BIN=os.path.dirname(command))
        run = subprocess.run([self.at("Desktop", "Neon Ash.command")], capture_output=True, text=True)
        self.assertEqual(run.stdout, "GAME --background\n")

    def test_the_command_goes_where_the_shell_looks(self):
        self.assertEqual(self.folder(user=0), "/usr/local/bin")
        self.assertEqual(self.folder(TERMUX_VERSION="0.118", PREFIX="/data/usr"), "/data/usr/bin")
        self.assertEqual(self.folder(path=[self.at(".local", "bin")]), self.at(".local", "bin"))


if __name__ == "__main__":
    unittest.main()
