# dz21 — indexed-word text compression

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25367498.svg)](https://doi.org/10.5281/zenodo.25367498)

Lossless text compression built around a shared indexed-word
dictionary, prefix truncation, and adaptive arithmetic coding.
On English prose it beats brotli -q11 by roughly 15–20%; on
logs, code, and structured data it loses, so the default
encoder is a hybrid chooser that also tries brotli and zstd
and keeps the smallest result. Byte-exact reconstruction is
verified on every test below.

Author: Daren Lockwood

Cite as: Lockwood, Daren (2026). dz21: indexed-word text
compression. Zenodo. https://doi.org/10.5281/zenodo.25367498

## How it works

- **Indexed words.** A shared core of 8,192 English words
  (plus French, German, and tech cores). Frequent words are
  coded as arithmetic-coded indexes with word-context follower
  models, so a common word costs a few bits, not a byte.
- **Prefix truncation.** A token carries a 4-bit length L:
  L=0 exact entry lowercase, L=15 exact entry Capitalized,
  L=1–14 use the first L letters of a core entry as a prefix
  and code the remaining suffix. Example: entry `youth`,
  L=3 gives `you`; entry `application`, L=3 gives `app`,
  L=5 gives `appli` + suffix. Carrier words are chosen so
  smaller words live inside larger ones.
- **Suffix endings.** Suffixes are coded against a shared
  8,192-entry endings table (s, ed, ing, tion, …) with an
  escape to literal letters.
- **Arithmetic coding.** One adaptive arithmetic stream:
  separators (sentence-end `. ! ?` predicts capitals), token
  mode, index, L/case, suffixes, and a per-text dictionary
  for repeated non-core words.
- **Phrase COPY.** A copy mode reproduces an earlier byte
  span starting and ending on word boundaries, for
  phrase-repetitive text.
- **Hybrid chooser.** Default encode is
  `min(DZ20D, DZ21P, brotli+7, zstd+7)`. DZ wins are emitted
  unwrapped; brotli/zstd wins carry a 7-byte `DZHYB1`
  wrapper. It is never worse than the best single candidate
  (plus 7 bytes when an external codec wins).
- **Checksum.** Optional CRC-32 wrapper (`--checksum`) so a
  corrupted blob fails loudly instead of decoding to
  plausible wrong text.

## Benchmarks (honest)

Shared tables are **not** counted in blob sizes. The English
pair is 135 KB as text, 51.5 KB brotli-stored and embedded
in the Rust binary. That is fair for repeated use and unfair
for a single small file sent alone — judge accordingly.

Books (public domain), DZ21P vs brotli -q11:

| text | original | dz21 | brotli -q11 |
|---|---:|---:|---:|
| A Christmas Carol | 158,424 | **43,600 (27.5%)** | 54,424 |
| The Count of Monte Cristo | 2,704,318 | **632,006 (23.4%)** | 760,849 |
| War and Peace | 3,274,131 | **760,588 (23.2%)** | 919,280 |

Unseen independent corpus (12 files, 1,427,178 B: Wikipedia
excerpt, GPL-3 legal text, CMake docs, synthetic
report/log/JSON/CSV, Python/JS/Rust source, mixed markdown):

- DZ21P alone: 247,179 — beats brotli on real prose
  (Wikipedia −1.0%, legal −7.7%), loses on logs (+45%),
  code (+29–35%), JSON/CSV and templated reports.
- Hybrid chooser: **196,760**, vs brotli alone 197,480,
  zstd -19 213,144, gzip -9 242,219.

Full tables: `benchmarks/independent-test-results.md`,
`benchmarks/hybrid-results.md`. Design write-up with the
full development history and open questions:
`docs/design-writeup.md`.

## Build and use

Rust (recommended; 15–50× faster than Python, byte-identical
output):

```sh
cd rust
cargo build --release
cp target/release/dz21 ./dz21
./dz21 c [--checksum] [--no-hybrid] <in> <out>
./dz21 d <in> <out>
```

Needs system brotli and zstd C libraries (FFI, no crates);
see `rust/build.rs`. English tables are embedded; fr/de/tech
tables load from `../tables/` (or `$DZ20_TABLE_DIR`).

Python reference (same output, slower):

```sh
cd python
python3 pipeline23_v21.py c [--checksum] <in> <out>
python3 pipeline23_v21.py d <in> <out>
```

Needs the `brotli` Python module and libzstd for the hybrid
candidates; tables are read from `../tables/`.

Offline demo: open `demo/dz21-offline.html` in a browser —
single file, no network, English hybrid encode/decode
byte-identical to the desktop build.

## Layout

- `rust/` — dz21 Rust implementation, embedded English tables
- `python/` — Python reference implementation
- `tables/` — core/endings tables (text; English pair also
  brotli-stored in `rust/tables/en-expandedpool.br`)
- `demo/` — offline single-file HTML demo
- `benchmarks/` — benchmark scripts and results
- `docs/` — design write-up

## Status and limits

Research prototype, not a general-purpose replacement for
brotli/zstd. English is the design centre; French/German/tech
cores exist. No number/timestamp channel, so numeric and
templated text relies on the hybrid fallback. Format may
change; old magics (DZ20D and earlier) still decode.

## Licence

MIT — see `LICENSE`. (Licence choice is the author's to
confirm before publishing.)
