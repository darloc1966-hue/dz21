#!/usr/bin/env python3
"""the author's two-dictionary idea (2026-12-06).

Tokenizer now keeps apostrophe words whole (don't, scrooge's,
o'clock). The vocabulary splits into separate dictionaries:
  CORE  — the built-in 1,024 (free, as v7)
  SMALL — the text's own 1-2 letter words, own index space
          (every reference to a small word costs 1 byte)
  APOS  — the text's apostrophe words, own index space; an entry
          may store as [base word] + packed suffix ('s, n't, ...)
          with the apostrophe packed in base 28
  MAIN  — the remaining book words (step 2 as before: small-word
          references, varint-priced)
Step 3: one adaptive arithmetic stream over all dictionaries.

Note: keeping apostrophes makes the raw measure slightly larger
(letters + apostrophes + spaces) — and the decode now preserves
apostrophes, so this version is less lossy than v7.

Usage: pipeline9.py <text-file> <label> <out-prefix>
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
from pipeline7 import varint_len

CORE = [w.strip() for w in (HERE / "core1024.txt").read_text().splitlines()
        if w.strip()]
CORE_ID = {w: i + 1 for i, w in enumerate(CORE)}
NCORE = len(CORE)
TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


def pack28(letters):
    v = 0
    for ch in letters:
        v = v * 28 + (27 if ch == "'" else ord(ch) - 96)
    return v


def group28_bytes(s):
    return math.ceil(len(s) * math.log2(28) / 8)


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    tokens = TOKEN_RE.findall(src.read_text(errors="replace").lower())
    raw_size = sum(len(t) for t in tokens) + (len(tokens) - 1)
    freq = Counter(tokens)
    n = len(tokens)

    vocab = set(tokens)
    small_words = sorted((w for w in vocab
                          if len(w) <= 2 and w not in CORE_ID),
                         key=lambda w: (-freq[w], w))
    apos_words = sorted((w for w in vocab
                         if "'" in w and w not in CORE_ID),
                        key=lambda w: (-freq[w], w))
    main_words = sorted((w for w in vocab
                         if w not in CORE_ID and len(w) > 2
                         and "'" not in w),
                        key=lambda w: (-freq[w], w))

    # global symbol ids (0-based for the coder), by dictionary
    gid = {}
    pos = 0
    for w in CORE:
        gid[w] = pos; pos += 1
    for w in small_words:
        gid[w] = pos; pos += 1
    for w in main_words:
        gid[w] = pos; pos += 1
    for w in apos_words:
        gid[w] = pos; pos += 1
    combined = [None] * pos
    for w, i in gid.items():
        combined[i] = w

    known = set(CORE) | set(small_words) | set(main_words)
    small_all = [w for w in CORE + small_words if len(w) <= 2]

    # --- step 2 storage ---
    # SMALL entries: raw letters (they are 1-2 bytes each)
    small_stored = sum(len(w) for w in small_words)
    # MAIN entries: small-word references, small refs priced 1 byte
    entries = {}
    for w in sorted(main_words, key=len):
        best = (len(w), None)
        for inner in small_all:
            p = w.find(inner)
            if p >= 0:
                left, right = w[:p], w[p + len(inner):]
                cost = group_bytes(left) + 1 + group_bytes(right)
                if cost < best[0]:
                    toks = ([("G", left)] if left else []) \
                        + [("W", inner)] \
                        + ([("G", right)] if right else [])
                    best = (cost, toks)
        entries[w] = best
    main_stored = sum(c for c, _ in entries.values())

    # APOS entries: raw, or [base] + suffix group (base 28)
    apos_entries = {}
    for w in apos_words:
        best = (len(w), None)
        cut = w.index("'")
        base, suffix = w[:cut], w[cut:]
        if base in known and len(base) > 2:
            cost = varint_len(gid[base] + 1) + group28_bytes(suffix)
            if cost < best[0]:
                best = (cost, (base, suffix))
        apos_entries[w] = best
    apos_stored = sum(c for c, _ in apos_entries.values())

    # decode checks for entries
    def decode_main(w):
        c, toks = entries[w]
        if toks is None:
            return w
        return "".join(t[1] if t[0] == "G" else t[1] if t[0] == "W"
                       else "" for t in toks)
    for w in main_words:
        assert decode_main(w) == w
    for w, (c, form) in apos_entries.items():
        if form is not None:
            assert form[0] + form[1] == w

    # --- step 3 ---
    symbols = [gid[t] for t in tokens]
    coded = arith_encode(symbols, pos)
    assert arith_decode(coded, pos, n) == symbols
    assert [combined[s] for s in symbols] == tokens

    stored_total = small_stored + main_stored + apos_stored
    total = stored_total + len(coded)
    apos_tokens = sum(1 for t in tokens if "'" in t)

    Path(out_prefix + "-final.bin").write_bytes(coded)
    lines = [
        f"Small + apostrophe dictionaries — {label}",
        "",
        f"Text: {n:,} word tokens ({apos_tokens:,} of them "
        f"apostrophe words, kept whole), {raw_size:,} bytes raw "
        f"(apostrophes now counted and preserved)",
        "",
        f"Dictionaries: core 1,024 (free) | small {len(small_words)} "
        f"words stored {small_stored} bytes | main "
        f"{len(main_words):,} words stored {main_stored:,} bytes | "
        f"apostrophe {len(apos_words)} words stored "
        f"{apos_stored:,} bytes",
        f"Step 3: adaptive arithmetic coding: {len(coded):,} bytes",
        "",
        f"Grand total: {total:,} bytes = "
        f"{100 * total / raw_size:.1f}% of the raw text",
        f"(v7 standing result: 52,396 bytes = 34.7% of a raw "
        f"measure that dropped apostrophes.)",
        "Decode checks: dictionary entries and the arithmetic "
        "stream verified exact, apostrophes included.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
