# DZ21P independent test results (Workstream 3)

Unseen corpus (see README.md for sources). DZ21P forced (`--phrase`) and
chooser min(DZ20D, DZ21P), Python pipeline23_v21.py; brotli quality 11
(python-brotli 1.1.0; no brotli CLI on VM), zstd -19 CLI, gzip -9
(mtime=0). Shared DZ tables (135,240 B) not counted. Byte-exact =
decode(encode(x)) == x verified for every file, both modes.

| file | orig | DZ21P | DZ21P % | chooser | brotli -q11 | zstd -19 | gzip -9 | DZ21P vs brotli | exact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|:--:|
| 01-wikipedia-great-barrier-reef-excerpt.txt | 13,734 | 4,249 | 30.9% | 4,249 (DZ21P) | 4,290 | 5,371 | 5,530 | -1.0% | yes |
| 02-modern-legal-gpl3.txt | 35,149 | 8,947 | 25.5% | 8,947 (DZ21P) | 9,696 | 11,555 | 12,124 | -7.7% | yes |
| 03-modern-tech-docs-cmake.txt | 134,153 | 32,710 | 24.4% | 32,710 (DZ21P) | 29,333 | 32,173 | 34,957 | +11.5% | yes |
| 04-synthetic-business-report.md | 103,482 | 12,135 | 11.7% | 12,135 (DZ21P) | 10,349 | 11,516 | 13,148 | +17.3% | yes |
| 05-synthetic-server-log.log | 340,342 | 74,970 | 22.0% | 74,970 (DZ21P) | 51,675 | 54,140 | 63,110 | +45.1% | yes |
| 06-synthetic-records.json | 425,018 | 39,070 | 9.2% | 39,070 (DZ21P) | 32,266 | 34,111 | 44,085 | +21.1% | yes |
| 07-synthetic-sensors.csv | 116,468 | 27,549 | 23.7% | 27,549 (DZ21P) | 24,255 | 25,477 | 27,423 | +13.6% | yes |
| 08-source-python.py | 51,976 | 16,196 | 31.2% | 16,196 (DZ21P) | 12,593 | 13,421 | 14,132 | +28.6% | yes |
| 09-source-javascript.js | 36,610 | 7,294 | 19.9% | 7,294 (DZ21P) | 5,413 | 5,896 | 6,195 | +34.7% | yes |
| 10-source-rust.rs | 43,170 | 7,480 | 17.3% | 7,480 (DZ21P) | 5,738 | 6,080 | 6,533 | +30.4% | yes |
| 11-synthetic-military-reports.txt | 100,553 | 10,681 | 10.6% | 10,681 (DZ21P) | 7,399 | 8,054 | 9,263 | +44.4% | yes |
| 12-mixed-format.md | 26,523 | 5,898 | 22.2% | 5,898 (DZ21P) | 4,473 | 5,350 | 5,719 | +31.9% | yes |
| **TOTAL** | **1,427,178** | **247,179** | **17.3%** | **247,179** | **197,480** | **213,144** | **242,219** | **+25.2%** | |

## Corpus diagnostics

| file | word tokens | distinct | % tokens exact-in-core | % digit bytes | % non-alpha bytes | % non-ASCII | DZ enc/dec s |
|---|---:|---:|---:|---:|---:|---:|---|
| 01-wikipedia-great-barrier-reef-excerpt.txt | 2,209 | 749 | 78.3% | 2.5% | 21.9% | 0.0% | 0.37/0.42 |
| 02-modern-legal-gpl3.txt | 5,641 | 999 | 79.1% | 0.3% | 21.2% | 0.0% | 0.88/0.64 |
| 03-modern-tech-docs-cmake.txt | 18,833 | 1,506 | 67.6% | 0.5% | 29.8% | 0.0% | 3.48/3.22 |
| 04-synthetic-business-report.md | 13,665 | 370 | 63.3% | 3.8% | 22.1% | 0.09% | 8.29/4.79 |
| 05-synthetic-server-log.log | 45,668 | 646 | 37.0% | 25.5% | 47.1% | 0.0% | 66.18/17.49 |
| 06-synthetic-records.json | 36,405 | 387 | 57.8% | 5.6% | 52.7% | 0.0% | 19.58/7.01 |
| 07-synthetic-sensors.csv | 8,532 | 64 | 33.7% | 40.5% | 68.0% | 0.0% | 15.12/9.49 |
| 08-source-python.py | 6,511 | 763 | 62.4% | 1.3% | 50.9% | 0.07% | 4.32/3.8 |
| 09-source-javascript.js | 5,524 | 349 | 69.1% | 1.7% | 50.3% | 0.04% | 3.3/2.27 |
| 10-source-rust.rs | 5,340 | 313 | 64.4% | 2.5% | 63.5% | 0.02% | 3.47/2.37 |
| 11-synthetic-military-reports.txt | 12,563 | 164 | 60.6% | 6.5% | 26.4% | 0.0% | 7.2/6.4 |
| 12-mixed-format.md | 3,342 | 400 | 61.6% | 6.5% | 28.7% | 0.29% | 2.01/2.0 |

