"""Setting up the free voices, without network and without installing anything."""
import io
import os
import shutil
import sys
import tarfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import client  # noqa: E402  (a save folder of its own, before the game is imported)

import local_tts  # noqa: E402
import voices  # noqa: E402


assert client.SAVE in local_tts.MODELS_DIR  # never a real one


def packed(*names):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:bz2") as t:
        for n in names:
            info = tarfile.TarInfo(n)
            info.size = 3
            t.addfile(info, io.BytesIO(b"abc"))
    return io.BytesIO(out.getvalue())


class VoiceSetupTests(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(local_tts.MODELS_DIR, ignore_errors=True)
        self.name = local_tts.stem("en_US-ryan-medium")
        self.model = os.path.join(local_tts.MODELS_DIR, f"vits-piper-{self.name}", f"{self.name}.onnx")

    def download(self, archive):
        with mock.patch("urllib.request.urlopen", return_value=archive) as net, mock.patch("sys.stdout", io.StringIO()) as o:
            voices.download("en_US-ryan-medium")
        return o.getvalue(), net.call_count

    def test_a_voice_is_only_there_when_it_is_complete(self):
        self.assertIn("FAILED", self.download(io.BytesIO(b"no archive"))[0])
        self.assertFalse(os.path.exists(self.model))
        self.assertIn("ready", self.download(packed(f"vits-piper-{self.name}/{self.name}.onnx"))[0])
        self.assertTrue(os.path.exists(self.model))
        self.assertEqual(self.download(None)[1], 0)  # already there: nothing is downloaded
        self.assertEqual([x for x in os.listdir(local_tts.MODELS_DIR) if x.startswith(".new")], [])

    def test_the_library_of_the_package_is_loaded_first(self):
        """In Termux sherpa_onnx does not find the libonnxruntime.so it brings along."""
        place, steps = os.path.join(client.SAVE, "package", "sherpa_onnx"), []
        os.makedirs(os.path.join(place, "lib"))
        own = os.path.join(place, "lib", "libonnxruntime.so")
        for f in (own, os.path.join(place, "__init__.py")):
            open(f, "w").close()
        with mock.patch.object(sys, "path", [os.path.dirname(place), *sys.path]), \
                mock.patch("ctypes.CDLL", lambda path, mode=0: steps.append((path, "sherpa_onnx" in sys.modules))):
            self.assertEqual(local_tts.library().__name__, "sherpa_onnx")
        del sys.modules["sherpa_onnx"]
        self.assertEqual(steps, [(own, False)])

    def test_an_archive_cannot_write_elsewhere(self):
        for bad in ("../evil", "/tmp/evil", "a/../../evil"):
            self.assertIn("unsafe path", self.download(packed(bad))[0], bad)

    def setup(self, broken):
        """voices.py where the commands containing one of these words fail -> (its exit code, what it says, the downloaded voices)"""
        got = []
        with mock.patch.object(voices, "run", lambda *cmd: not any(b in " ".join(cmd) for b in broken)), \
                mock.patch.object(voices, "download", got.append), mock.patch("sys.stdout", io.StringIO()) as o:
            code = voices.main(["en"])
        return code, o.getvalue(), got

    def test_one_part_works_without_the_other(self):
        self.assertEqual(self.setup([])[::2], (0, voices.PAIRS["en"]))
        code, said, got = self.setup(["sherpa"])
        self.assertEqual((code, got), (0, []))  # Edge is there, no offline voices
        self.assertIn("FAILED: sherpa-onnx", said)
        self.assertEqual(self.setup(["edge-tts"])[::2], (0, voices.PAIRS["en"]))
        self.assertEqual(self.setup(["pip install"])[0], 1)
        code, said, _ = self.setup(["-m venv"])
        self.assertEqual(code, 1)
        self.assertIn("python3-venv", said)  # what the player can do about it


if __name__ == "__main__":
    unittest.main()
