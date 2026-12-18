#!/usr/bin/env python3
"""Common endings added to the author's dictionary encoding (2026-12-06).

A word may now also be stored as (stem word) + (ending), where the
ending comes from a small indexed endings table — (Word) + ing,
(Word) + ed, (Word) + es, etc. English spelling rules are applied
on decode and verified on encode:
- drop a silent 'e' before a vowel ending:  store + ed -> stored
- double a final consonant (CVC stems):     stop + ed -> stopped
- 'y' becomes 'ies':                        carry + ies -> carries

Combined with the anywhere-inside rule from dict_encode.py; each
word takes its cheapest form. Byte model: letter 1 byte, word
index 2 bytes, ending index 1 byte (the endings table is small).
Dataset: the 1,000-word dictionary (words.txt), self-contained —
stems must be dictionary words over 2 letters. Every word's stored
form is decoded back and checked.
"""

from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
WORDS_FILE = HERE.parent / "sorting-benchmark" / "words.txt"

ENDINGS = [
    "s", "es", "ed", "ing", "er", "est", "ly", "ness", "ment", "able",
    "ably", "ies", "tion", "al", "ity", "ic", "ist", "ism", "ize",
    "ise", "ous", "ive", "ful", "less",
]
ENDING_INDEX = {e: i + 1 for i, e in enumerate(ENDINGS)}
VOWELS = "aeiou"


def decode_ending(stem, ending):
    if ending == "ies":
        if stem.endswith("y"):
            return stem[:-1] + "ies"
        return None
    if ending[0] in VOWELS:
        if stem.endswith("e"):
            return stem[:-1] + ending
        if (len(stem) >= 3 and stem[-1] not in VOWELS + "wxy"
                and stem[-2] in VOWELS and stem[-3] not in VOWELS):
            return stem + stem[-1] + ending
    return stem + ending


def stem_candidates(word, ending):
    if not word.endswith(ending) or len(word) <= len(ending):
        return []
    base = word[:-len(ending)]
    cands = {base, base + "e"}
    if len(base) >= 2 and base[-1] == base[-2]:
        cands.add(base[:-1])
    if ending == "ies":
        cands.add(word[:-3] + "y")
    return [c for c in cands if c]


def main():
    words = sorted({w.strip() for w in WORDS_FILE.read_text().splitlines()
                    if w.strip()})
    word_set = set(words)
    index = {w: i + 1 for i, w in enumerate(words)}
    by_length = sorted(words, key=len)

    # entries[word] = ("raw",) | ("ref", left, inner, right)
    #               | ("end", stem, ending)
    entries = {}
    for w in by_length:
        best_cost, best = len(w), ("raw",)
        # anywhere-inside rule
        for cand in by_length:
            if len(cand) >= len(w):
                break
            pos = w.find(cand)
            if pos >= 0:
                cost = (len(w) - len(cand)) + 2
                if cost < best_cost:
                    best_cost = cost
                    best = ("ref", w[:pos], cand, w[pos + len(cand):])
        # stem + ending rule
        for ending in ENDINGS:
            for stem in stem_candidates(w, ending):
                if (stem in word_set and stem != w and len(stem) > 2
                        and decode_ending(stem, ending) == w):
                    cost = 2 + 1
                    if cost < best_cost:
                        best_cost = cost
                        best = ("end", stem, ending)
        entries[w] = best

    def entry_cost(w):
        e = entries[w]
        if e[0] == "raw":
            return len(w)
        if e[0] == "ref":
            return len(e[1]) + 2 + len(e[3])
        return 3

    def decode(w):
        e = entries[w]
        if e[0] == "raw":
            return w
        if e[0] == "ref":
            return e[1] + decode(e[2]) + e[3]
        return decode_ending(decode(e[1]), e[2])

    for w in words:
        assert decode(w) == w, f"decode failed: {w}"

    raw_total = sum(len(w) for w in words)
    enc_total = sum(entry_cost(w) for w in words)
    n_ref = sum(1 for w in words if entries[w][0] == "ref")
    n_end = sum(1 for w in words if entries[w][0] == "end")

    from collections import Counter
    ending_use = Counter(entries[w][2] for w in words
                         if entries[w][0] == "end")

    print("Dictionary encoding v2 — anywhere-inside + common endings")
    print(f"Raw dictionary:     {raw_total:,} bytes")
    print(f"Encoded dictionary: {enc_total:,} bytes "
          f"(saved {raw_total - enc_total:,}, "
          f"{100 * (raw_total - enc_total) / raw_total:.1f}%)")
    print(f"Anywhere-inside forms: {n_ref} words")
    print(f"Stem + ending forms:   {n_end} words")
    print("\nEndings table (index, ending, words using it):")
    for e, i in ENDING_INDEX.items():
        if ending_use[e]:
            print(f"  #{i:<3} +{e:<6} {ending_use[e]} words")
    print("\nExamples:")
    shown = 0
    for w in words:
        e = entries[w]
        if e[0] == "end" and shown < 8:
            print(f"  {w} -> [{e[1]} #{index[e[1]]}] +{e[2]}")
            shown += 1
    print("\nDecode check: all 1,000 words reconstructed exactly.")
    print("(Anywhere-inside alone, same dictionary, saved only 60 bytes "
          "in dict_encode.py.)")


if __name__ == "__main__":
    main()
