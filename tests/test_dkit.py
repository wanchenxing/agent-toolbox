import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent.parent / "bin"
DKIT_BIN = BIN_DIR / "dkit"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


try:
    import fitz  # noqa: F401
    import numpy as np
    from PIL import Image, ImageDraw
    dkit = load_script("dkit_mod", DKIT_BIN)
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False


@unittest.skipUnless(HAS_DEPS, "PyMuPDF / Pillow / numpy not installed")
class TestDkit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="test_dkit_")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_dkit(self, *args):
        return subprocess.run(
            [sys.executable, str(DKIT_BIN), *args],
            capture_output=True,
            text=True,
            check=True,
        )

    def test_spans_and_plausible_quad(self):
        self.assertEqual(dkit.spans([1, 2, 3, 6, 8, 9]), "1–3、6、8–9")
        good = np.array([[100, 100], [900, 100], [900, 1300], [100, 1300]], dtype=float)
        tiny = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], dtype=float)
        self.assertTrue(dkit.plausible_quad(good, 1000, 1400))
        self.assertFalse(dkit.plausible_quad(tiny, 1000, 1400))

    def test_clean_scan_preserves_red_stamp_and_removes_shadow(self):
        # Synthetic paper with uneven illumination + dark text + red stamp
        h, w = 600, 450
        y_grad = np.linspace(155, 225, h, dtype=np.float32)[:, None, None]
        paper = np.repeat(np.repeat(y_grad, w, axis=1), 3, axis=2)
        im = Image.fromarray(paper.astype(np.uint8), "RGB")
        draw = ImageDraw.Draw(im)
        draw.rectangle([80, 120, 360, 145], fill=(30, 30, 30))     # dark ink bar
        draw.ellipse([260, 380, 360, 480], fill=(195, 35, 35))    # red stamp

        cleaned = dkit.clean_scan_image(im, mode="clean", contrast=1.35)
        arr = np.asarray(cleaned)
        # Shadowed top paper background should be whitened
        self.assertGreater(arr[30, 30].mean(), 235)
        # Red stamp should stay distinctly red (R >> G, B)
        stamp_px = arr[430, 310]
        self.assertGreater(int(stamp_px[0]) - int(stamp_px[1]), 100)

        photo = self.root / "receipt.jpg"
        im.save(photo, quality=92)
        out_pdf = self.root / "scanned.pdf"
        r = self.run_dkit("scan", str(photo), "-o", str(out_pdf), "--no-crop", "--json")
        res = json.loads(r.stdout)
        self.assertEqual(res["pages"], 1)
        self.assertTrue(out_pdf.exists())

    def test_pdf_merge_preserves_bookmarks_and_page_labels(self):
        a = self.root / "a.pdf"
        b = self.root / "b.pdf"
        merged = self.root / "merged.pdf"

        da = fitz.open()
        da.new_page().insert_text((72, 72), "Doc A Page 1")
        da.new_page().insert_text((72, 72), "Doc A Page 2")
        da.set_toc([[1, "Part A", 1]])
        da.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1}])
        da.save(str(a))
        da.close()

        db = fitz.open()
        db.new_page().insert_text((72, 72), "Doc B Page 1")
        db.set_toc([[1, "Part B", 1]])
        db.save(str(b))
        db.close()

        self.run_dkit("pdf-merge", str(a), str(b), "-o", str(merged))
        dm = fitz.open(str(merged))
        self.assertEqual(len(dm), 3)
        toc = dm.get_toc()
        self.assertEqual([(lvl, title, pg) for lvl, title, pg in toc], [(1, "Part A", 1), (1, "Part B", 3)])
        self.assertEqual(len(dm.get_page_labels()), 2)
        dm.close()


if __name__ == "__main__":
    unittest.main()
