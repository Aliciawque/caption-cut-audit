"""Audit an edited SRT against an explicit millisecond cut plan."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

STAMP = r"([0-9]{2,6}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
TIMING = re.compile(f"{STAMP} --> {STAMP}")
MAX_BYTES = 4 * 1024 * 1024
MAX_CUES = 20000

def read(path):
    if not path.is_file():
        raise ValueError("input must be a regular file")
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("input exceeds 4 MiB")
    return data.decode("utf-8-sig")

def millis(fields):
    hours, minutes, seconds, fraction = map(int, fields)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + fraction

def parse_srt(data):
    data = data.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not data.strip():
        return []
    blocks = re.split(r"\n[ \t]*\n(?:[ \t]*\n)*", data)
    if len(blocks) > MAX_CUES:
        raise ValueError("too many SRT cues")
    cues = []
    for i, block in enumerate(blocks, 1):
        lines = block.split("\n")
        if len(lines) < 3 or not re.fullmatch(r"[0-9]{1,9}", lines[0]):
            raise ValueError(f"cue {i}: expected cue number, time range and text")
        match = TIMING.fullmatch(lines[1])
        if not match:
            raise ValueError(f"cue {i}: unsupported SRT time range")
        start, end = millis(match.groups()[:4]), millis(match.groups()[4:])
        if end <= start or not any(s.strip() for s in lines[2:]):
            raise ValueError(f"cue {i}: empty text or nonpositive duration")
        cues.append((start, end, "\n".join(lines[2:])))
    return cues

def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate cut-plan field")
        result[key] = value
    return result

def parse_plan(data):
    plan = json.loads(data, object_pairs_hook=unique_pairs)
    if type(plan) is not dict or set(plan) != {"keep_ms"}:
        raise ValueError("expected an object containing keep_ms")
    keep = plan["keep_ms"]
    if type(keep) is not list or not 1 <= len(keep) <= 256:
        raise ValueError("expected 1–256 keep ranges")
    for i, row in enumerate(keep, 1):
        if (type(row) is not list or len(row) != 2
                or any(type(v) is not int for v in row)
                or not 0 <= row[0] < row[1] <= 3_600_000_000_000):
            raise ValueError(f"keep range {i}: expected increasing integer milliseconds")
    return keep

def project(source, keep):
    output = []
    offset = 0
    for lo, hi in keep:
        for start, end, text in source:
            clipped_start, clipped_end = max(start, lo), min(end, hi)
            if clipped_start < clipped_end:
                if len(output) == MAX_CUES:
                    raise ValueError("projection exceeds 20000 cues")
                output.append((offset + clipped_start - lo, offset + clipped_end - lo, text))
        offset += hi - lo
    return output, offset

def audit(expected, actual, duration, tolerance):
    # Match duplicate or reordered cue numbers by text and sorted timing, not
    # SRT block IDs. Do not silently accept a missing or extra text occurrence.
    exp, got = defaultdict(list), defaultdict(list)
    for side, cues in ((exp, expected), (got, actual)):
        for start, end, text in cues:
            side[text].append((start, end))
    missing = extra = mismatch = 0
    worst = 0
    for text in exp.keys() | got.keys():
        left, right = sorted(exp[text]), sorted(got[text])
        missing += max(0, len(left) - len(right))
        extra += max(0, len(right) - len(left))
        # When multiplicity differs the group has already failed; avoid
        # overstating timing mismatches by pairing unrelated occurrences.
        if len(left) == len(right):
            for (xs, xe), (ys, ye) in zip(left, right):
                delta = max(abs(xs - ys), abs(xe - ye))
                worst = max(worst, delta)
                mismatch += delta > tolerance
    outside = sum(end > duration for _, end, _ in actual)
    return {
        "pass": (not (missing or extra or mismatch or outside)),
        "duration_ms": duration, "tolerance_ms": tolerance,
        "expected_cues": len(expected), "delivered_cues": len(actual),
        "missing_text_occurrences": missing, "extra_text_occurrences": extra,
        "timing_mismatches": mismatch, "worst_paired_endpoint_delta_ms": worst,
        "cues_past_delivery_end": outside,
    }

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("delivery", type=Path)
    parser.add_argument("--tolerance-ms", type=int, default=0)
    args = parser.parse_args(argv)
    if not 0 <= args.tolerance_ms <= 1000:
        parser.error("--tolerance-ms must be 0..1000")
    try:
        source = parse_srt(read(args.source))
        keep = parse_plan(read(args.plan))
        actual = parse_srt(read(args.delivery))
        expected, duration = project(source, keep)
        report = audit(expected, actual, duration, args.tolerance_ms)
    except (ValueError, OSError, RecursionError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(not report["pass"])

if __name__ == "__main__":
    raise SystemExit(main())
