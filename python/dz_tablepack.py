#!/usr/bin/env python3
"""Brotli-stored English tables (2026-12-17, approved).

The standing English pair (DZ21P/DZ20D, expanded-pool joint)
is 135,240 B of text:

    core8192-expandedpool-joint.txt            65,193
    endings-joint-core8192-expandedpool.txt    70,047

table-shrink-results.md measured names-only serialization at
51,375 B brotli-11.  That figure is brotli(names) alone: the
ending *seeds* (the only thing the codec derives from the
counts column) still have to travel.  This module is the
adopted self-contained packaging:

    payload = seed_runs || names
    seed_runs: 61 (seed, run_length) unsigned-LEB128 pairs,
               137 B, covering 8,192 ending seeds + the
               ESCAPE seed (8,193 values, in table order;
               seeds are max(1, round(count * 16384/total))
               exactly as pipeline22_v20._init_endings and
               the Rust load_tables compute them)
    names:     8,192 core words, each + "\\n", then 8,192
               ending names ("-" for the empty ending),
               each + "\\n"  = 118,323 B
    stored:    brotli quality 11 / lgwin 22 / generic of the
               118,460 B payload = 51,506 B
               (rust-v21/tables/en-expandedpool.br, the one
               canonical copy; Rust include_bytes! it and
               Python reads the same file)

So the honest stored size is 51,506 B, not 51,375 B: +131 B
is the seed runs inside the brotli stream.  Still -62% vs
the 135,240 B text pair, zero blob penalty.

Reconstruction is byte-identical where it matters:
- the core table text reconstructs byte-for-byte
  (65,193 B, sha256 c5b31a56...);
- ending names reconstruct byte-for-byte, in order;
- ending seeds reconstruct value-for-value (escape last),
  which is all the codec ever used from the counts column.
The endings *file* does not reconstruct byte-for-byte: its
counts column is many-to-one through the seed scaling and
is deliberately not stored (storing the files as-is is
54,793 B brotli).  Nothing in either codec reads counts
except through the seeds, so blobs are byte-identical
(Carol 43,600 etc. -- verified in hybrid-results.md).

Usage:
  python3 dz_tablepack.py pack     # regenerate the .br from
                                   # the standing .txt pair
  python3 dz_tablepack.py verify   # unpack + hash/count
                                   # checks vs the .txt pair
"""

import base64
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
CORE_FILE = HERE / "core8192-expandedpool-joint.txt"
ENDINGS_FILE = HERE / "endings-joint-core8192-expandedpool.txt"
PACKAGED = HERE.parent / "rust" / "tables" / "en-expandedpool.br.b64"  # base64 text in repo

N_CORE = 8192
N_ENDINGS = 8192
ENDING_SEED_TOTAL = 16384

# Hashes of the reconstructed tables (verify() checks these;
# Rust dz21 checks CRC-32 equivalents at load).
CORE_TEXT_SHA256 = \
    "c5b31a56bb2fe177f5296cb2ce8a20e62bd822b01c8fa4d41b6835425b60b5a4"
