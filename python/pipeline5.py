#!/usr/bin/env python3
"""Pipeline v4 ( 2026-12-06): step 3 becomes entropy coding.

Step 1: unique words only.
Step 2: small words only (as v3).
Step 3: ADAPTIVE ARITHMETIC CODING of the index stream — symbols
        start with equal counts and the model learns the text's
        frequencies as it goes, so the decoder rebuilds the same
        model and NO frequency table has to be stored. Chases the
        entropy floor (33,370 bytes for A Christmas Carol) that
        varint (43,764 bytes) cannot reach.

Usage: pipeline5.py <text-file> <label> <out-prefix>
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
from pipeline2 import zigzag_varint
from pipeline4 import build_storage_small

# ---------------- adaptive arithmetic coding ----------------

TOP = 1 << 32
HALF = 1 << 31
Q1 = 1 << 30
Q3 = 3 << 30
RESCALE_AT = 1 << 15


class Fenwick:
    def __init__(self, n):
        self.n = n
        self.tree = [0] * (n + 1)
        for i in range(1, n + 1):
            self.tree[i] += 1
            j = i + (i & -i)
            if j <= n:
                self.tree[j] += self.tree[i]
        self.total = n

    def add(self, idx, delta):
        i = idx + 1
        while i <= self.n:
            self.tree[i] += delta
            i += i & -i
        self.total += delta

    def prefix(self, idx):
        """Sum of counts for symbols < idx."""
        s, i = 0, idx
        while i > 0:
            s += self.tree[i]
            i -= i & -i
        return s

    def find(self, k):
        """Smallest symbol whose cumulative count exceeds k."""
        idx = 0
        bit = 1 << (self.n.bit_length())
        while bit:
            nxt = idx + bit
            if nxt <= self.n and self.tree[nxt] <= k:
                k -= self.tree[nxt]
                idx = nxt
            bit >>= 1
        return idx  # 0-based symbol = idx (since tree is 1-based)

    def rescale(self, counts):
        self.__init__(self.n)
        self.tree = [0] * (self.n + 1)
        for i, c in enumerate(counts):
            self.add(i, c - 1)


class Model:
    def __init__(self, alphabet):
        self.counts = [1] * alphabet
        self.fenwick = Fenwick(alphabet)

    def update(self, sym):
        self.counts[sym] += 1
        self.fenwick.add(sym, 1)
        if self.fenwick.total >= RESCALE_AT:
            self.counts = [max(1, c // 2) for c in self.counts]
            self.fenwick = Fenwick(len(self.counts))
            for i, c in enumerate(self.counts):
                if c > 1:
                    self.fenwick.add(i, c - 1)


def arith_encode(symbols, alphabet):
    model = Model(alphabet)
    out = bytearray()
    bitbuf, bitcnt = 0, 0

    def emit(bit, pending):
        nonlocal bitbuf, bitcnt
        for b in [bit] + [1 - bit] * pending:
            bitbuf = (bitbuf << 1) | b
            bitcnt += 1
            if bitcnt == 8:
                out.append(bitbuf)
                bitbuf, bitcnt = 0, 0
        return 0

    low, high, pending = 0, TOP - 1, 0
    for sym in symbols:
        total = model.fenwick.total
        cum_lo = model.fenwick.prefix(sym)
        cum_hi = cum_lo + model.counts[sym]
        rng = high - low + 1
        high = low + rng * cum_hi // total - 1
        low = low + rng * cum_lo // total
        while True:
            if high < HALF:
                pending = emit(0, pending)
            elif low >= HALF:
                pending = emit(1, pending)
                low -= HALF
                high -= HALF
            elif low >= Q1 and high < Q3:
                pending += 1
                low -= Q1
                high -= Q1
            else:
                break
            low = (low << 1) & (TOP - 1)
            high = ((high << 1) | 1) & (TOP - 1)
        model.update(sym)
    pending += 1
    emit(0 if low < Q1 else 1, pending)
    if bitcnt:
        out.append(bitbuf << (8 - bitcnt))
    return bytes(out)


def arith_decode(data, alphabet, n_symbols):
    model = Model(alphabet)
    bits = []
    pos = 0

    def next_bit():
        nonlocal pos
        byte = data[pos >> 3] if (pos >> 3) < len(data) else 0
        b = (byte >> (7 - (pos & 7))) & 1
        pos += 1
        return b

    value = 0
    for _ in range(32):
        value = (value << 1) | next_bit()
    low, high = 0, TOP - 1
    out = []
    for _ in range(n_symbols):
        total = model.fenwick.total
        rng = high - low + 1
        cum = ((value - low + 1) * total - 1) // rng
        sym = model.fenwick.find(cum)
        cum_lo = model.fenwick.prefix(sym)
        cum_hi = cum_lo + model.counts[sym]
        high = low + rng * cum_hi // total - 1
        low = low + rng * cum_lo // total
        while True:
            if high < HALF:
                pass
            elif low >= HALF:
                low -= HALF
                high -= HALF
                value -= HALF
            elif low >= Q1 and high < Q3:
                low -= Q1
                high -= Q1
                value -= Q1
            else:
                break
            low = (low << 1) & (TOP - 1)
            high = ((high << 1) | 1) & (TOP - 1)
            value = ((value << 1) & (TOP - 1)) | next_bit()
        out.append(sym)
        model.update(sym)
    return out


# ---------------- pipeline ----------------

def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    tokens = re.findall(r"[a-z]+", src.read_text(errors="replace").lower())
    raw_size = sum(len(t) for t in tokens) + (len(tokens) - 1)
    freq = Counter(tokens)
    n = len(tokens)

    array_alpha = sorted(set(tokens))
    array_freq = sorted(set(tokens), key=lambda w: (-freq[w], w))

    entries, array_stored, n_decomp, small = build_storage_small(array_alpha)
    array_raw = sum(len(w) for w in array_alpha)

    index = {w: i for i, w in enumerate(array_freq)}  # 0-based symbols
    symbols = [index[t] for t in tokens]
    coded = arith_encode(symbols, len(array_freq))
    assert arith_decode(coded, len(array_freq), n) == symbols

    varint_size = sum(len(zigzag_varint(-(s + 1))) for s in symbols)
    H = -sum((c / n) * math.log2(c / n) for c in freq.values())
    floor_bytes = math.ceil(n * H / 8)

    Path(out_prefix + "-final.bin").write_bytes(coded)
    lines = [
        f"the author's pipeline, v4 (step 3 = arithmetic coding) — {label}",
        "",
        f"Text: {n:,} word tokens, {raw_size:,} bytes raw",
        "",
        f"Step 1 (unique words only): array of {len(array_alpha):,} words",
        f"Step 2 (small words only): array stored {array_raw:,} -> "
        f"{array_stored:,} bytes ({n_decomp} entries decomposed)",
        f"Step 3 (adaptive arithmetic coding): {len(coded):,} bytes",
        f"        for comparison: varint step 3 was {varint_size:,} "
        f"bytes; the entropy floor is {floor_bytes:,} bytes "
        f"({H:.2f} bits per word)",
        f"        no frequency table stored — the decoder rebuilds "
        f"the model as it decodes",
        "",
        f"Grand total (stored array + step-3 stream): "
        f"{array_stored + len(coded):,} bytes = "
        f"{100 * (array_stored + len(coded)) / raw_size:.1f}% of the "
        f"raw text",
        "Decode check: arithmetic stream decodes to the exact token "
        "sequence of the text.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
