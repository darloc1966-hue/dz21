#!/usr/bin/env python3
"""Workstream 3 benchmark: DZ21P (forced + chooser) vs brotli -q11,
zstd -19, gzip -9 on the unseen corpus in corpus/. Byte-exact cmp
for DZ21P (and chooser). Writes results-ws3.md/.json beside this file.
Shared DZ tables (135,240 B) not counted, as in DESIGN.md.
"""
import gzip, json, re, subprocess, sys, time
from pathlib import Path
import brotli

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
import pipeline23_v21 as v21

core = set((HERE.parent / "core8192-expandedpool-joint.txt")
           .read_text().split())
word_re = re.compile(r"[A-Za-z]+")

rows = []
for p in sorted((HERE / "corpus").iterdir()):
    raw = p.read_bytes()
    t0 = time.time(); blob_p = v21.encode_bytes(raw, phrase_only=True)
    t_enc = time.time() - t0
    t0 = time.time(); back = v21.decode_bytes(blob_p); t_dec = time.time() - t0
    exact_p = back == raw
    blob_c = v21.encode_bytes(raw)  # chooser min(DZ20D, DZ21P)
    exact_c = v21.decode_bytes(blob_c) == raw
    br = brotli.compress(raw, quality=11)
    zs = subprocess.run(["zstd", "-19", "-q", "-c"], input=raw,
                        capture_output=True, check=True).stdout
    gz = gzip.compress(raw, compresslevel=9, mtime=0)
    text = raw.decode("utf-8", "replace")
    toks = [w.lower() for w in word_re.findall(text)]
    in_core = sum(1 for w in toks if w in core)
    # prefix-carrier coverage: token is a prefix of some core entry is
    # expensive to test naively; approximate with core-prefix set.
    rows.append({
        "file": p.name, "orig": len(raw),
        "dz21p": len(blob_p), "chooser": len(blob_c),
        "chooser_magic": blob_c[:5].decode("ascii", "replace"),
        "brotli11": len(br), "zstd19": len(zs), "gzip9": len(gz),
        "dz21p_exact": exact_p, "chooser_exact": exact_c,
        "enc_s": round(t_enc, 2), "dec_s": round(t_dec, 2),
        "word_tokens": len(toks), "distinct_words": len(set(toks)),
        "pct_tokens_in_core_exact": round(100 * in_core / max(1, len(toks)), 1),
        "pct_digit_bytes": round(100 * sum(c.isdigit() for c in text) / max(1, len(text)), 1),
        "pct_nonascii_bytes": round(100 * sum(b > 127 for b in raw) / len(raw), 2),
        "pct_separator_bytes": round(100 * (len(raw) - sum(len(w) for w in toks)) / len(raw), 1),
    })
    r = rows[-1]
    print(f"{r['file']:45s} {r['orig']:7,}  DZ21P {r['dz21p']:7,} "
          f"({100*r['dz21p']/r['orig']:.1f}%)  chooser {r['chooser']:7,} [{r['chooser_magic']}]  "
          f"brotli {r['brotli11']:7,}  zstd {r['zstd19']:7,}  gzip {r['gzip9']:7,}  "
          f"exact={exact_p}/{exact_c} enc={r['enc_s']}s dec={r['dec_s']}s", flush=True)

tot = {k: sum(r[k] for r in rows)
       for k in ["orig", "dz21p", "chooser", "brotli11", "zstd19", "gzip9"]}
print("TOTAL", tot)

def pct(n, d): return f"{100*n/d:.1f}%"
md = ["# DZ21P independent test results (Workstream 3)\n",
      "Unseen corpus (see README.md for sources). DZ21P forced (`--phrase`) and",
      "chooser min(DZ20D, DZ21P), Python pipeline23_v21.py; brotli quality 11",
      "(python-brotli 1.1.0; no brotli CLI on VM), zstd -19 CLI, gzip -9",
      "(mtime=0). Shared DZ tables (135,240 B) not counted. Byte-exact =",
      "decode(encode(x)) == x verified for every file, both modes.\n",
      "| file | orig | DZ21P | DZ21P % | chooser | brotli -q11 | zstd -19 | gzip -9 | DZ21P vs brotli | exact |",
      "|---|---:|---:|---:|---:|---:|---:|---:|---:|:--:|"]
for r in rows:
    md.append(f"| {r['file']} | {r['orig']:,} | {r['dz21p']:,} | {pct(r['dz21p'],r['orig'])} "
              f"| {r['chooser']:,} ({r['chooser_magic']}) | {r['brotli11']:,} | {r['zstd19']:,} "
              f"| {r['gzip9']:,} | {100*(r['dz21p']/r['brotli11']-1):+.1f}% "
              f"| {'yes' if r['dz21p_exact'] and r['chooser_exact'] else 'NO'} |")
md.append(f"| **TOTAL** | **{tot['orig']:,}** | **{tot['dz21p']:,}** | **{pct(tot['dz21p'],tot['orig'])}** "
          f"| **{tot['chooser']:,}** | **{tot['brotli11']:,}** | **{tot['zstd19']:,}** | **{tot['gzip9']:,}** "
          f"| **{100*(tot['dz21p']/tot['brotli11']-1):+.1f}%** | |")
md += ["\n## Corpus diagnostics\n",
       "| file | word tokens | distinct | % tokens exact-in-core | % digit bytes | % non-alpha bytes | % non-ASCII | DZ enc/dec s |",
       "|---|---:|---:|---:|---:|---:|---:|---|"]
for r in rows:
    md.append(f"| {r['file']} | {r['word_tokens']:,} | {r['distinct_words']:,} "
              f"| {r['pct_tokens_in_core_exact']}% | {r['pct_digit_bytes']}% "
              f"| {r['pct_separator_bytes']}% | {r['pct_nonascii_bytes']}% "
              f"| {r['enc_s']}/{r['dec_s']} |")
(HERE / "results-ws3.md").write_text("\n".join(md) + "\n")
(HERE / "results-ws3.json").write_text(json.dumps({"rows": rows, "total": tot}, indent=2))
print("wrote results-ws3.md/.json")