# sha256 of ending names joined with "\n" + trailing "\n"
# ("-" for the empty ending), i.e. the endings half of names.
# Filled/checked by verify(); see hybrid-results.md.


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(buf, pos):
    n = shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated seed runs in table package")
        b = buf[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, pos
        shift += 7
        if shift > 63:
            raise ValueError("seed-run varint too long in table package")


def ending_seeds(counts, escape):
    """Seeds exactly as pipeline22_v20._init_endings computes
    them (Python round, half-to-even; Rust py_round matches)."""
    total = sum(counts) + escape
    scale = ENDING_SEED_TOTAL / max(1, total)
    return [max(1, round(c * scale)) for c in counts] + \
        [max(1, round(escape * scale))]


def seed_runs(seeds):
    runs = []
    for s in seeds:
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    return runs


def serialize(core_words, ending_names, seeds):
    """payload = seed_runs || names (see module docstring).
    ending_names uses "-" for the empty ending, as stored."""
    head = b"".join(_varint(s) + _varint(r)
                    for s, r in seed_runs(seeds))
    names = ("\n".join(core_words) + "\n" +
             "\n".join(ending_names) + "\n").encode("utf-8")
    return head + names


def deserialize(payload):
    """Inverse of serialize().  Returns (core_words,
    ending_names, seeds) with ending_names still using "-"
    for the empty ending and seeds escape-last."""
    pos = 0
    seeds = []
    while len(seeds) < N_ENDINGS + 1:
        seed, pos = _read_varint(payload, pos)
        run, pos = _read_varint(payload, pos)
        if seed < 1 or run < 1 or len(seeds) + run > N_ENDINGS + 1:
            raise ValueError("bad seed run in table package")
        seeds.extend([seed] * run)
    names = payload[pos:].decode("utf-8")
    lines = names.split("\n")
    if lines[-1] != "" or len(lines) != N_CORE + N_ENDINGS + 1:
        raise ValueError(
            f"table package names: {len(lines) - 1} lines, "
            f"expected {N_CORE + N_ENDINGS}")
    return lines[:N_CORE], lines[N_CORE:N_CORE + N_ENDINGS], seeds


def pack(core_file=CORE_FILE, endings_file=ENDINGS_FILE):
    """Standing .txt pair -> brotli-stored package bytes."""
    import brotli
    core_words = Path(core_file).read_text().splitlines()
    ending_names, counts, escape = [], [], 0
    for line in Path(endings_file).read_text().splitlines():
        if not line:
            continue
        name, _, c = line.partition("\t")
        if name == "ESCAPE":
            escape = int(c)
        else:
            ending_names.append(name)
            counts.append(int(c))
    assert len(core_words) == N_CORE, len(core_words)
    assert len(ending_names) == N_ENDINGS, len(ending_names)
    payload = serialize(core_words, ending_names,
                        ending_seeds(counts, escape))
    return brotli.compress(payload, quality=11, lgwin=22,
                           mode=brotli.MODE_GENERIC)


def unpack(stored=None):
    """Package bytes (default: the canonical .br file) ->
    (core_words, endings, seeds); endings use "" for the
    empty ending, as the codecs hold them."""
    import brotli
    if stored is None:
        stored = base64.b64decode(PACKAGED.read_text())
    core_words, ending_names, seeds = deserialize(
        brotli.decompress(stored))
    endings = ["" if n == "-" else n for n in ending_names]
    return core_words, endings, seeds


def verify():
    stored = base64.b64decode(PACKAGED.read_text())
    core_words, endings, seeds = unpack(stored)
    core_text = ("\n".join(core_words) + "\n").encode()
    assert core_text == CORE_FILE.read_bytes(), "core text differs"
    assert hashlib.sha256(core_text).hexdigest() == \
        CORE_TEXT_SHA256
    # Endings names + seeds vs the standing file.
    names, counts, escape = [], [], 0
    for line in ENDINGS_FILE.read_text().splitlines():
        name, _, c = line.partition("\t")
        if name == "ESCAPE":
            escape = int(c)
        else:
            names.append("" if name == "-" else name)
            counts.append(int(c))
    assert endings == names, "ending names differ"
    assert seeds == ending_seeds(counts, escape), "seeds differ"
    ending_names_text = ("\n".join(
        n or "-" for n in endings) + "\n").encode()
    seed_bytes = b"".join(s.to_bytes(2, "little") for s in seeds)
    print(f"package {PACKAGED} {len(stored)} bytes")
    print(f"core {len(core_words)} words, text {len(core_text)} B, "
          f"sha256 {hashlib.sha256(core_text).hexdigest()}")
    print(f"endings {len(endings)} names, text "
          f"{len(ending_names_text)} B, sha256 "
          f"{hashlib.sha256(ending_names_text).hexdigest()}")
    print(f"seeds {len(seeds)} (escape last, {seeds[-1]}), "
          f"u16le sha256 {hashlib.sha256(seed_bytes).hexdigest()}")
    print("verify OK: core text byte-identical, ending names "
          "and seeds identical")
    return True


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "verify"
    if cmd == "pack":
        stored = pack()
        PACKAGED.parent.mkdir(parents=True, exist_ok=True)
        PACKAGED.write_text(base64.encodebytes(stored).decode())
        print(f"wrote {PACKAGED} {len(stored)} bytes")
        return 0
    if cmd == "verify":
        verify()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
