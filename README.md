# Caption Cut Audit

Check a delivered SRT against the timeline you actually intended. Supply the
source SRT, an independently recorded list of kept millisecond ranges, and the
delivered SRT. The checker projects clipped cues onto the edited timeline and
flags dropped/extra text occurrences, timing shifts and cues beyond the cut's
duration. No dependencies beyond Python 3.10+, no network and no file changes.

    python3 caption_cut_audit.py examples/source.srt examples/cut.json examples/delivery.srt
    python3 -B -m unittest discover -s tests -v

The optional integration test uses FFmpeg for a real SRT-only timestamp shift
and trim plus a wrong-origin control. It skips if FFmpeg is not installed.

Each range in `{"keep_ms":[[5000,7000],[1000,3000]]}` is a half-open interval
`[start,end)` on the original timeline. Its position in the list determines
destination order. Ranges concatenate from zero without gaps at 1× speed.
Repeated or overlapping source ranges intentionally repeat content in the cut;
source cues reaching a cut boundary are clipped, and each nonempty intersection
stays a separate cue (no merging). Overlapping cues stay independent. Use the
same millisecond time origin in the plan and source; this is not an SMPTE/frame
timecode or drop-frame converter.

Standard UTF-8 SRT numeric indices, timestamp arrows and nonempty text are
required. Indices and block order are ignored; line endings and an initial
UTF-8 BOM are normalized. Exact case-sensitive cue text is preserved, including
line breaks, markup and spaces. Repeated equal text is compared by sorted
(start, end); this intentionally does not guess a different pairing for
overlapping duplicate cues. Editor text changes and cue merges/splits are
reported as differences. Empty caption files are allowed (including cuts
whose retained intervals correctly contain no caption).

`--tolerance-ms N` permits a per-endpoint difference of N integer milliseconds
for matched text. It does not excuse going beyond the cut duration. The JSON
report counts mismatches without printing caption text. Exit 0 matches, 1
difference, 2 invalid input.

This is a post-edit contract, not a subtitle editor, auto-resync, transcriber,
renderer or check of audio/frame alignment. Its result depends on an accurate
source and cut plan. For format background see the [Library of Congress SubRip
description](https://www.loc.gov/preservation/digital/formats/fdd/fdd000569.shtml).
