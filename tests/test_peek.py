import importlib.machinery
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent.parent / "bin"
PEEK_BIN = BIN_DIR / "peek"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


peek = load_script("peek_mod", PEEK_BIN)


class TestPeekUnit(unittest.TestCase):
    def test_kangxi_radical_normalization(self):
        # macOS Print-to-PDF frequently emits Kangxi radical codepoints instead of standard CJK characters
        raw = "⽤⼾名称：⿈⾊⾭菜"
        normalized = raw.translate(peek.RADICALS)
        self.assertEqual(normalized, "用户名称：黄色青菜")

    def test_is_percent_format_detection(self):
        self.assertTrue(peek.is_percent("0.00%", 0.25))
        self.assertFalse(peek.is_percent('"%"0.00', 10))
        self.assertFalse(peek.is_percent("0.00%;-0.00", -0.5))
        self.assertTrue(peek.is_percent("0.00%;-0.00%", -0.5))

    def test_parse_secs_and_fmt_t(self):
        self.assertAlmostEqual(peek.parse_secs("1:02:03.5"), 3723.5)
        self.assertAlmostEqual(peek.parse_secs("1:23"), 83.0)
        self.assertEqual(peek.fmt_t(83.25), "1:23.25")
        self.assertEqual(peek.fmt_t(3661.0), "1:01:01.00")

    def test_spans_compacts_consecutive_pages(self):
        self.assertEqual(peek.spans([1, 2, 3, 5, 7, 8]), "1-3、5、7-8")


class TestPeekCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="test_peek_")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_peek(self, *args, check=True):
        return subprocess.run(
            [sys.executable, str(PEEK_BIN), *args],
            capture_output=True,
            text=True,
            check=check,
        )

    def test_grep_finds_cross_newline_broken_phrase_and_gbk_file(self):
        txt = self.root / "doc.txt"
        txt.write_text("第一行内容\n接口限\n流策略说明\n最后一行\n", encoding="utf-8")
        r = self.run_peek("grep", str(txt), "接口限流策略")
        self.assertIn("去掉空白和换行后搜到", r.stdout)
        self.assertIn("2-3:", r.stdout)

        gbk_csv = self.root / "bank.csv"
        gbk_csv.write_bytes("日期,摘要,金额\n2026-12-01,工资入账,10000\n".encode("gb18030"))
        r_gbk = self.run_peek("text", str(gbk_csv))
        self.assertIn("工资入账", r_gbk.stdout)
        self.assertIn("按 GBK 读的", r_gbk.stdout)

    def test_image_info_fit_zoom_and_sheet(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")

        img_dir = self.root / "imgs"
        img_dir.mkdir()
        # Transparent dark-ink PNG should get a white backdrop automatically
        im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
        for x in range(50, 150):
            for y in range(50, 150):
                im.putpixel((x, y), (20, 20, 20, 255))
        p1 = img_dir / "a.png"
        p2 = img_dir / "b.png"
        im.save(p1)
        im.save(p2)

        r_info = self.run_peek("info", str(p1))
        self.assertIn("400x200", r_info.stdout)

        r_fit = self.run_peek("fit", str(p1), "200")
        self.assertIn("200x100", r_fit.stdout)
        self.assertIn("透明底，已垫白底", r_fit.stdout)

        # Ratio-based zoom (all values <= 1)
        r_zoom = self.run_peek("zoom", str(p1), "0.1", "0.2", "0.5", "0.5", "2")
        self.assertIn("x=40 y=40 w=200 h=100", r_zoom.stdout)

        r_sheet = self.run_peek("sheet", str(img_dir), "-c", "2", "-w", "160")
        self.assertIn("a.png 到 b.png", r_sheet.stdout)


if __name__ == "__main__":
    unittest.main()
