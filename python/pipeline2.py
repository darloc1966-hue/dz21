#!/usr/bin/env python3
"""the author's three-step pipeline, generalized (2026-12-06).

Same three steps as pipeline.py, with a faster starts search
(single greedy pass) so it scales to book-size vocabularies.
Usage: pipeline2.py <text-file> <label> <out-prefix>
Writes <out-prefix>-report.txt and <out-prefix>-final.bin beside
the input file's folder (paths given in full).
"""

import math
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
sys.path.insert(0, str(HERE))
from dict_encode2 import ENDINGS, decode_ending, stem_candidates


def pack(letters):
    v = 0
    for ch in letters:
        v = v * 27 + (ord(ch) - 96)
    return v


def unpack(v):
    out = []
    while v > 0:
        v, r = divmod(v, 27)
        out.append(chr(r + 96))
    return "".join(reversed(out))


def group_bytes(letters):
    return math.ceil(len(letters) * math.log2(27) / 8)


def build_storage(array):
    word_set = set(array)
    by_len = sorted(array, key=len)

    def base_form(word):
        best = (len(word), None)
        for inner in by_len:
            if len(inner) >= len(word):
                break
            pos = word.find(inner)
            if pos >= 0:
                left, right = word[:pos], word[pos + len(inner):]
                cost = len(left) + 2 + len(right)
                if cost < best[0]:
                    toks = ([("G", left)] if left else []) + [("W", inner)] \
                        + ([("G", right)] if right else [])
                    best = (cost, toks)
        for ending in ENDINGS:
            for stem in stem_candidates(word, ending):
                if (stem in word_set and stem != word and len(stem) > 2
                        and decode_ending(stem, ending) == word):
                    if 3 < best[0]:
                        best = (3, [("E", stem, ending)])
        return best

    best = {w: base_form(w) for w in array}

    counts = Counter()
    for w in array:
        for L in range(2, len(w)):
            counts[w[:L]] += 1
    candidates = sorted((s for s, c in counts.items()
                         if c >= 2 and s not in word_set),
                        key=lambda s: -counts[s])
    starts = set()
    starts_cost = 0
    for s in candidates:
        gain, affected = 0, []
        for w in array:
            if w.startswith(s) and len(w) > len(s):
                rest = w[len(s):]
                if rest in word_set:
                    cand = (4, [("S", s), ("W", rest)])
                elif rest:
                    cand = (2 + group_bytes(rest), [("S", s), ("G", rest)])
                else:
                    continue
                if cand[0] < best[w][0]:
                    gain += best[w][0] - cand[0]
                    affected.append((w, cand))
        if gain > len(s):
            starts.add(s)
            starts_cost += len(s)
            for w, cand in affected:
                best[w] = cand

    entries = {w: toks for w, (_, toks) in best.items()}

    def decode_entry(w):
        toks = entries[w]
        if toks is None:
            return w
        out = []
        for t in toks:
            if t[0] in ("G", "S"):
                out.append(t[1])
            elif t[0] == "W":
                out.append(decode_entry(t[1]))
            else:
                out.append(decode_ending(decode_entry(t[1]), t[2]))
        return "".join(out)

    for w in array:
        assert decode_entry(w) == w, f"array decode failed: {w}"
    stored = starts_cost + sum(c for c, _ in best.values())
    return entries, starts, stored


def zigzag_varint(n):
    u = 2 * n if n >= 0 else -2 * n - 1
    out = bytearray()
    while True:
        b = u & 0x7F
        u >>= 7
        if u:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def varint_decode(data):
    nums, u, shift = [], 0, 0
    for b in data:
        u |= (b & 0x7F) << shift
        if b & 0x80:
            shift += 7
        else:
            nums.append(-(u + 1) // 2 if u % 2 else u // 2)
            u, shift = 0, 0
    return nums


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    tokens = re.findall(r"[a-z]+", src.read_text(errors="replace").lower())
    raw_size = sum(len(t) for t in tokens) + (len(tokens) - 1)
    freq = Counter(tokens)

    vocab = {t for t in tokens if len(t) > 2}
    array_alpha = sorted(vocab)
    array_freq = sorted(vocab, key=lambda w: (-freq[w], w))

    entries, starts, array_stored = build_storage(array_alpha)
    array_raw = sum(len(w) for w in array_alpha)
    n_decomp = sum(1 for e in entries.values() if e is not None)

    def make_stream(array):
        index = {w: i + 1 for i, w in enumerate(array)}
        stream = [-index[t] if len(t) > 2 else pack(t) for t in tokens]
        model = sum(2 if s < 0 else group_bytes(unpack(s)) for s in stream)
        return stream, model

    stream_a, model = make_stream(array_alpha)
    stream_f, _ = make_stream(array_freq)
    final_a = b"".join(zigzag_varint(s) for s in stream_a)
    final_f = b"".join(zigzag_varint(s) for s in stream_f)
    assert varint_decode(final_a) == stream_a
    assert varint_decode(final_f) == stream_f

    def decode_stream(stream, array):
        return [array[-s - 1] if s < 0 else unpack(s) for s in stream]
    assert decode_stream(stream_a, array_alpha) == tokens
    assert decode_stream(stream_f, array_freq) == tokens

    Path(out_prefix + "-final.bin").write_bytes(final_f)
    lines = [
        f"the author's three-step pipeline — {label}",
        "",
        f"Text: {len(tokens):,} word tokens, {raw_size:,} bytes raw",
        "",
        f"Step 1: array from the text itself — {len(array_alpha)} unique "
        f"words over 2 letters",
        f"Step 2: array stored with our compression: {array_raw:,} bytes "
        f"raw -> {array_stored:,} bytes ({n_decomp} of {len(array_alpha)} "
        f"entries decomposed, {len(starts)} indexed starts)",
        f"        text as signed number stream: {model:,} bytes (byte model)",
        f"Step 3: number compression (zigzag varint) on the stream:",
        f"        alphabetical indexes: {len(final_a):,} bytes",
        f"        frequency-ordered indexes: {len(final_f):,} bytes",
        "",
        f"Grand total (stored array + step-3 stream, frequency order): "
        f"{array_stored + len(final_f):,} bytes = "
        f"{100 * (array_stored + len(final_f)) / raw_size:.1f}% of the "
        f"raw text",
        "Decode checks: array entries, varint stream, and stream -> text "
        "tokens all verified exact.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
