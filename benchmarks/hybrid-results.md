# Hybrid chooser DZHYB1 + brotli-stored tables (2026-12-17)

approved items 1, 3 and 4 on 2026-12-17 (item 2, the
Android dz21 build, is separate and not done here):

1. **DZ21P is the standing English default candidate** in
   both choosers. DZ20D is kept, not deleted (`--dz20d`
   forces it, `--no-hybrid` restores the DZ-only chooser).
3. **Hybrid chooser wrapper DZHYB1**: the default encode
   also tries brotli and zstd and keeps the smallest, so
   structured/numeric/code text no longer loses to brotli.
4. **51 KB brotli-stored English tables** embedded in the
   Rust binary, reconstructed identically, zero blob penalty.

A previous agent was killed by a restart drain mid-task with
`dz_hybrid.py`, `dz_tablepack.py`, `hybrid_bench.py`, the
`pipeline23_v21.py` changes and the `rust-v21/` build.rs /
Cargo.toml / tables already on disk. They were inspected,
kept (they were sound), and finished/verified here. Two
fixes were needed, both found by the new tests:

- Rust brotli decode was one-shot with a guessed output cap
  (legitimate expansion over ~16 MB / 1024x would have been
  rejected as corrupt; 20 MB of `a` is a 40-byte stream).
  It now uses the streaming `BrotliDecoderDecompressStream`
  API, rejects trailing/truncated input exactly as
  python-brotli does, and has no expansion cap.
- Empty-input brotli differed by one byte (python-brotli
  emits `;`, the C one-shot encoder emits `0x06`; both
  decode to empty, same size). DZHYB1 canonicalizes to the
  C byte in `dz_hybrid.brotli_compress` so blobs stay
  byte-identical Python <-> Rust. A 0..64-byte sweep found
  no other brotli or zstd divergence.

## Format

```
b"DZHYB1"     magic, 6 bytes
candidate id  1 byte: 0 = DZ21P blob, 1 = DZ20D blob,
                      2 = brotli stream, 3 = zstd frame
payload       candidate bytes, to end of blob
```

- Brotli candidate: quality 11, lgwin 22, generic mode,
  one-shot. Zstd candidate: level 19, one-shot
  `ZSTD_compress`, content size in the frame header, no
  checksum (the zstd CLI frame differs by its 4-byte
  checksum and is not used).
- Encoder policy (identical in Python and Rust): DZ
  candidates are emitted **unwrapped** when they win, so a
  DZ win costs exactly the old chooser blob (Carol stays
  43,600, no +7). Brotli/zstd wins carry the 7-byte DZHYB1
  header and only win when `payload + 7` beats the best DZ
  blob. Guarantee:

      output <= min(DZ20D, DZ21P, brotli + 7, zstd + 7)

  i.e. never worse than the old DZ chooser, and never worse
  than brotli/zstd plus the 7-byte wrapper. Ids 0/1 are
  decodable (payload is a complete DZ blob, decoded
  recursively) but the default encoder does not emit them.
  Ties prefer DZ20D, then DZ21P, then brotli, then zstd.
  DZ21P is tried at 256+ bytes, as before.
- Checksum composition: DZ20K is always outermost. With
  `--checksum` each candidate is DZ20K-wrapped before the
  chooser picks, so a brotli win is
  `DZ20K(DZHYB1|2|brotli)` and a DZ win is `DZ20K(DZ21P)`
  exactly as before (Carol 43,615, server log 51,697).
  Decode unwraps DZ20K (length + CRC verified first), then
  dispatches DZHYB1, then every earlier magic unchanged.
- Rust `auto`: the English candidate is the hybrid chooser;
  fr/de/tech stay DZ20L. Python has no `auto` (unchanged).
  Explicit core/endings tables in Rust force the DZ stream
  (no hybrid candidates), as documented in the CLI.

## Dependencies (no crates)

No brotli/zstd crates are available offline (cargo registry
cache checked: only jni and its deps), so both
implementations use the system C libraries directly:

- Python: `brotli` module (libbrotli 1.1.0, byte-identical
  to the C one-shot encoder at q11/lgwin22/generic for
  non-empty input; empty canonicalized as above) and
  ctypes on system `libzstd.so.1` (no `zstandard` module on
  this VM). Code: `dz_hybrid.py`.
