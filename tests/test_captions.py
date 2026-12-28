"""无需 Resolve。兼容开发目录与安装后 scripts / tests 布局。"""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from fractions import Fraction
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here if (here / "captions.py").exists() else here.parent / "scripts"))
import captions as c


class CaptionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.src = Path(self.temp.name) / "input.srt"
        self.dst = self.src.with_name("output.srt")
        self.src.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\n第一句\n\n"
            "2\n00:00:01,000 --> 00:00:02,000\n第二句\n\n"
            "3\n00:00:03,000 --> 00:00:05,000\n第三句\n",
            encoding="utf-8-sig")

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            try:
                return c.main([str(self.src), "--fps", "25"] + [str(x) for x in args])
            except SystemExit as exc:
                return exc.code

    def test_check_no_write(self):
        original = self.src.read_bytes()
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.src.read_bytes(), original)
        self.assertFalse(self.dst.exists())

    def test_no_accidental_overwrite(self):
        original = self.src.read_bytes()
        self.assertEqual(self.run_cli("--clean", "-o", self.src), 2)
        self.assertEqual(self.run_cli("--clean"), 2)
        self.assertEqual(self.src.read_bytes(), original)
        self.dst.write_text("保留", encoding="utf-8")
        self.assertEqual(self.run_cli("--clean", "-o", self.dst), 2)
        self.assertEqual(self.dst.read_text(encoding="utf-8"), "保留")

    def test_multiple_inserts_use_original_positions(self):
        status = self.run_cli("--insert", "60:5", "--insert", "25:50", "-o", self.dst)
        self.assertEqual(status, 0)
        out = c.load_srt(self.dst)
        self.assertEqual([(x.start, x.end) for x in out], [(0, 1000), (3000, 4000), (5200, 7200)])
        self.assertEqual([x.text for x in out], ["第一句", "第二句", "第三句"])

    def test_crossing_and_invalid_inserts_fail_closed(self):
        for spec in ("26:1", "1:5", "50:0", "50:-1", "-2:1", "x"):
            with self.subTest(spec=spec):
                self.assertEqual(self.run_cli("--insert", spec, "-o", self.dst), 2)
                self.assertFalse(self.dst.exists())

    def test_fractional_rate_roundtrip(self):
        for fps in map(Fraction, ("25", "30", "30000/1001", "24000/1001")):
            for f in (0, 1, 2, 8, 9, 30, 1799, 1800, 108000, 250000):
                self.assertEqual(c.to_frame(c.to_ms(f, fps), fps), f)
        fps = Fraction(30000, 1001)
        self.assertEqual([c.to_ms(f, fps) for f in (1, 2, 3, 30)], [33, 67, 100, 1001])
        cue = c.Cue(1, 33, 67, "试车")
        out, errors, _ = c.transform([cue], fps, [(0, 1)], False)
        self.assertFalse(errors)
        self.assertEqual(out, [c.Cue(1, 67, 100, "试车")])

    def test_framerate_mismatch_is_not_rounded_silently(self):
        self.assertEqual(self.run_cli("--fps", "30000/1001", "--clean", "-o", self.dst), 2)
        self.assertFalse(self.dst.exists())

    def test_negative_duration_overlap_and_order_are_reported(self):
        rows = [c.Cue(1, 120, 240, "甲"), c.Cue(2, 80, 100, "乙"), c.Cue(3, 240, 160, "丙")]
        _, errors, _ = c.transform(rows, Fraction(25), [], False)
        report = " ".join(errors)
        for word in ["顺序", "重叠", "晚于", "帧边界"]:
            self.assertIn(word, report)

    def test_empty_malformed_and_bad_utf8(self):
        for inp in [b"", b"\xff", b"2\n00:00:00,000 --> 00:00:01,000\nfoo",
                    b"1\n00:00:00,000 --> 00:00:01,000\n",
                    b"1\n00:00:00,000 --> 00:00:72,000\nfoo"]:
            self.src.write_bytes(inp)
            self.assertEqual(self.run_cli("--clean", "-o", self.dst), 2)
            self.assertFalse(self.dst.exists())

    def test_decimal_and_semantic_terms(self):
        text = "嗯，额定功率 75.5，额外补能。哦！版本 2.0"
        self.assertEqual(c.clean_line(text), "额定功率 75.5 额外补能 版本 2.0")
        self.assertFalse(list(c.text_warnings("全额 额外 额定 4.5 分")))
        for text in ["走了啊", "哦豁", "呃逆", "5,000", "A-B", "3:20", "<b>试车</b>"]:
            self.assertEqual(c.clean_line(text), text)
            self.assertTrue(list(c.text_warnings(text)), text)

    def test_embedded_filler_is_flagged_without_losing_content(self):
        for text in ["额这条路", "嗯好", "走了啊"]:
            self.assertEqual(c.clean_line(text), text)
            self.assertTrue(list(c.text_warnings(text)))
        self.assertFalse(list(c.text_warnings("额外时间和额定参数")))

    def test_filler_only_stays_for_review(self):
        self.src.write_text("1\n00:00:00,000 --> 00:00:01,000\n嗯\n", encoding="utf-8")
        self.assertEqual(self.run_cli("--clean", "-o", self.dst), 1)
        self.assertEqual(c.load_srt(self.dst), c.load_srt(self.src))


if __name__ == "__main__":
    unittest.main()
