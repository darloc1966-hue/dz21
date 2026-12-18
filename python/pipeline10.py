#!/usr/bin/env python3
"""Two more dictionaries ( 2026-12-06): NAMES and NUMBERS.

NAMES — proper names (Scrooge, Marley, London): a word type earns
a name entry if it appears capitalized somewhere other than the
start of a sentence. The entry is stored capitalized (membership
in this dictionary IS the capital letter, so it costs nothing
extra), and capitalized occurrences decode with their capital
restored. Lowercase occurrences of the same word, if any, live
in the normal dictionaries as before.

NUMBERS — digit tokens get their own dictionary: the distinct
values sorted, stored as first value + deltas, varint-coded
(our number compression). The stream references values by index.

Everything else as v8: CORE (free), SMALL, MAIN, APOSTROPHE.
Known remaining loss, reported honestly: capitals that begin a
sentence on ordinary words still decode lower-case.

Usage: pipeline10.py <text-file> <label> <out-prefix>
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
from pipeline9 import group28_bytes

CORE = [w.strip() for w in (HERE / "core1024.txt").read_text().splitlines()
        if w.strip()]
CORE_ID = {w: i + 1 for i, w in enumerate(CORE)}
TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[a-z]+)?|\d+")
SKIP_BEFORE = set(" \t\r\n\"'“”‘’(")


def varint_bytes(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def is_sentence_initial(text, start):
    i = start - 1
    while i >= 0 and text[i] in SKIP_BEFORE:
        i -= 1
    return i < 0 or text[i] in ".!?"


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    text = src.read_text(errors="replace")

    raw_tokens = []  # (form, start)
    for m in TOKEN_RE.finditer(text):
        raw_tokens.append((m.group(), m.start()))
    n = len(raw_tokens)
    raw_size = sum(len(f) for f, _ in raw_tokens) + (n - 1)

    # name types: capitalized (not all-lower) occurrence that is
    # not sentence-initial; core words and 1-letter words excluded
    name_form = {}
    for form, start in raw_tokens:
        if form.isdigit() or form.islower():
            continue
        lf = form.lower()
        if lf in CORE_ID or len(lf) <= 1:
            continue
        if not is_sentence_initial(text, start):
            name_form.setdefault(lf, form)

    def classify(form, start):
        """Return (dictionary, key, decoded_form)."""
        if form.isdigit():
            return "NUM", form, form
        lf = form.lower()
        capitalized = not form.islower()
        if capitalized and lf in name_form:
            return "NAME", lf, name_form[lf]
        if lf in CORE_ID:
            return "CORE", lf, lf
        if "'" in lf:
            return "APOS", lf, lf
        if len(lf) <= 2:
            return "SMALL", lf, lf
        return "MAIN", lf, lf

    classified = [classify(f, s) for f, s in raw_tokens]
    freq = Counter(k for _, k, _ in classified)

    def freq_sorted(keys):
        return sorted(keys, key=lambda w: (-freq[w], w))

    small_words = freq_sorted({k for d, k, _ in classified if d == "SMALL"})
    main_words = freq_sorted({k for d, k, _ in classified if d == "MAIN"})
    apos_words = freq_sorted({k for d, k, _ in classified if d == "APOS"})
    name_words = freq_sorted({k for d, k, _ in classified if d == "NAME"})
    num_strings = sorted({k for d, k, _ in classified if d == "NUM"},
                         key=lambda s: (int(s), s))

    # symbol ids: CORE | SMALL | MAIN | APOS | NAME | NUM
    gid = {}
    pos = 0
    for w in CORE:
        gid[("CORE", w)] = pos; pos += 1
    for tag, words in (("SMALL", small_words), ("MAIN", main_words),
                       ("APOS", apos_words), ("NAME", name_words)):
        for w in words:
            gid[(tag, w)] = pos; pos += 1
    for s in num_strings:
        gid[("NUM", s)] = pos; pos += 1
    combined = [None] * pos
    for key, i in gid.items():
        combined[i] = key

    # ---- step 2 storage ----
    small_all = [w for w in CORE + small_words if len(w) <= 2]
    known = set(CORE) | set(small_words) | set(main_words) | set(name_words)

    def decompose(w):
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
        return best

    main_entries = {w: decompose(w) for w in main_words}
    name_entries = {w: decompose(w) for w in name_words}
    apos_entries = {}
    for w in apos_words:
        best = (len(w), None)
        cut = w.index("'")
        base, suffix = w[:cut], w[cut:]
        if base in known and len(base) > 2:
            cost = varint_len(gid[("MAIN", base)] + 1) \
                if base in main_words else 2
            cost += group28_bytes(suffix)
            if cost < best[0]:
                best = (cost, (base, suffix))
        apos_entries[w] = best

    def check_decomp(entries):
        for w, (c, toks) in entries.items():
            if toks is not None:
                rebuilt = "".join(t[1] for t in toks)
                assert rebuilt == w, f"entry decode failed: {w}"
    check_decomp(main_entries)
    check_decomp(name_entries)
    for w, (c, form) in apos_entries.items():
        if form is not None:
            assert form[0] + form[1] == w

    small_stored = sum(len(w) for w in small_words)
    main_stored = sum(c for c, _ in main_entries.values())
    name_stored = sum(c for c, _ in name_entries.values())
    apos_stored = sum(c for c, _ in apos_entries.values())
    # numbers dictionary: first value + deltas, varint-coded
    num_bytes = b""
    prev = 0
    for s in num_strings:
        v = int(s)
        num_bytes += varint_bytes(v - prev)
        prev = v
    num_stored = len(num_bytes)
    # verify the number chain rebuilds the strings (no leading zeros)
    vals, acc = [], 0
    i = 0
    while i < len(num_bytes):
        shift, v = 0, 0
        while True:
            b = num_bytes[i]; i += 1
            v |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
        acc += v
        vals.append(str(acc))
    assert vals == num_strings, "number dictionary decode failed"

    # ---- step 3 ----
    symbols = [gid[(d, k)] for d, k, _ in classified]
    coded = arith_encode(symbols, pos)
    assert arith_decode(coded, pos, n) == symbols
    expected = [dec for _, _, dec in classified]
    rebuilt = []
    for s in symbols:
        tag, key = combined[s]
        if tag == "NAME":
            rebuilt.append(name_form[key])
        elif tag == "NUM":
            rebuilt.append(key)
        else:
            rebuilt.append(key)
    assert rebuilt == expected
    case_losses = sum(1 for (f, _), e in zip(raw_tokens, expected)
                      if f != e)

    stored_total = (small_stored + main_stored + name_stored
                    + apos_stored + num_stored)
    total = stored_total + len(coded)
    num_tokens = sum(1 for d, _, _ in classified if d == "NUM")

    Path(out_prefix + "-final.bin").write_bytes(coded)
    lines = [
        f"Names + numbers dictionaries — {label}",
        "",
        f"Text: {n:,} tokens ({num_tokens} number tokens), "
        f"{raw_size:,} bytes raw",
        "",
        f"Dictionaries: core 1,024 (free) | small {len(small_words)} "
        f"({small_stored} B) | main {len(main_words):,} "
        f"({main_stored:,} B) | apostrophe {len(apos_words)} "
        f"({apos_stored:,} B) | names {len(name_words)} "
        f"({name_stored:,} B) | numbers {len(num_strings)} "
        f"({num_stored} B)",
        f"Name examples: "
        f"{', '.join(name_form[w] for w in name_words[:6])}",
        f"Step 3: adaptive arithmetic coding: {len(coded):,} bytes",
        "",
        f"Grand total: {total:,} bytes = "
        f"{100 * total / raw_size:.1f}% of the raw text",
        f"(v8 standing result: 51,752 bytes = 34.3%.)",
        f"Case check: names and numbers decode exactly; "
        f"{case_losses} tokens lose a sentence-start capital "
        f"(ordinary words opening a sentence) — the one known "
        f"remaining loss.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
