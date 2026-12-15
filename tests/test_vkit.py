import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent.parent / "bin"
VKIT_BIN = BIN_DIR / "vkit"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


vkit = load_script("vkit_mod", VKIT_BIN)


class TestVkitUnit(unittest.TestCase):
    def test_time_parsing_and_formatting(self):
        self.assertAlmostEqual(vkit.to_sec("12.5"), 12.5)
        self.assertAlmostEqual(vkit.to_sec("01:05.5"), 65.5)
        self.assertAlmostEqual(vkit.to_sec("1:00:02"), 3602.0)
        self.assertEqual(vkit.fmt_ts(65.5), "01:05.5")
        self.assertEqual(vkit.fmt_ts(3661.2), "01:01:01.2")

    def test_subtitle_clock_formatting(self):
        self.assertEqual(vkit._clock(62.345, ass=False), "00:01:02,345")
        self.assertEqual(vkit._clock(62.345, ass=True), "0:01:02.34")

    def test_codec_and_downgrade_notes(self):
        self.assertEqual(vkit.wav_codec({"codec": "pcm_s24le", "bits": 24}), "pcm_s24le")
        self.assertEqual(vkit.wav_codec({"codec": "pcm_f32le", "bits": 32}), "pcm_f32le")
        self.assertEqual(vkit.wav_codec({"codec": "aac", "bits": 0}), "pcm_s16le")

        self.assertEqual(vkit.downgrade_note("yuv420p", 8), [])
        notes_422 = vkit.downgrade_note("yuv422p10le", 8)
        self.assertTrue(notes_422)
        self.assertIn("4:2:2", notes_422[0])
        self.assertIn("10 位降到了 8 位", notes_422[0])

        notes_alpha = vkit.downgrade_note("yuva420p", 8)
        self.assertTrue(notes_alpha)
        self.assertIn("透明通道", notes_alpha[0])


class TestVkitIntegration(unittest.TestCase):
    def setUp(self):
        if not shutil.which("ffmpeg") and not Path("/opt/homebrew/bin/ffmpeg").exists() and not Path("/usr/local/bin/ffmpeg").exists():
            self.skipTest("ffmpeg not installed")
        self.tmp = tempfile.TemporaryDirectory(prefix="test_vkit_")
        self.root = Path(self.tmp.name)
        self.ffmpeg = vkit.find_bin("ffmpeg")
        self.sample = self.root / "sample.mp4"
        subprocess.run(
            [
                self.ffmpeg, "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(self.sample),
            ],
            check=True,
        )

    def tearDown(self):
        if hasattr(self, "tmp"):
            self.tmp.cleanup()

    def run_vkit(self, *args):
        return subprocess.run(
            [sys.executable, str(VKIT_BIN), *args],
            capture_output=True,
            text=True,
            check=True,
        )

    def test_probe_cut_and_audio_extraction(self):
        r_probe = self.run_vkit("probe", str(self.sample), "--json")
        meta = json.loads(r_probe.stdout)
        self.assertEqual(meta["video"]["width"], 320)
        self.assertEqual(meta["video"]["height"], 180)
        self.assertAlmostEqual(meta["duration_sec"], 2.0, delta=0.2)

        cut_out = self.root / "clip.mp4"
        r_cut = self.run_vkit("cut", str(self.sample), "--start", "0.4", "--duration", "1.0", "-o", str(cut_out))
        self.assertTrue(cut_out.exists())
        self.assertIn("25 帧", r_cut.stdout)

        wav_out = self.root / "voice.wav"
        self.run_vkit("audio", str(self.sample), "-o", str(wav_out), "--sr", "16000", "--mono")
        wav_meta = json.loads(self.run_vkit("probe", str(wav_out), "--json").stdout)
        self.assertEqual(wav_meta["audio"]["sample_rate"], 16000)
        self.assertEqual(wav_meta["audio"]["channels"], 1)


if __name__ == "__main__":
    unittest.main()