- Rust: direct FFI declarations in `rust-v21/src/main.rs`,
  linked by `rust-v21/build.rs`: **static**
  `libbrotlienc.a` / `libbrotlidec.a` /
  `libbrotlicommon.a` from `/usr/lib/x86_64-linux-gnu`, and
  **shared** `libzstd.so.1` verbatim by soname from
  `/lib/x86_64-linux-gnu` (no dev symlink, no `.a`, no
  header on this VM). `ldd rust-v21/dz21` therefore shows
  only `libzstd.so.1` (+ libc/libm/libgcc) — the desktop
  binary needs libzstd.so.1 at runtime. Binary is
  1,685,576 B (was 793,000 B pre-hybrid: static brotli
  encoder/decoder + the 51,506 B embedded tables).

## Measured sizes

`hybrid_bench.py` (Rust CLI, every candidate per file,
byte-exact decode of the default blob asserted, and
`hybrid == min(DZ20D, DZ21P, brotli+7, zstd+7)` asserted
per file) -> `hybrid-results.json`. Corpus is the
12-file independent test (`independent-test/corpus/`,
1,427,178 B); books are Carol / Monte Cristo / War and
Peace. Shared tables excluded from blob sizes, as usual.

| file | orig | DZ20D | DZ21P | brotli+7 | zstd+7 | DZ-only | **hybrid** | picked |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 01 Wikipedia reef excerpt | 13,734 | 4,474 | 4,249 | 4,297 | 5,377 | 4,249 | **4,249** | DZ21P |
| 02 GPL-3 legal | 35,149 | 9,483 | 8,947 | 9,703 | 11,550 | 8,947 | **8,947** | DZ21P |
| 03 CMake tech docs | 134,153 | 39,591 | 32,710 | 29,340 | 32,179 | 32,710 | **29,340** | brotli |
| 04 business report | 103,482 | 12,534 | 12,135 | 10,356 | 11,522 | 12,135 | **10,356** | brotli |
| 05 server log | 340,342 | 82,617 | 74,970 | 51,682 | 54,146 | 74,970 | **51,682** | brotli |
| 06 JSON records | 425,018 | 41,428 | 39,070 | 32,273 | 34,117 | 39,070 | **32,273** | brotli |
| 07 sensor CSV | 116,468 | 28,337 | 27,549 | 24,262 | 25,486 | 27,549 | **24,262** | brotli |
| 08 Python source | 51,976 | 21,580 | 16,196 | 12,600 | 13,428 | 16,196 | **12,600** | brotli |
| 09 JavaScript source | 36,610 | 11,389 | 7,294 | 5,420 | 5,900 | 7,294 | **5,420** | brotli |
| 10 Rust source | 43,170 | 12,264 | 7,480 | 5,745 | 6,084 | 7,480 | **5,745** | brotli |
| 11 military reports | 100,553 | 11,702 | 10,681 | 7,406 | 8,060 | 10,681 | **7,406** | brotli |
| 12 mixed format | 26,523 | 6,432 | 5,898 | 4,480 | 5,400 | 5,898 | **4,480** | brotli |
| **corpus 12 total** | **1,427,178** | **281,831** | **247,179** | **197,564** | **213,249** | **247,179** | **196,760** | 2 DZ21P / 10 brotli |
| Carol | 158,424 | 44,652 | 43,600 | 54,431 | 57,845 | 43,600 | **43,600** | DZ21P |
| Monte Cristo | 2,704,318 | 634,926 | 632,006 | 760,856 | 772,957 | 632,006 | **632,006** | DZ21P |
| War and Peace | 3,274,131 | 763,461 | 760,588 | 919,287 | 930,717 | 760,588 | **760,588** | DZ21P |
| **all 15 total** | **7,564,051** | **1,724,870** | **1,683,373** | **1,932,138** | **1,974,768** | **1,683,373** | **1,632,954** | 5 DZ21P / 10 brotli |

Reading:

- Corpus: hybrid 196,760 vs DZ-only chooser 247,179
  (**-50,419, -20.4%**) and vs raw brotli alone 197,480
  (**-720**: the two prose files where DZ21P beats brotli,
  minus 10 x 7 B of wrapper on the brotli wins). The
  independent-test gap (DZ 247,179 vs brotli 197,480,
  +25.2%) is closed; the default is now never worse than
  the best single candidate (modulo the stated +7).
- Books unchanged to the byte: Carol 43,600, Monte
  632,006, War and Peace 760,588, all unwrapped DZ21P.
  All-15 hybrid 1,632,954 vs DZ-only 1,683,373 (-3.0%).
- Zstd never wins on these 15 files (brotli is smaller
  everywhere here). The candidate is kept per the approved
  design — it is insurance for inputs where zstd-19 beats
  brotli-11, at encode-time cost only.
