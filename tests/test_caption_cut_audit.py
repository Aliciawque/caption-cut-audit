import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
CLI = [sys.executable, "-B", str(ROOT / "caption_cut_audit.py")]

def cue(start, end, text="caption"):
    return f"1\n00:00:{start//1000:02},{start%1000:03} --> 00:00:{end//1000:02},{end%1000:03}\n{text}\n"

class GateTests(unittest.TestCase):
    def invoke(self, source, plan, delivery, *opts):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / file for file in ("source.srt", "plan.json", "delivery.srt")]
            for path, contents in zip(paths, (source, plan, delivery)):
                path.write_bytes(contents.encode("utf-8"))
            p = subprocess.run(CLI + list(map(str, paths)) + list(opts), capture_output=True, text=True)
            return p.returncode, json.loads(p.stdout) if p.stdout else None

    def test_demo(self):
        p = subprocess.run(CLI + [str(EX / f) for f in ("source.srt", "cut.json", "delivery.srt")], capture_output=True, text=True)
        self.assertEqual((p.returncode, json.loads(p.stdout)["delivered_cues"]), (0, 4))

    def test_boundary_and_empty(self):
        self.assertEqual(self.invoke(cue(1000,2000), '{"keep_ms":[[2000,4000]]}', "")[0], 0)

    def test_split_clip_repeat_and_reorder(self):
        out = cue(0,500) + "\n" + cue(1500,2000) + "\n" + cue(2000,2500)
        self.assertEqual(self.invoke(cue(1500,3500), '{"keep_ms":[[3000,4000],[1000,2000],[3000,4000]]}', out)[0], 0)

    def test_missing_and_extra_counts(self):
        rc, result = self.invoke(cue(1000,2000,"alpha"), '{"keep_ms":[[0,4000]]}', cue(1000,2000,"beta"))
        self.assertEqual((rc, result["missing_text_occurrences"], result["extra_text_occurrences"]), (1,1,1))

    def test_tolerance_inclusive(self):
        args = (cue(1000,2000), '{"keep_ms":[[0,4000]]}', cue(1020,2020))
        self.assertEqual(self.invoke(*args, "--tolerance-ms", "19")[0], 1)
        self.assertEqual(self.invoke(*args, "--tolerance-ms", "20")[0], 0)

    def test_tolerance_cannot_extend_delivery(self):
        rc, result = self.invoke(cue(1000,2000), '{"keep_ms":[[0,2000]]}', cue(1000,2001), "--tolerance-ms", "10")
        self.assertEqual((rc, result["timing_mismatches"], result["cues_past_delivery_end"]), (1,0,1))

    def test_crlf_bom_multilingual_multiline(self):
        original = "\ufeff"+cue(1000,2000,"鱼\n泳").replace("\n","\r\n")
        out = cue(1000,2000,"鱼\n泳")
        self.assertEqual(self.invoke(original, '{"keep_ms":[[0,4000]]}',out)[0], 0)

    def test_reject_bad_plan_or_srt(self):
        for plan in ('{"keep_ms":[[0,true]]}', '{"keep_ms":[[3,2]]}', '{"keep_ms":[[0,1]],"keep_ms":[[0,2]]}'):
            with self.subTest(plan=plan):
                self.assertEqual(self.invoke("",plan,"")[0],2)
        self.assertEqual(self.invoke("not SRT",'{"keep_ms":[[0,5]]}',"")[0],2)

    def test_same_text_counts_not_deduplicated(self):
        out = cue(0,500)
        rc, result = self.invoke(cue(1000,1500), '{"keep_ms":[[1000,2000],[1000,2000]]}',out)
        self.assertEqual((rc,result["missing_text_occurrences"]), (1,1))

    def test_missing_file_is_an_input_error(self):
        p = subprocess.run(CLI + [str(EX / f) for f in ("absent.srt", "cut.json", "delivery.srt")], capture_output=True, text=True)
        self.assertEqual(p.returncode,2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "optional native FFmpeg integration")
    def test_actual_ffmpeg_trim_and_wrong_origin(self):
        original = cue(1500,2000,"stay 1") + "\n" + cue(2400,2700,"stay 2") + "\n" + cue(4000,4200,"after cut")
        plan = '{"keep_ms":[[1000,3000]]}'
        def export(offset, duration):
            args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "srt",
                    "-itsoffset", str(offset), "-i", "pipe:0", "-t", str(duration),
                    "-c:s", "srt", "-f", "srt", "pipe:1"]
            return subprocess.run(args, input=original, capture_output=True, text=True, check=True).stdout
        correct = export(-1, 2)
        rc, result = self.invoke(original, plan, correct)
        self.assertEqual((rc, result["delivered_cues"], result["worst_paired_endpoint_delta_ms"]), (0,2,0))
        wrong = export(0, 3)
        rc, result = self.invoke(original, plan, wrong)
        self.assertEqual((rc, result["timing_mismatches"], result["worst_paired_endpoint_delta_ms"]), (1,2,1000))