## Analysis (Workstream 3)

**Where it wins.** Genuine modern prose: Wikipedia excerpt 4,249 vs brotli
4,290 (-1.0%) and GPL-3 legal text 8,947 vs 9,696 (-7.7%); both also beat
zstd -19 and gzip -9 by wide margins. This is the design centre (78-79% of
word tokens exact-in-core, ~21% non-alpha bytes) and it generalises off the
training books. The chooser picked DZ21P over DZ20D on all 12 files, so the
bundled seeds/sep-list/copy changes never hurt here.

**Where it loses.** Everything structured, templated, numeric, or code:
total 247,179 vs brotli 197,480 (+25.2%), zstd 213,144 (+16.0%), even
gzip -9 242,219 (+2.0%). Worst: server log +45.1% vs brotli, synthetic
military sitreps +44.4%, JavaScript +34.7%, mixed-format +31.9%, Rust
+30.4%, Python +28.6%, JSON +21.1%, business report +17.3%, CSV +13.6%,
CMake tech docs +11.5% (the one real-world non-prose text; DZ21P still
beats gzip there but not brotli/zstd).

**Generalization gaps, by cause.**
1. *Repetition granularity.* The synthetic report/sitreps/JSON are built
   from a small template pool, i.e. near-ideal LZ material, and brotli
   exploits exact byte repetition including separators, digits and
   punctuation. DZ21P COPY is word-boundary-to-word-boundary, min span
   16 B, and only fires when estimated saving beats copy cost by 20 bits,
   with a separator+mode symbol still paid per token position. Templated
   text therefore under-uses the channel built for it. (Caveat: my
   synthetic files are more templated than most real reports, so +44% is
   a stress bound, not a typical figure; the log/CSV/code gaps are the
   realistic ones.)
2. *Numbers and identifiers.* Log is 25.5% digit bytes, CSV 40.5%, JSON
   timestamps/IDs/emails throughout; exact-in-core token share drops to
   37% (log) and 34% (CSV). Timestamps, request IDs, IPs, decimals and
   version strings have no dedicated channel and code near-literally,
   while brotli/zstd match their repeated prefixes byte-wise.
3. *Code syntax.* 50-64% non-alpha bytes (indentation, braces, operators);
   camelCase/snake_case identifiers are single unknown tokens. DZ21P is
   English-tables-only, so the existing tech core is not even in play.
4. *Vocabulary.* Even in prose-like synthetic text only ~61-63% of tokens
   are exact-in-core (names, cities, domain terms, Canadian spellings);
   prefix/MAIN/literal paths carry the rest. Real prose (78-79%) is fine;
   domain prose pays noticeably.
5. *Speed.* Python encode wall times above were inflated by concurrent
   agents on the VM (bench user time 1m41s vs 7m54s real), but the log
   (66s wall) and JSON/CSV are clearly the matcher-chain worst case:
   highly repetitive input saturates candidate chains.

**Practical recommendations.**
- Keep DZ21P as the English-prose default candidate; do not present it as
  a general-purpose compressor. If smallest-blob is the goal, extend the
  chooser with a brotli (or zstd) candidate under its own magic — on this
  corpus that hybrid would total ~197k vs 247k DZ-only, and never lose.
- Cheap router alternative: digit-byte share >~10% or non-alpha >~40%
  predicted every big loss here; route those to brotli/zstd without
  encoding twice.
- Highest-value format work for non-prose: a number/ID channel (delta +
  varint for timestamps/counters, digit-string mode), separator-inclusive
  or shorter COPY spans with a smaller margin when distance repeats, and
  porting phrase/seeds to the tech pair (or a code core with identifier
  splitting) before claiming code/logs.
- Remember the 135,240 B shared tables are excluded above: for one-off
  small files brotli wins on total system size even where DZ21P wins the
  blob; the advantage is per-corpus/amortised.
- Rust parity gap unchanged: rust-v20/dz20 neither encodes nor decodes
  DZ21P (verified: no DZ21P string in binary), so all figures are Python.

Byte-exact: 12/12 forced DZ21P and 12/12 chooser round-trips verified by
direct byte comparison in bench_ws3.py.