- Encode time (Rust, single run on the shared VM, so
  indicative): corpus hybrid total 4.85 s vs DZ-only
  1.00 s; Carol 0.58 s vs 0.13 s; Monte 11.87 s vs
  2.88 s; War and Peace 15.37 s vs 3.86 s. The cost is
  brotli q11 (Monte 7.28 s, W&P 8.84 s forced) plus
  zstd-19 (1.88 s / 2.44 s). `--no-hybrid` restores the
  fast DZ-only encode when the external candidates are
  not wanted. Decode of a brotli win is milliseconds;
  DZ21P book decode 0.06 / 0.85 / 1.10 s as before.

## Parity and correctness

`test_hybrid.py` — 63 checks, all passed (~2.5 min;
`--quick` skips the 12-file Python encodes and big-book
forced candidates):

- Python default blob == Rust default blob, byte-for-byte,
  on all 12 corpus files + Carol + server log; cross-decode
  both ways byte-exact.
- Forced `--brotli` / `--zstd` Python == Rust on Carol,
  server log, Monte Cristo and War and Peace (so with the
  previously cmp-verified DZ21P book blobs, the Python
  hybrid default on Monte/W&P is the same unwrapped DZ21P
  blob the Rust bench picked — Python big-book hybrid
  encodes were not re-run end to end).
- `--no-hybrid` / `--dz20d` / `--phrase` parity on Carol
  (43,600 / 44,652 / 43,600).
- `--checksum` parity and DZ20K-outermost on a DZ win
  (Carol 43,615) and a brotli win (server log 51,697);
  flipped-byte DZ20K rejected by both, no output file.
- DZHYB1 ids 0/1 decode in both. Edge parity + byte-exact:
  empty (8 B DZHYB1/brotli), 1 byte, 255 B, 256 B, random
  10 KB, CRLF/emoji, repeated pattern; 20 MB of `a` as a
  47 B DZHYB1/brotli blob decodes in both.
- Corrupt DZHYB1 rejected by both with no output file:
  unknown id, truncated header, corrupt / trailing /
  truncated brotli payload, corrupt / truncated zstd
  payload.
- Rust `auto` == hybrid default on Carol (en DZ21P) and
  server log (en DZHYB1/brotli). Legacy DZ20C / DZ19M /
  DZ18C Carol blobs still decode identically in both.

## Brotli-stored English tables (item 4)

Standing pair: `core8192-expandedpool-joint.txt` 65,193 B
+ `endings-joint-core8192-expandedpool.txt` 70,047 B =
135,240 B. `table-shrink-results.md` measured names-only
serialization at 51,375 B brotli-11; that figure is
brotli(names) alone and the ending seeds still have to
travel. The adopted self-contained packaging
(`dz_tablepack.py`):

```
payload = seed_runs || names
  seed_runs: 61 (seed, run_length) unsigned-LEB128 pairs,
             137 B, covering 8,192 ending seeds + the
             ESCAPE seed (8,193 values, table order;
             seed = max(1, round(count * 16384/total)),
             exactly as the codecs derive them)
  names:     8,192 core words + 8,192 ending names
             ("-" for the empty ending), each "\n"-
             terminated = 118,323 B
stored:      brotli q11/lgwin22/generic of the 118,460 B
             payload = 51,506 B
             (rust-v21/tables/en-expandedpool.br,
             sha256 6d440de3831b361dabcc7f5d12001cd078
             4b2279bb4153b318344ce7dbbb4bba)
```

Honest stored size is **51,506 B, not 51,375 B**: +131 B is
the seed runs inside the brotli stream. Still -62% vs the
135,240 B text pair. Reconstruction (`dz_tablepack.py
verify`, also asserted in `test_hybrid.py`):

- core table text byte-for-byte (65,193 B, sha256
  `c5b31a56bb2fe177f5296cb2ce8a20e62bd822b01c8fa4d41b68354
  25b60b5a4`);
- ending names byte-for-byte in order (53,130 B as
  `name\n` lines with `-` for empty, sha256
  `733e5fe12ae3f45c92ce4313bf6bf74cbefb7edc3240c3b61e501b
  45647e49d4`);
- ending seeds value-for-value, escape last (8,193 seeds,
  escape 616; u16le sha256
  `fa30dc9c70050ad7220a3f82e92fdb9b8f71ce4802d340ab27f679
  d48ca6d1a8`);
- `pack()` regenerates the `.br` byte-for-byte
  (deterministic).

The endings *file* does not reconstruct byte-for-byte: its
counts column is many-to-one through the seed scaling and
is deliberately not stored (storing both files as-is is
54,793 B brotli). Nothing in either codec reads counts
except through the seeds, so this is behaviour-identical.
Rust verifies CRC-32 equivalents at load (core text
`e6b269a4`, ending names `e8540805`, seeds u16le
`572521e9`) and fails plainly on mismatch.

