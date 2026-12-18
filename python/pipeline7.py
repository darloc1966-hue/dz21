#!/usr/bin/env python3
"""Suggestions 4 then 1, as the author ordered (2026-12-06).

Stage A (suggestion 4): the array is ordered by FREQUENCY, and the
references stored inside step-2 entries are variable-length
(varint), so a reference to a common small word costs 1 byte
instead of a flat 2.

Stage B (suggestion 1): an ADMISSION TEST for the array. A word
earns an index only if it pays; words that fail are not in the
array and ride in the step-3 stream as literal letter groups
(an escape symbol, the letters, an end-of-word symbol, all
arithmetic-coded). Small words (1-2 letters) are always admitted —
step 2 needs them as building blocks. Several admission rules are
measured; the report shows each and keeps the best.

Steps otherwise as v4: step 2 small-word references, step 3
adaptive arithmetic coding. Usage: pipeline7.py <file> <label> <out>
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
from pipeline2 import group_bytes
from pipeline5 import arith_decode, arith_encode


def varint_len(v):
    n = 1
    while v >= 128:
        v >>= 7
        n += 1
    return n


def build_storage_freq(array_freq):
    """Step 2 with varint-priced references. array_freq is the
    frequency-ordered array; a word's index is its position + 1."""
    rank = {w: i + 1 for i, w in enumerate(array_freq)}
    small = [w for w in array_freq if len(w) <= 2]
    entries = {}
    for w in sorted(array_freq, key=len):
        best = (len(w), None)
        if len(w) > 2:
            for inner in small:
                pos = w.find(inner)
                if pos >= 0:
                    left, right = w[:pos], w[pos + len(inner):]
                    cost = (group_bytes(left) + varint_len(rank[inner])
                            + group_bytes(right))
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

    for w in array_freq:
        assert decode_entry(w) == w, f"array decode failed: {w}"
    return entries


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    tokens = re.findall(r"[a-z]+", src.read_text(errors="replace").lower())
    raw_size = sum(len(t) for t in tokens) + (len(tokens) - 1)
    freq = Counter(tokens)
    n = len(tokens)

    array_freq = sorted(set(tokens), key=lambda w: (-freq[w], w))
    entries = build_storage_freq(array_freq)
    entry_cost = {w: c for w, (c, _) in entries.items()}
    array_stored_A = sum(entry_cost.values())
    array_raw = sum(len(w) for w in array_freq)

    # ---- Stage A: everyone indexed, arithmetic step 3 ----
    wid = {w: i for i, w in enumerate(array_freq)}
    symbols_A = [wid[t] for t in tokens]
    coded_A = arith_encode(symbols_A, len(array_freq))
    assert arith_decode(coded_A, len(array_freq), n) == symbols_A
    total_A = array_stored_A + len(coded_A)

    # ---- Stage B: admission test ----
    def run_admission(admitted):
        admitted = set(admitted)
        aid = {w: i for i, w in enumerate(
            sorted(admitted, key=lambda w: (-freq[w], w)))}
        A = len(aid)
        ESC, EOW = A, A + 27
        letter0 = A + 1
        symbols = []
        for t in tokens:
            if t in aid:
                symbols.append(aid[t])
            else:
                symbols.append(ESC)
                symbols.extend(letter0 + (ord(c) - 97) for c in t)
                symbols.append(EOW)
        coded = arith_encode(symbols, A + 28)
        back = arith_decode(coded, A + 28, len(symbols))
        assert back == symbols
        # expand and verify tokens
        rev = {i: w for w, i in aid.items()}
        out, i = [], 0
        while i < len(back):
            s = back[i]
            if s == ESC:
                j = i + 1
                word = []
                while back[j] != EOW:
                    word.append(chr(back[j] - letter0 + 97))
                    j += 1
                out.append("".join(word))
                i = j + 1
            else:
                out.append(rev[s])
                i += 1
        assert out == tokens, "stage B token check failed"
        stored = sum(entry_cost[w] for w in admitted)
        return stored, len(coded), stored + len(coded)

    small_words = {w for w in array_freq if len(w) <= 2}
    variants = {}
    for T in (2, 3):
        admitted = small_words | {w for w in array_freq if freq[w] >= T}
        variants[f"used {T}+ times"] = run_admission(admitted)
    # costed rule: indexed route vs literal route, estimated in bits
    admitted = set(small_words)
    for w in array_freq:
        if len(w) <= 2:
            continue
        f = freq[w]
        indexed_bits = entry_cost[w] * 8 + f * (-math.log2(f / n))
        literal_bits = f * (10 + 4.2 * len(w))
        if indexed_bits < literal_bits:
            admitted.add(w)
    variants["costed test"] = run_admission(admitted)

    best_name = min(variants, key=lambda k: variants[k][2])
    b_stored, b_coded, b_total = variants[best_name]

    lines = [
        f"Suggestions 4 then 1 — {label}",
        "",
        f"Text: {n:,} word tokens, {raw_size:,} bytes raw",
        "",
        f"Stage A (suggestion 4 — frequency-ordered array, varint "
        f"references in step 2):",
        f"        array stored {array_raw:,} -> {array_stored_A:,} bytes",
        f"        step 3 arithmetic: {len(coded_A):,} bytes",
        f"        total {total_A:,} bytes = "
        f"{100 * total_A / raw_size:.1f}%",
        "",
        f"Stage B (suggestion 1 — admission test), measured variants:",
    ]
    for name, (st, cd, tot) in variants.items():
        lines.append(f"        {name:<16} array {st:,} + stream {cd:,} "
                     f"= {tot:,} bytes ({100 * tot / raw_size:.1f}%)")
    lines += [
        f"        best: {best_name}",
        "",
        f"Grand total (best stage B): {b_total:,} bytes = "
        f"{100 * b_total / raw_size:.1f}% of the raw text",
        f"(v4 standing result was 57,755 bytes = 38.3%.)",
        "Decode checks: array entries and both stage streams "
        "verified exact.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
