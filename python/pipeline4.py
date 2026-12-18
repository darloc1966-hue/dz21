#!/usr/bin/env python3
"""Pipeline v3 rules ( 2026-12-06).

Step 1: unique words only — every unique word indexed.
Step 2: SMALL WORDS — stored forms may reference only small whole
        words (his examples: a, it, be, at — words of 1-2 letters),
        sitting anywhere inside, with the leftover letters carried
        as packed groups. No starts table, no endings table.
Step 3: number compression (zigzag varint), alphabetical vs
        frequency-ordered indexes.

Usage: pipeline4.py <text-file> <label> <out-prefix>
"""

import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
sys.path.insert(0, str(HERE))
from pipeline2 import group_bytes, varint_decode, zigzag_varint

SMALL_MAX = 2  # a, it, be, at


def build_storage_small(array):
    small = [w for w in array if len(w) <= SMALL_MAX]
    entries = {}
    for w in sorted(array, key=len):
        best = (len(w), None)
        if len(w) > SMALL_MAX:
            for inner in small:
                pos = w.find(inner)
                if pos >= 0:
                    left, right = w[:pos], w[pos + len(inner):]
                    cost = group_bytes(left) + 2 + group_bytes(right)
                    if cost < best[0]:
                        toks = ([("G", left)] if left else []) \
                            + [("W", inner)] \
                            + ([("G", right)] if right else [])
                        best = (cost, toks)
        entries[w] = best

    def decode_entry(w):
        cost, toks = entries[w]
        if toks is None:
            return w
        return "".join(t[1] if t[0] == "G" else decode_entry(t[1])
                       for t in toks)

    for w in array:
        assert decode_entry(w) == w, f"array decode failed: {w}"
    stored = sum(c for c, _ in entries.values())
    n_decomp = sum(1 for _, t in entries.values() if t is not None)
    return entries, stored, n_decomp, small


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    tokens = re.findall(r"[a-z]+", src.read_text(errors="replace").lower())
    raw_size = sum(len(t) for t in tokens) + (len(tokens) - 1)
    freq = Counter(tokens)

    array_alpha = sorted(set(tokens))
    array_freq = sorted(set(tokens), key=lambda w: (-freq[w], w))

    entries, array_stored, n_decomp, small = build_storage_small(array_alpha)
    array_raw = sum(len(w) for w in array_alpha)

    def make_stream(array):
        index = {w: i + 1 for i, w in enumerate(array)}
        return [-index[t] for t in tokens]

    stream_a = make_stream(array_alpha)
    stream_f = make_stream(array_freq)
    model = 2 * len(stream_a)
    final_a = b"".join(zigzag_varint(s) for s in stream_a)
    final_f = b"".join(zigzag_varint(s) for s in stream_f)
    assert varint_decode(final_a) == stream_a
    assert varint_decode(final_f) == stream_f

    def decode_stream(stream, array):
        return [array[-s - 1] for s in stream]
    assert decode_stream(stream_a, array_alpha) == tokens
    assert decode_stream(stream_f, array_freq) == tokens

    Path(out_prefix + "-final.bin").write_bytes(final_f)
    lines = [
        f"the author's pipeline, v3 rules (small words) — {label}",
        "",
        f"Text: {len(tokens):,} word tokens, {raw_size:,} bytes raw",
        "",
        f"Step 1 (unique words only): array of {len(array_alpha):,} words",
        f"Step 2 (small words only): building blocks are the "
        f"{len(small)} words of 1-2 letters ({', '.join(small)})",
        f"        array stored {array_raw:,} bytes raw -> "
        f"{array_stored:,} bytes ({n_decomp} of {len(array_alpha):,} "
        f"entries decomposed)",
        f"        text as index stream: {model:,} bytes (byte model)",
        f"Step 3: number compression (zigzag varint):",
        f"        alphabetical indexes: {len(final_a):,} bytes",
        f"        frequency-ordered indexes: {len(final_f):,} bytes",
        "",
        f"Grand total (stored array + step-3 stream, frequency order): "
        f"{array_stored + len(final_f):,} bytes = "
        f"{100 * (array_stored + len(final_f)) / raw_size:.1f}% of the "
        f"raw text",
        "Decode checks: array entries, varint stream, and stream -> "
        "text tokens all verified exact.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