Zero blob penalty, verified: Python `--packaged-tables`
Carol == default Carol blob; Rust embedded tables ==
`DZ21_EN_TABLES=disk` Carol blob == 43,600; and an isolated
copy of the `dz21` binary with no table files anywhere near
it encodes Carol to 43,600 and decodes it byte-exact
(embedded `include_bytes!("../tables/en-expandedpool.br")`,
inflated once per process). Other pairs (fr/de/tech,
en-old, legacy) still load from disk files as before; only
the standing English pair is embedded. Python's default
load path still reads the `.txt` pair;
`--packaged-tables` / `use_packaged_tables()` proves the
package in the Python path, and `dz_tablepack.unpack()`
reads the same canonical `.br` file Rust embeds.

## Android embed instructions (item 2, not done here)

The desktop crate is ready to copy into the Android build;
the APK itself was not touched. What the Android build
needs:

1. Copy `rust-v21/src/main.rs` (+ `src/unicode_tables.rs`),
   `rust-v21/build.rs`, `rust-v21/Cargo.toml` and
   `rust-v21/tables/en-expandedpool.br` (51,506 B) into the
   Android crate, preserving the relative layout
   (`src/main.rs` includes `../tables/en-expandedpool.br`).
   The English tables then ride along embedded — no table
   files to ship for English, no blob change (Carol
   43,600). fr/de/tech/en-old/legacy pairs are still
   disk-loaded in this crate; ship those `.txt` files (or
   package them the same way) only if the app needs them.
2. The NDK sysroot has neither brotli nor zstd as a public
   link target, and there are no offline crates, so compile
   the brotli and zstd C sources for arm64-v8a into static
   archives (`libbrotlienc.a`, `libbrotlidec.a`,
   `libbrotlicommon.a`, `libzstd.a`) and point `build.rs`
   at them:

   ```sh
   DZ_BROTLI_LIB_DIR=<dir with libbrotli{enc,dec,common}.a>
   DZ_ZSTD_LIB_DIR=<dir with libzstd.a>
   DZ_ZSTD_STATIC=1
   ```

   With those set, `build.rs` links from those directories
   on any target instead of the desktop system paths
   (static brotli; static zstd instead of the shared
   `libzstd.so.1` soname). Pin brotli 1.1.0 and zstd 1.5.5
   (the desktop versions: libbrotli 1.1.0,
   `libzstd.so.1.5.5`) so hybrid blobs stay byte-identical
   to desktop/Python; a different brotli/zstd version may
   still decode everything but could encode different
   (equally valid) payload bytes and flip close chooser
   decisions.
3. Keep the FFI surface as-is: `BrotliEncoderCompress`,
   `BrotliEncoderMaxCompressedSize`,
   `BrotliDecoderCreateInstance` /
   `BrotliDecoderDecompressStream` /
   `BrotliDecoderDestroyInstance`, `ZSTD_compressBound` /
   `ZSTD_compress` / `ZSTD_decompress` /
   `ZSTD_getFrameContentSize` / `ZSTD_isError` /
   `ZSTD_getErrorName`. The empty-input brotli byte is the
   C encoder's `0x06`, which the Android C build will also
   emit; no special case needed on the Rust side.
4. Verify on device against the desktop numbers: Carol
   default 43,600 (DZ21P, unwrapped), server-log corpus
   file 51,682 (DZHYB1/brotli), `--checksum` Carol 43,615,
   and `test_hybrid.py`'s corrupt-blob rejections. Until
   then the app still embeds rust-v20 (no DZ21P/DZHYB1
   decode), as before.

## Files

- `dz_hybrid.py` — DZHYB1 format, brotli/zstd candidates
  (Python; ctypes libzstd).
- `dz_tablepack.py` — table packaging pack/unpack/verify.
- `pipeline23_v21.py` — Python default is now the hybrid
  chooser; `--no-hybrid/--phrase/--dz20d/--brotli/--zstd/
  --checksum/--packaged-tables`.
- `rust-v21/` — Rust mirror: `src/main.rs` (hybrid FFI,
  streaming brotli decode, embedded tables, chooser),
  `build.rs` (linking + Android env vars), `Cargo.toml`,
  `tables/en-expandedpool.br` (51,506 B), `dz21` binary
  (1,685,576 B, needs `libzstd.so.1` at runtime),
  `README.md` updated.
- `hybrid_bench.py` -> `hybrid-results.json` (sizes/times
  above); `test_hybrid.py` (63 checks).
- `DESIGN.md` — new section appended; `rust-v21-results.md`
  carries a pointer addendum (its chooser description is
  superseded by this file).
