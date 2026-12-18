#!/usr/bin/env python3
"""v20 prototype (2026-12-16): v19 DZ19M + deeper word context
(suggestion #4).

Beside v15-v19, not replacing them.  New English blobs carry magic
b"DZ20D" (expanded-pool joint core8192-expandedpool-joint.txt +
endings-joint-core8192-expandedpool.txt, adopted 2026-12-16 in
the core-size sweep, core-size-sweep-results.md: same 8,192 core
and 8,192 endings, candidate pool widened from coremax-en to
coremax union training-book types; Carol 44,652 / Monte Cristo
634,926 / War and Peace 763,461 vs DZ20C 46,373 / 639,403 /
767,891).  DZ20C blobs keep decoding under the old joint pair
(core8192-joint.txt + endings-joint8192.txt, as DZ19M/DZ18C),
selectable for encode as en-old.  The fr/de/tech core+endings
pairs (frde_codec.py, which wraps the older v18 stream as
DZFDE1) are also supported under the v20 rules, mirroring
rust-v20/dz20: fr/de/tech blobs carry magic b"DZ20L" + 1
language byte (1=fr, 3=tech, 4=de; the decoder also accepts
0=en-old, 2=de-old, the Faust-only German pair superseded by
4 on 2026-12-16, and 5=en -- old DZ20L blobs keep decoding
under their own tables, see de-corpus-results.md) + the v20
stream body, and encode takes en|en-old|fr|de|de-old|tech|auto
(auto = measured-size pick over en/fr/de/tech, English results
stay plain DZ20D).  DZ20C/DZ19M/DZ18C/
DZ18B/DZ18A and DZFDE1 blobs also decode here (legacy context
rules + mode/mainform alphabets, core/table/seed switched by
magic unless files are given explicitly); pipeline21_v19.py /
pipeline20_v18.py / frde_codec.py themselves are untouched, so
existing formats remain decodable either way.  Explicit
core/endings encode arguments still emit DZ20D magic, so such
variant blobs must be decoded naming their tables (as sweep
blobs under DZ20C had to be).
Context variants are OPTS switches for ablation; the DZ20D format
is defined at the defaults marked * below.  All context is
adaptive and decoder-synchronous: previous-word identity/class,
core/MAIN rank bands (shared tables), and counts of words/pairs
seen so far in this text.  No in-sample table is transmitted.

Design delta vs v19 (deeper word context, suggestion #4)
---------------------------------------------------------
Measured variants, adopted defaults (see deeper-context-results.md):
  * Separator model conditioned on previous-word class (mode +
    core/MAIN rank band, 13 classes), with a shaped rank prior
    (top separator 75% share, mass 1,024) replacing the v19 rank
    seed (~11% top share, mass ~880 on the Carol).  The single
    biggest lever: punctuation after a function word is rare,
    after a content/name word common.
  * Index follower contexts keyed by (previous word, separator
    class) instead of previous word alone, and learned from the
    first occurrence (ctx_activate 1 -> 0).
  * Two-word (trigram) follower context when the previous word
    is frequent by shared rank (exact core rank < 64 or MAIN
    rank < 32): pair model escapes (3x distinct) to the bigram
    follower model, which escapes (2x distinct) to unigram.
  * Mode model conditioned on the specific previous word when
    it is frequent by the same rank rule (seed divided by 4),
    else on previous-word class.  (v19 already conditioned mode
    on separator class + previous mode; that is the fallback
    family this replaces.)
  * L (prefix and exact) and case models additionally split by
    previous-word coarse class (6 classes): tiny, +15 Carol but
    -33 Monte / -99 W&P in the full combo, gains on four other
    books checked.  Previous-word identity for follower/trigram
    contexts is the actual lowercase word form ("form"), not
    the v19 pooled (mode, index, L) identity: -14/-30/-76 in
    the combo (it lost alone on Monte; interaction measured).
  * Measured and NOT adopted: L/case on fine previous class,
    separator on specific previous word (dilution, large loss),
    trigram for all/adaptive previous words (worse than rank),
    previous-word case-split identity ("formcase").
No header change vs DZ19M (same magic length); all gains are
model-side, all context decoder-synchronous.

Design delta vs v18 (v19 MAIN carriers, unchanged)
---------------------------------------------------
Everything as v18 (one adaptive arithmetic stream, separator /
mode / index-context / L / case / endings models, MAIN dictionary
at the head of the stream), plus MAIN entries serve as prefix
carriers for their variants:

  * New token mode MAINPREFIX (mode alphabet 4 -> 5): MAIN index
    of the base entry (own "mainprefix" context stream, rank-seeded),
    then trim = len(base) - L (0..8, seeded trim0-heavy), then
    case {as-stored, lower, Capitalized, ALL-CAPS} conditioned on
    separator class, then the suffix (word[L:]) through the v18
    endings index / escape-to-literal.  L >= 3.  Reconstruction
    is verified at encode time; anything not exact falls back to
    the v18 representation.  E.g. stored "Scrooge" -> "Scrooges"
    is trim 0 + ending "s"; "happy" -> "happiness" is trim 1 +
    ending "iness" if "happy" is a MAIN entry.
  * MAIN dictionary entries may themselves be stored as a
    reference to an earlier MAIN entry (mainform alphabet
    2 -> 3: core form / literal / main-reference): base MAIN
    index (shared "main" stream; dictionary references also
    train its unigram model before the token phase), trim,
    case, suffix-ending.  Decoder-synchronous because the base
    entry precedes the variant entry in the dictionary block.
  * Encoder planning (decoder needs none of it): the v18 MAIN
    set is selected first, unchanged.  Then, with calibrated
    bit-cost estimates (mode/index/ending/L/trim/case/store,
    from adaptive-model priors + usage counts), each non-MAIN
    form may switch to MAINPREFIX, each MAIN form may drop out
    of the dictionary to MAINPREFIX (dependents that used it as
    a base are charged their fallback loss), and each remaining
    MAIN entry may switch its storage to a main-reference
    (moving a later base before its variant when that nets a
    saving).  At encode time each eligible token may also
    switch between its planned mode and MAINPREFIX by exact
    model cost at that occurrence (margin 1 bit).
    Optional carrier-aware admission of new bases is behind
    OPTS["carrier_admit"] (off by default; see
    main-carriers-results.md for why it is reported separately).
  * No extra header bytes vs DZ18C: same magic length, token /
    MAIN / separator counts and separator list.  All dictionary
    costs are in the stream and counted in the file size.

Lossless, byte-exact: UTF-8/surrogateescape throughout; mixed
case and anything not exactly reconstructible goes LITERAL/MAIN.

Checksum wrapper (2026-12-16, compression list item 6,
dz20_checksum.py): encode takes checksum=False by default and
plain output is byte-identical to before; with checksum=True
(or CLI --checksum) the finished blob is wrapped in magic
DZ20K + payload/original length varints + CRC-32 over header
and payload (11-15 bytes overhead).  decode_bytes auto-detects
DZ20K, verifies length and CRC before decoding and the
original length after, and raises ChecksumError on any
corruption/truncation instead of returning wrong text.  Plain
blobs of every earlier magic decode unchanged.  See
dz20_checksum.py for the format and the CRC-32 rationale.

Usage:
  python3 pipeline22_v20.py c [--checksum] <in.txt> <out.dz20d> [core-file] [endings-file]
  python3 pipeline22_v20.py c [--checksum] <in.txt> <out> [en|en-old|fr|de|de-old|tech|auto]
  python3 pipeline22_v20.py d <in.dz20d> <out.txt> [core-file] [endings-file]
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
from pipeline5 import Fenwick, RESCALE_AT
from pipeline15 import ArithCore, ArithCoreDec, Contexts
import dz20_checksum
from dz20_checksum import ChecksumError

MAGIC = b"DZ20D"
V20C_MAGIC = b"DZ20C"
LANG_MAGIC = b"DZ20L"
FRDE_MAGIC = b"DZFDE1"
V19_MAGIC = b"DZ19M"
V18_MAGIC = b"DZ18C"
PREV_MAGIC = b"DZ18B"
LEGACY_MAGIC = b"DZ18A"
# language pairs: id -> (name, core file, endings file), as in
# rust-v20 (frde_codec.py's DZFDE1 pairs are ids 0-3 with the
# old German tables at 2).  tech shares the old English joint
# endings: its own table (endings-tech-joint.txt, 16 entries)
# measured far worse.  German was retrained 2026-12-16 on a
# 640k-token corpus (de-build-corpus.py, de-corpus-results.md):
# the new pair is id 4 ("de"), id 2 ("de-old", Faust-only) is
# kept decode-only in auto-pick terms so existing DZ20L blobs
# still decode; encode_lang(2) / CLI de-old still emit it for
# reproducibility.  English likewise: id 5 ("en") is the
# expanded-pool pair adopted 2026-12-16 (core-size sweep,
# core-size-sweep-results.md), id 0 ("en-old") the DZ20C joint
# pair, kept so DZ20C/DZ19M/DZ18C and DZ20L id-0 blobs decode;
# encode_lang(0) / CLI en-old still emit plain DZ20C.
# DZFDE1 blobs only ever carried ids 0-3.
JOINT_CORE_FILE = "core8192-joint.txt"
JOINT_ENDINGS_FILE = "endings-joint8192.txt"
LANGS = {
    0: ("en-old", JOINT_CORE_FILE, JOINT_ENDINGS_FILE),
    1: ("fr", "core-fr-joint.txt", "endings-fr-joint.txt"),
    2: ("de-old", "core-de-faust.txt", "endings-de-unionk.txt"),
    3: ("tech", "core-tech-joint.txt", JOINT_ENDINGS_FILE),
    4: ("de", "core-de-joint.txt", "endings-de-joint.txt"),
    5: ("en", "core8192-expandedpool-joint.txt",
        "endings-joint-core8192-expandedpool.txt"),
}
LANG_ID = {name: i for i, (name, _, _) in LANGS.items()}
AUTO_LANGS = (5, 1, 4, 3)  # en/fr/de/tech; *-old not in auto
ENDINGS_FILE = LANGS[5][2]
PREV_ENDINGS_FILE = "endings-big8192.txt"
LEGACY_ENDINGS_FILE = "endings256.txt"
CORE_FILE = LANGS[5][1]
PREV_CORE_FILE = "core8192-prefix-carriers.txt"
WORD_RE = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)

M_EXACT, M_PREFIX, M_MAIN, M_LITERAL, M_MAINPREFIX = range(5)
# MAINPREFIX / main-reference case symbols
MPC_STORED, MPC_LOWER, MPC_CAP, MPC_CAPS = range(4)
TRIM_SEED = [36, 11, 18, 8, 3, 1, 1, 1, 1]  # trim 0..8
MAINFORM_SEED = [36, 1, 10]  # core form / literal / main-ref
LEGACY_MAINFORM_SEED = [3, 1]
# separator classes
SC_START, SC_SENTEND, SC_NEWLINE, SC_SPACE, SC_OTHER = range(5)
TERM = 256  # byte-model terminator symbol

# Tunables (measured on Carol/Monte Cristo; see v17-results.md).
OPTS = {
    "ctx_activate": 0,      # * follower activation: learn from 1st
                              #   occurrence (v19: 1, v15: 25)
    "exact_seed": 0.0,      # exact-index prior scale by entry length
    "prefix_seed": 0.0,     # prefix-index prior scale
    "main_min_count": 2,
    "main_min_saving_bits": 0.0,
    "esc_factor": 2.0,      # follower escape count = factor*distinct
    "rescale_at": RESCALE_AT,
    "sep_context": "none",  # none | prev_mode | prev_class
    "prev_id_style": "form",  # * word (v19 pooled) | full | form
                              #   (actual lowercase word) | formcase
    "static_priors": True,  # sep-class seeds for L/case models
    # v18 endings index
    "ending_context": "global",  # global | lastbyte
    "ending_seed_total": 16384,   # scale training counts to this prior mass (legacy DZ18A: 8192)
    "ending_choice": "cheapest",  # cheapest | always_table
    "main_ending_aware": True,  # MAIN selection uses ending costs
    # v19 MAIN carriers (encoder planning; stream/format choices
    # marked * are fixed by the DZ19M magic at the defaults)
    "mp_nonmain": True,       # non-MAIN forms may use MAINPREFIX
    "mp_drop_main": True,     # MAIN forms may drop to MAINPREFIX
    "dict_ref": True,         # MAIN entries may store as main-ref
    "carrier_admit": False,   # admit new bases for carrier value
    "admit_mode": "both",     # both | carrier_only | own_only
    "mp_threshold_bits": 0.0,   # per-form saving required (bits)
    "ref_threshold_bits": 0.0,  # per-entry saving required (bits)
    "admit_threshold_bits": 0.0,
    "mp_stream": "mainprefix",  # * mainprefix (own stream) | main
    "mp_prev": "m",           # * m (pool with MAIN) | mp
    "ref_stream": "main",      # * main (shared) | mainref (rank seed)
    "max_trim": 8,
    "min_mp_prefix": 3,
    "mode_mp_seed": 1,        # * MAINPREFIX seed in mode model
    "plan_passes": 3,
    "per_token_mp": True,    # per-occurrence mp vs assigned mode
    "per_token_margin_bits": 1.0,
    "main_order": "freq",     # freq | length (dictionary order)
    "main_reorder_ref": True,  # move bases before variants for ref
    # v20 deeper context (* = fixed by DZ20C magic at default)
    "mode_ctx": "prev_top",       # * base=(scls,prev_mode) | scls_class |
                              #   class | scls_coarse | coarse | prev_top
    "lpre_ctx": "coarse",       # * base=(scls) | prev_mode | class |
                              #   coarse | class_only | coarse_only
    "lexact_ctx": "coarse",     # * same choices as lpre_ctx
    "pcase_ctx": "coarse",      # * same choices (pcase+mpcase)
    "sep_ctx_v20": "prev_class",    # * none | prev_mode | prev_class |
                              #   prev_coarse | prev_top (overrides sep_context)
    "sep_seed_div": 1.0,      # * divide sep seed when split
    "ctx_scls": "full",       # * none | sent | full: sep-class bucket
                              #   in bigram/trigram index context key
    "tri_mode": "rank",       # * none | rank | adapt | both | all
    "tri_top_exact": 64,      # * prev exact core rank < this
    "tri_top_main": 32,       # * prev MAIN/MP rank < this
    "tri_top_prefix": 0,      # * prev PREFIX carrier rank < this
    "tri_prev_min": 10,       # * adapt: prev_id seen >= this so far
    "tri_pair_min": 1,        # * pair served >= this before use
    "tri_esc_factor": 3.0,    # * trigram escape = factor*distinct
    "tri_streams": "all",     # * all | exact (index streams using tri)
    "mode_seed_div": 4.0,     # * divide mode seed when split
    "l_seed_div": 1.0,        # * divide L seed when split
    "case_seed_div": 1.0,     # * divide case seed when split
    "sep_seed_style": "shaped",  # * rank (v19) | shaped
    "sep_seed_mass": 1024.0,   # * shaped: prior mass over rank shares
    "sep_seed_top": 0.75,     # * shaped: share of most frequent sep
    "sep_seed_alpha": 1.5,    # * shaped: tail decay exponent
    "top_exact": 64,          # * prev_top contexts: exact rank <
    "top_main": 32,           # * prev_top contexts: MAIN rank <
    "top_prefix": 0,          # * prev_top contexts: carrier rank <
}


# ---------------- core ----------------

def _load_core(core_file=CORE_FILE):
    path = Path(core_file)
    if not path.is_absolute() and not path.exists():
        path = HERE / core_file
    core = [w.strip() for w in path.read_text().splitlines() if w.strip()]
    assert len(set(core)) == len(core)
    return core


CORE = []
CORE_INDEX = {}
PREFIX_INDEX = {}   # prefix string -> (index, L); longest match wins
CORE_CURRENT = CORE_FILE     # file the core was loaded from
CORE_EXPLICIT = False        # set by main() when arg given


def _init_core(core_file=CORE_FILE):
    global CORE, CORE_INDEX, PREFIX_INDEX, CORE_CURRENT
    CORE_CURRENT = core_file
    CORE = _load_core(core_file)
    CORE_INDEX = {w: i for i, w in enumerate(CORE)}
    PREFIX_INDEX = {}
    for i, w in enumerate(CORE):
        for l_val in range(1, min(14, len(w)) + 1):
            p = w[:l_val]
            if p not in PREFIX_INDEX or l_val == len(w):
                PREFIX_INDEX[p] = (i, l_val)


_init_core()

# ---------------- suffix endings table ----------------

ENDINGS = []        # list of suffix strings; id = position
ENDING_ID = {}      # suffix string -> id
ENDING_SEED = []    # adaptive-model seed counts, escape last
ENDINGS_CURRENT = ENDINGS_FILE  # file the table was loaded from
ENDINGS_EXPLICIT = False        # set by main() when arg given


def _init_endings(endings_file=ENDINGS_FILE):
    global ENDINGS, ENDING_ID, ENDING_SEED, ENDINGS_CURRENT
    ENDINGS_CURRENT = endings_file
    path = Path(endings_file)
    if not path.is_absolute() and not path.exists():
        path = HERE / endings_file
    endings, counts, escape = [], [], 0
    for line in path.read_text().splitlines():
        if not line:
            continue
        name, _, c = line.partition("\t")
        if name == "ESCAPE":
            escape = int(c)
        else:
            endings.append("" if name == "-" else name)
            counts.append(int(c))
    assert len(set(endings)) == len(endings)
    total = sum(counts) + escape
    scale = OPTS["ending_seed_total"] / max(1, total)
    ENDINGS = endings
    ENDING_ID = {e: i for i, e in enumerate(endings)}
    ENDING_SEED = [max(1, round(c * scale)) for c in counts] + \
        [max(1, round(escape * scale))]


_init_endings()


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
        b = buf[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, pos
        shift += 7


def _case_kind(word):
    if word == word.lower():
        return "lower"
    if len(word) > 1 and word == word.upper():
        return "caps"
    if word[:1].isupper() and word[1:] == word[1:].lower():
        return "cap"
    return "mixed"


def _core_repr(word):
    """Core representation of a word form, or None.

    Returns (mode, index, L, case, suffix) with reconstruction
    verified.  mode M_EXACT: L in {0,15} or case='caps' with L=0.
    mode M_PREFIX: L 1..14, suffix = remaining lowercase letters.
    """
    if word.isdigit():
        return None
    kind = _case_kind(word)
    if kind == "mixed":
        return None
    lower = word.lower()
    if lower in CORE_INDEX:
        idx = CORE_INDEX[lower]
        if kind == "lower":
            return (M_EXACT, idx, 0, "lower", "")
        if kind == "cap" and CORE[idx][:1].upper() + CORE[idx][1:] == word:
            return (M_EXACT, idx, 15, "cap", "")
        if kind == "caps" and CORE[idx].upper() == word:
            return (M_EXACT, idx, 0, "caps", "")
        return None
    for length in range(min(14, len(lower)), 0, -1):
        hit = PREFIX_INDEX.get(lower[:length])
        if hit is None:
            continue
        idx, l_val = hit
        suffix = lower[l_val:]
        rebuilt_lower = CORE[idx][:l_val] + suffix
        if rebuilt_lower != lower:
            continue
        if kind == "lower":
            rebuilt = rebuilt_lower
        elif kind == "cap":
            rebuilt = rebuilt_lower[:1].upper() + rebuilt_lower[1:]
        else:
            rebuilt = rebuilt_lower.upper()
        if rebuilt != word:
            return None
        return (M_PREFIX, idx, l_val, kind, suffix)
    return None


def _sep_class(sep, first):
    if first:
        return SC_START
    if any(c in sep for c in ".!?"):
        return SC_SENTEND
    if "\n" in sep:
        return SC_NEWLINE
    if sep == " ":
        return SC_SPACE
    return SC_OTHER


_LEXACT_SEED = {SC_START: [2, 40, 1], SC_SENTEND: [2, 40, 1],
                SC_NEWLINE: [20, 10, 1], SC_SPACE: [40, 3, 1],
                SC_OTHER: [40, 4, 1]}
_PCASE_SEED = {SC_START: [2, 20, 1], SC_SENTEND: [2, 20, 1],
               SC_NEWLINE: [8, 6, 1], SC_SPACE: [8, 1, 1],
               SC_OTHER: [8, 2, 1]}
_LPRE_SEED = [1, 6, 20, 22, 12, 7, 4, 2, 1, 1, 1, 1, 1, 1]


def _lexact_seed(scls):
    return _LEXACT_SEED[scls] if OPTS["static_priors"] else [40, 4, 1]


def _pcase_seed(scls):
    return _PCASE_SEED[scls] if OPTS["static_priors"] else [8, 2, 1]


def _lpre_seed():
    return _LPRE_SEED if OPTS["static_priors"] else [1] * 14


# MAINPREFIX case: as-stored prefix dominates (a stored name's
# variant usually keeps its capital; a stored lower word's variant
# is usually lower), except at sentence start where a lower base
# may need Capitalized.
_MPCASE_SEED = {SC_START: [12, 1, 12, 1], SC_SENTEND: [12, 1, 12, 1],
                SC_NEWLINE: [16, 2, 6, 1], SC_SPACE: [24, 3, 1, 1],
                SC_OTHER: [20, 3, 2, 1]}


def _mpcase_seed(scls):
    return _MPCASE_SEED[scls]


def _mode_seed(legacy=False):
    if legacy:
        return [60, 12, 2, 1]
    return [60, 12, 2, 1, OPTS["mode_mp_seed"]]


def _apply_mp_case(base, l_val, suffix, case):
    """Reconstruct a MAINPREFIX / main-ref word.  case is an
    MPC_* symbol; suffix is the lowercase ending string."""
    if case == MPC_STORED:
        return base[:l_val] + suffix
    lowered = base[:l_val].lower() + suffix
    if case == MPC_LOWER:
        return lowered
    if case == MPC_CAP:
        return lowered[:1].upper() + lowered[1:]
    return lowered.upper()


def _ref_seed_counts(n_main):
    """Rank prior for the MAINPREFIX base index (and the
    optional mainref stream): earlier (more frequent) MAIN
    entries are likelier bases, roughly Zipf in rank.  Shared
    formula, nothing transmitted.  Scale/offset swept on
    Carol/Monte Cristo (100/12 beat 300/12 by 2/38 bytes)."""
    return [max(1, round(100.0 / (i + 12))) for i in range(max(1, n_main))]


def _sep_key(prev_mode, prev_scls):
    if OPTS["sep_context"] == "prev_mode":
        return ("sep", prev_mode)
    if OPTS["sep_context"] == "prev_class":
        return ("sep", prev_scls)
    return "sep"


# ---- v20 previous-word class / context keys ----
# Class is decoder-synchronous: previous token mode + its rank in
# the shared core (exact/prefix carrier) or in the transmitted
# MAIN dictionary order (main/mainprefix, frequency order).
def _prev_class(prev_mode, rank):
    if prev_mode is None:
        return 0
    if prev_mode == M_EXACT:
        for i, lim in enumerate((8, 32, 128, 512, 2048)):
            if rank < lim:
                return 1 + i
        return 6
    if prev_mode == M_PREFIX:
        return 7 if rank < 512 else 8
    if prev_mode in (M_MAIN, M_MAINPREFIX):
        return 9 if rank < 16 else 10 if rank < 128 else 11
    return 12  # literal


def _prev_coarse(prev_mode, rank):
    if prev_mode is None:
        return 0
    if prev_mode == M_EXACT:
        return 1 if rank < 32 else 2
    if prev_mode == M_PREFIX:
        return 3
    if prev_mode in (M_MAIN, M_MAINPREFIX):
        return 4
    return 5  # literal


def _scaled(seed, div):
    if div == 1.0:
        return seed
    return [max(1, round(c / div)) for c in seed]


def _sep_seed_counts(n_seps):
    """Separator model seed.  v19 rank seed (scale 200) puts only
    ~11% on the most frequent separator, which is ~73-78% of
    gaps in English books, with ~880 prior mass on the Carol --
    badly shaped and slow to unlearn.  "shaped" is a fixed rank
    prior (separator list is frequency-ordered in the header, so
    rank shares are decoder-known; nothing transmitted): top
    separator gets sep_seed_top share, tail decays as i^-alpha,
    total prior mass sep_seed_mass, floor 1 per separator.
    sep_seed_div then divides (for split contexts)."""
    if OPTS["sep_seed_style"] != "shaped":
        return _scaled(_rank_seed(n_seps, scale=200.0, base=2.0),
                       OPTS["sep_seed_div"])
    top = OPTS["sep_seed_top"]
    alpha = OPTS["sep_seed_alpha"]
    tail = [i ** -alpha for i in range(1, n_seps)]
    tail_total = sum(tail) or 1.0
    shares = [top] + [(1.0 - top) * t / tail_total for t in tail]
    mass = OPTS["sep_seed_mass"]
    return _scaled([1 + round(mass * sh) for sh in shares],
                   OPTS["sep_seed_div"])


def _mode_key(scls, prev_mode, prev_class, prev_coarse,
              prev_id=None, prev_top=False):
    k = OPTS["mode_ctx"]
    if k == "prev_top":
        # Specific frequent previous word, else prev-class model.
        return ("mode", prev_id) if prev_top else \
            ("mode", prev_class)
    if k == "scls_class":
        return ("mode", scls, prev_class)
    if k == "class":
        return ("mode", prev_class)
    if k == "scls_coarse":
        return ("mode", scls, prev_coarse)
    if k == "coarse":
        return ("mode", prev_coarse)
    return ("mode", scls, prev_mode)  # base: v19 (prev mode exists)


def _small_key(name, kind, scls, prev_mode, prev_class, prev_coarse):
    """L / case model key under the chosen context kind."""
    if kind == "prev_mode":
        return (name, scls, prev_mode)
    if kind == "class":
        return (name, scls, prev_class)
    if kind == "coarse":
        return (name, scls, prev_coarse)
    if kind == "class_only":
        return (name, prev_class)
    if kind == "coarse_only":
        return (name, prev_coarse)
    return (name, scls)  # base: v19


def _sep_key2(prev_mode, prev_scls, prev_class, prev_coarse,
              prev_id=None, prev_top=False):
    k = OPTS["sep_ctx_v20"]
    if k == "prev_top":
        # Specific frequent previous word, else prev-coarse model.
        return ("sep", prev_id) if prev_top else \
            ("sep", prev_coarse)
    if k == "prev_mode":
        return ("sep", prev_mode)
    if k == "prev_class":
        return ("sep", prev_class)
    if k == "prev_coarse":
        return ("sep", prev_coarse)
    return _sep_key(prev_mode, prev_scls)


def _index_keys(stream, prev_id, prevprev_id, scls, prev_frequent):
    """(bigram key, trigram pair key or None) for an index stream."""
    if prev_id is None:
        return None, None
    if OPTS["ctx_scls"] == "sent":
        bucket = 1 if scls in (SC_SENTEND, SC_START) else 0
        bigram = (prev_id, bucket)
    elif OPTS["ctx_scls"] == "full":
        bucket = scls
        bigram = (prev_id, bucket)
    else:
        bucket = None
        bigram = prev_id
    pair = None
    if OPTS["tri_mode"] != "none" and prevprev_id is not None and \
            (OPTS["tri_streams"] == "all" or stream == "exact") and \
            (OPTS["tri_mode"] == "all" or prev_frequent):
        pair = (prevprev_id, prev_id)
        if bucket is not None:
            pair = (prevprev_id, prev_id, bucket)
    return bigram, pair


def _rank_frequent(mode, rank, limits=None):
    if limits is None:
        limits = (OPTS["tri_top_exact"], OPTS["tri_top_main"],
                  OPTS["tri_top_prefix"])
    if mode == M_EXACT:
        return rank < limits[0]
    if mode in (M_MAIN, M_MAINPREFIX):
        return rank < limits[1]
    if mode == M_PREFIX:
        return rank < limits[2]
    return False


def _prev_frequent(prev_id, prev_rank_frequent, id_counts):
    k = OPTS["tri_mode"]
    if k == "rank":
        return prev_rank_frequent
    if k == "adapt":
        return prev_id is not None and \
            id_counts[prev_id] >= OPTS["tri_prev_min"]
    if k == "both":
        return prev_rank_frequent or (prev_id is not None and
               id_counts[prev_id] >= OPTS["tri_prev_min"])
    return k == "all"


# ---------------- adaptive models ----------------

class SeededModel:
    """pipeline5.Model with static initial counts (shared prior,
    nothing transmitted)."""

    def __init__(self, counts):
        self.counts = list(counts)
        self.fenwick = Fenwick(len(counts))
        for i, c in enumerate(self.counts):
            if c > 1:
                self.fenwick.add(i, c - 1)

    def update(self, sym):
        self.counts[sym] += 1
        self.fenwick.add(sym, 1)
        if self.fenwick.total >= OPTS["rescale_at"]:
            self.counts = [max(1, c // 2) for c in self.counts]
            self.fenwick = Fenwick(len(self.counts))
            for i, c in enumerate(self.counts):
                if c > 1:
                    self.fenwick.add(i, c - 1)


def _rank_seed(n, scale=40.0, base=4.0):
    return [1 + int(scale / (i + base)) for i in range(n)]


def _exact_seed_counts():
    # Short entries are the frequent exact words (the/and/of sit at
    # the end of the carriers file, so rank seeding cannot work).
    s = OPTS["exact_seed"]
    return [1 + int(s * 60.0 * (0.55 ** max(0, len(w) - 2)))
            for w in CORE]


def _prefix_seed_counts():
    # Carrier usefulness grows with embedded prefixes ~ length.
    s = OPTS["prefix_seed"]
    return [1 + int(s * 2.0 * len(w)) for w in CORE]


# Byte-model prior: terminator and common lowercase letters high.
_BYTE_PRIOR = [1] * 257
for _ch, _w in [("e", 24), ("s", 20), ("t", 18), ("a", 16),
                ("r", 16), ("n", 15), ("i", 14), ("o", 14),
                ("l", 12), ("d", 10), ("u", 8), ("c", 8),
                ("m", 7), ("p", 6), ("g", 6), ("h", 6),
                ("y", 6), ("b", 5), ("f", 5), ("v", 4),
                ("k", 3), ("w", 3), ("'’", 3)]:
    for _c in _ch:
        for _b in _c.encode("utf-8"):
            _BYTE_PRIOR[_b] += _w
_BYTE_PRIOR[TERM] = 80


class Coder:
    """One arithmetic stream; encoder and decoder mirror models."""

    def __init__(self, encoding, data=b"", n_seps=0, n_main=0):
        self.encoding = encoding
        self.core = ArithCore() if encoding else ArithCoreDec(data)
        self.models = {}
        self.n_seps = n_seps
        self.n_main = n_main
        # word-context streams: key -> [Contexts, unigram model]
        self.streams = {}
        self.ctx_activate = OPTS["ctx_activate"]

    # -- generic adaptive symbol --
    def _model(self, key, counts):
        m = self.models.get(key)
        if m is None:
            m = SeededModel(counts)
            self.models[key] = m
        return m

    def sym(self, key, counts, value=None):
        model = self._model(key, counts)
        if self.encoding:
            lo = model.fenwick.prefix(value)
            self.core.encode_range(lo, lo + model.counts[value],
                                   model.fenwick.total)
            model.update(value)
            return value
        total = model.fenwick.total
        cum = self.core.get_cum(total)
        value = model.fenwick.find(cum)
        lo = model.fenwick.prefix(value)
        self.core.narrow(lo, lo + model.counts[value], total)
        model.update(value)
        return value

    # -- word-context index stream (v15 StreamCoder, shared core) --
    def _stream(self, name, seed_counts):
        st = self.streams.get(name)
        if st is None:
            st = [Contexts(), SeededModel(seed_counts), Contexts()]
            self.streams[name] = st
        return st

    def index(self, name, seed_counts, prev_id, value=None,
              pair_id=None):
        """Index symbol with order-1 follower context (prev_id)
        and optional order-2 context (pair_id = previous two
        words).  Trigram model escapes to the bigram follower
        model, which escapes to the unigram model (PPM-style);
        escape count = tri_esc_factor * distinct followers.
        Both context levels learn every occurrence they are
        offered, hit or miss, so backoff models stay trained."""
        ctx, model, tri = self._stream(name, seed_counts)
        active = prev_id is not None and \
            ctx.used[prev_id] >= self.ctx_activate
        tri_active = False
        if pair_id is not None and \
                tri.used[pair_id] >= OPTS["tri_pair_min"]:
            tri_active = tri.get(pair_id)[2] > 0
        if self.encoding:
            done = False
            if tri_active:
                order, counts, total = tri.get(pair_id)
                esc = max(1, int(OPTS["tri_esc_factor"] * len(order)))
                if value in counts:
                    cum = 0
                    for t in order:
                        if t == value:
                            break
                        cum += counts[t]
                    self.core.encode_range(cum, cum + counts[value],
                                           total + esc)
                    done = True
                else:
                    self.core.encode_range(total, total + esc,
                                           total + esc)
            if not done:
                if active:
                    order, counts, total = ctx.get(prev_id)
                    esc = max(1, int(OPTS["esc_factor"] * len(order)))
                    if value in counts:
                        cum = 0
                        for t in order:
                            if t == value:
                                break
                            cum += counts[t]
                        self.core.encode_range(cum, cum + counts[value],
                                               total + esc)
                    else:
                        self.core.encode_range(total, total + esc,
                                               total + esc)
                        self._index_global(model, value)
                else:
                    self._index_global(model, value)
            if active:
                ctx.learn(prev_id, value)
            if prev_id is not None:
                ctx.served(prev_id)
            if pair_id is not None:
                tri.learn(pair_id, value)
                tri.served(pair_id)
            return value
        # decode
        value = None
        if tri_active:
            order, counts, total = tri.get(pair_id)
            esc = max(1, int(OPTS["tri_esc_factor"] * len(order)))
            cum = self.core.get_cum(total + esc)
            acc = 0
            for t in order:
                if cum < acc + counts[t]:
                    value, lo, hi = t, acc, acc + counts[t]
                    break
                acc += counts[t]
            if value is None:
                self.core.narrow(total, total + esc, total + esc)
            else:
                self.core.narrow(lo, hi, total + esc)
        if value is None:
            if active:
                order, counts, total = ctx.get(prev_id)
                esc = max(1, int(OPTS["esc_factor"] * len(order)))
                cum = self.core.get_cum(total + esc)
                acc = 0
                for t in order:
                    if cum < acc + counts[t]:
                        value, lo, hi = t, acc, acc + counts[t]
                        break
                    acc += counts[t]
                if value is None:
                    self.core.narrow(total, total + esc, total + esc)
                    value = self._index_global(model)
                else:
                    self.core.narrow(lo, hi, total + esc)
            else:
                value = self._index_global(model)
        if active:
            ctx.learn(prev_id, value)
        if prev_id is not None:
            ctx.served(prev_id)
        if pair_id is not None:
            tri.learn(pair_id, value)
            tri.served(pair_id)
        return value

    def _index_global(self, model, value=None):
        if self.encoding:
            lo = model.fenwick.prefix(value)
            self.core.encode_range(lo, lo + model.counts[value],
                                   model.fenwick.total)
            model.update(value)
            return value
        total = model.fenwick.total
        cum = self.core.get_cum(total)
        value = model.fenwick.find(cum)
        lo = model.fenwick.prefix(value)
        self.core.narrow(lo, lo + model.counts[value], total)
        model.update(value)
        return value

    # -- byte sequence with terminator, order-1 context --
    def bytes_seq(self, data=None, start_ctx=TERM):
        """Encode bytes+TERM, or decode until TERM.  Context is the
        previous byte (start_ctx for the first)."""
        if self.encoding:
            ctx = start_ctx
            for b in list(data) + [TERM]:
                self.sym(("byte", ctx), _BYTE_PRIOR, b)
                ctx = b
            return data
        out = bytearray()
        ctx = start_ctx
        while True:
            b = self.sym(("byte", ctx), _BYTE_PRIOR)
            if b == TERM:
                return bytes(out)
            out.append(b)
            ctx = b

    # -- suffix via endings index, escape to literal bytes --
    def _ending_key(self, start_ctx):
        if OPTS["ending_context"] == "lastbyte":
            return ("ending", start_ctx)
        return "ending"

    def _sym_cost(self, key, counts, value):
        """-log2 p(value) under the current adaptive state."""
        model = self.models.get(key)
        if model is None:
            total = sum(counts)
            return -math.log2(counts[value] / total)
        return -math.log2(model.counts[value] / model.fenwick.total)

    def _bytes_cost(self, data, start_ctx):
        cost, ctx = 0.0, start_ctx
        for b in list(data) + [TERM]:
            cost += self._sym_cost(("byte", ctx), _BYTE_PRIOR, b)
            ctx = b
        return cost

    def index_cost(self, name, seed_counts, prev_id, value,
                   pair_id=None):
        """-log2 p of an index symbol under current state."""
        st = self.streams.get(name)
        if st is None:
            return -math.log2(seed_counts[value] / sum(seed_counts))
        ctx, model, tri = st
        unigram = -math.log2(model.counts[value] /
                             model.fenwick.total)
        if prev_id is None or ctx.used[prev_id] < self.ctx_activate:
            bigram = unigram
        else:
            _order, counts, total = ctx.get(prev_id)
            esc = max(1, int(OPTS["esc_factor"] * len(_order)))
            if value in counts:
                bigram = -math.log2(counts[value] / (total + esc))
            else:
                bigram = -math.log2(esc / (total + esc)) + unigram
        if pair_id is None or \
                tri.used[pair_id] < OPTS["tri_pair_min"]:
            return bigram
        _order, counts, total = tri.get(pair_id)
        if total == 0:
            return bigram
        esc = max(1, int(OPTS["tri_esc_factor"] * len(_order)))
        if value in counts:
            return -math.log2(counts[value] / (total + esc))
        return -math.log2(esc / (total + esc)) + bigram

    def suffix_cost(self, suffix, start_ctx=TERM):
        key = self._ending_key(start_ctx)
        escape_id = len(ENDINGS)
        literal = self._sym_cost(key, ENDING_SEED, escape_id) + \
            self._bytes_cost(
                suffix.encode("utf-8", "surrogateescape"), start_ctx)
        eid = ENDING_ID.get(suffix)
        if eid is None:
            return literal
        return min(self._sym_cost(key, ENDING_SEED, eid), literal)

    def suffix(self, suffix=None, start_ctx=TERM, stats=None):
        """Encode a suffix string, or decode one.  One arithmetic
        symbol: ending id, or escape (last id) + literal bytes."""
        key = self._ending_key(start_ctx)
        escape_id = len(ENDINGS)
        if self.encoding:
            data = suffix.encode("utf-8", "surrogateescape")
            literal_cost = self._sym_cost(key, ENDING_SEED, escape_id) \
                + self._bytes_cost(data, start_ctx)
            eid = ENDING_ID.get(suffix)
            ending_cost = None
            if eid is not None:
                ending_cost = self._sym_cost(key, ENDING_SEED, eid)
            use_ending = eid is not None and (
                OPTS["ending_choice"] == "always_table"
                or ending_cost <= literal_cost)
            if stats is not None:
                stats["suffix_total"] += 1
                stats["suffix_bits_literal_model"] += literal_cost
                stats["suffix_bits_chosen"] += \
                    ending_cost if use_ending else literal_cost
                stats["suffix_ending" if use_ending
                      else "suffix_literal"] += 1
                if eid is not None:
                    stats["suffix_in_table"] += 1
            if use_ending:
                self.sym(key, ENDING_SEED, eid)
            else:
                self.sym(key, ENDING_SEED, escape_id)
                self.bytes_seq(data, start_ctx=start_ctx)
            return suffix
        eid = self.sym(key, ENDING_SEED)
        if eid == escape_id:
            return self.bytes_seq(start_ctx=start_ctx).decode(
                "utf-8", "surrogateescape")
        return ENDINGS[eid]


# ---------------- v19 MAIN-carrier planning ----------------
# Encoder-only.  The decoder mirrors the stream; it never needs
# the plan.  Costs are calibrated bit estimates: adaptive-model
# priors (the actual seeds) plus usage counts from the current
# plan, p ~= (seed + usage/2) / (seed_total + total/2), the
# average over a stream in which counts grow from seed to final.
# Measured v18 averages this reproduces: PREFIX token ~29-32
# bits (carrier index ~12.3, L ~2.6, case ~0.4, suffix ~11-14,
# mode ~5.8), MAIN token ~9-13 (index 5.8 Carol / 9.7 Monte /
# 10.4 W&P), MAIN entry storage ~26-29 bits.  The v18 MAIN
# selection estimate (prefix 13, main 5, store 18) is kept
# unchanged for the initial MAIN set so the carrier effect is
# measured against DZ18C, not against a repriced dictionary.

def _initial_main(counts, reps, n_tokens):
    """v18 MAIN selection, unchanged."""
    main_words = []
    for word, c in counts.most_common():
        if c < OPTS["main_min_count"]:
            continue
        rep = reps[word]
        if rep is not None and rep[0] == M_EXACT:
            continue
        alt = _repr_cost_bits(word, rep, c, n_tokens)
        if rep is not None:
            if OPTS["main_ending_aware"] and rep[4] in ENDING_ID:
                store = 12.0 + 6.0
            else:
                store = 12.0 + 2.2 * (len(rep[4].encode(
                    "utf-8", "surrogateescape")) + 1)
        else:
            store = 4.0 + 3.2 * len(word.encode(
                "utf-8", "surrogateescape"))
        if c * (alt - 5.0) - store > OPTS["main_min_saving_bits"]:
            main_words.append(word)
    return main_words


def _is_exact(rep):
    return rep is not None and rep[0] == M_EXACT


def _default_mode(word, reps, main_set):
    if word in main_set:
        return M_MAIN
    rep = reps[word]
    if _is_exact(rep):
        return M_EXACT
    return M_PREFIX if rep is not None else M_LITERAL


def _make_costs(counts, reps, main_words, assignment, entry_form):
    main_rank = {w: i for i, w in enumerate(main_words)}
    mode_usage = Counter()
    carrier_usage = Counter()
    suffix_usage = Counter()
    l_usage = Counter()
    trim_usage = Counter()
    main_stream_usage = Counter()   # per base word
    mp_stream_usage = Counter()
    ref_usage = Counter()
    form_usage = Counter()
    for word, c in counts.items():
        mode, cand = assignment[word]
        mode_usage[mode] += c
        rep = reps[word]
        if mode == M_PREFIX:
            carrier_usage[rep[1]] += c
            suffix_usage[rep[4]] += c
            l_usage[rep[2]] += c
        elif mode == M_MAIN:
            main_stream_usage[word] += c
        elif mode == M_MAINPREFIX:
            base, trim, _case, suffix, _l = cand
            if OPTS["mp_stream"] == "main":
                main_stream_usage[base] += c
            else:
                mp_stream_usage[base] += c
            suffix_usage[suffix] += c
            trim_usage[trim] += 1 * c
    for word in main_words:
        form, cand = entry_form[word]
        form_usage[form] += 1
        rep = reps[word]
        if form == 0 and rep is not None:
            carrier_usage[rep[1]] += 1
            suffix_usage[rep[4]] += 1
            l_usage[rep[2]] += 1
        elif form == 2:
            base, trim, _case, suffix, _l = cand
            ref_usage[base] += 1
            suffix_usage[suffix] += 1
            trim_usage[trim] += 1
            if OPTS["ref_stream"] == "main":
                main_stream_usage[base] += 1
    total_tokens = sum(counts.values())
    total_carrier = sum(carrier_usage.values())
    total_suffix = sum(suffix_usage.values())
    total_l = sum(l_usage.values())
    total_trim = sum(trim_usage.values())
    total_main_stream = sum(main_stream_usage.values())
    total_mp_stream = sum(mp_stream_usage.values())
    total_refs = sum(ref_usage.values())
    escape_usage = sum(c for s, c in suffix_usage.items()
                       if s not in ENDING_ID)
    # Prior pseudo-usage for symbols absent from the initial
    # (v18) plan: without it the estimator prices MAINPREFIX
    # mode at ~17 bits and main-ref form at ~8 bits on pass 1
    # (actual ~7.5 and ~2.5), and the plan only converges after
    # many feedback passes.  max() lets real usage take over.
    mode_usage[M_MAINPREFIX] = max(mode_usage[M_MAINPREFIX],
                                   0.004 * total_tokens)
    form_usage[2] = max(form_usage[2], 0.15 * len(main_words))
    trim_prior_total = 0.005 * total_tokens
    for t, share in enumerate(
            [0.49, 0.15, 0.25, 0.07, 0.02, 0.01, 0.005, 0.003, 0.002]):
        trim_usage[t] = max(trim_usage[t], share * trim_prior_total)
    total_trim = max(total_trim, trim_prior_total)
    main_seed = _rank_seed(max(1, len(main_words)), scale=30.0)
    main_seed_total = sum(main_seed)
    ref_seed = _ref_seed_counts(len(main_words))
    ref_seed_total = sum(ref_seed)
    mode_seed = _mode_seed()
    ending_seed_total = sum(ENDING_SEED)
    byte_prior_total = sum(_BYTE_PRIOR)
    cache = {}

    def bits(seed, seed_total, usage, total):
        return -math.log2((seed + 0.5 * usage) /
                          (seed_total + 0.5 * total))

    def memo(key, fn):
        v = cache.get(key)
        if v is None:
            v = fn()
            cache[key] = v
        return v

    def mode_bits(mode):
        return memo(("mode", mode), lambda: bits(
            mode_seed[mode], sum(mode_seed), mode_usage[mode],
            total_tokens))

    def main_index_bits(base):
        def f():
            rank = main_rank.get(base, len(main_words))
            seed = main_seed[rank] if rank < len(main_seed) else 1
            return bits(seed, main_seed_total,
                        main_stream_usage[base], total_main_stream)
        return memo(("mainidx", base), f)

    def mp_index_bits(base):
        if OPTS["mp_stream"] == "main":
            return main_index_bits(base)
        def f():
            rank = main_rank.get(base, len(main_words))
            seed = ref_seed[rank] if rank < len(ref_seed) else 1
            return bits(seed, ref_seed_total,
                        mp_stream_usage[base], total_mp_stream)
        return memo(("mpidx", base), f)

    def ref_index_bits(base):
        # Dictionary block comes first: token counts have not
        # trained the unigram model yet, only the seed and
        # earlier dictionary references have.
        def f():
            rank = main_rank.get(base, len(main_words))
            if OPTS["ref_stream"] == "main":
                seed = main_seed[rank] if rank < len(main_seed) else 1
                return bits(seed, main_seed_total,
                            ref_usage[base], total_refs)
            seed = ref_seed[rank] if rank < len(ref_seed) else 1
            return bits(seed, ref_seed_total,
                        ref_usage[base], total_refs)
        return memo(("refidx", base), f)

    def prefix_index_bits(idx):
        return memo(("preidx", idx), lambda: bits(
            1, len(CORE), carrier_usage[idx], total_carrier))

    def byte_seq_bits(data):
        return 0.82 * sum(-math.log2(_BYTE_PRIOR[b] / byte_prior_total)
                          for b in list(data) + [TERM])

    def suffix_bits(suffix):
        def f():
            escape = bits(ENDING_SEED[-1], ending_seed_total,
                          escape_usage, total_suffix) + \
                byte_seq_bits(suffix.encode("utf-8", "surrogateescape"))
            eid = ENDING_ID.get(suffix)
            if eid is None:
                return escape
            table = bits(ENDING_SEED[eid], ending_seed_total,
                         suffix_usage[suffix], total_suffix)
            return min(table, escape)
        return memo(("suffix", suffix), f)

    def l_bits(l_val):
        return memo(("l", l_val), lambda: bits(
            _LPRE_SEED[l_val - 1], sum(_LPRE_SEED),
            l_usage[l_val], total_l))

    def trim_bits(trim):
        return memo(("trim", trim), lambda: bits(
            TRIM_SEED[trim], sum(TRIM_SEED),
            trim_usage[trim], total_trim))

    def mainform_bits(form):
        return memo(("form", form), lambda: bits(
            MAINFORM_SEED[form], sum(MAINFORM_SEED),
            form_usage[form], len(main_words)))

    pcase = {"lower": 0.35, "cap": 1.3, "caps": 3.5}
    mpcase = [0.3, 4.0, 2.1, 4.5]

    def token_bits(word, mode, cand=None):
        rep = reps[word]
        if mode == M_EXACT:
            return mode_bits(mode) + 8.0
        if mode == M_PREFIX:
            return (mode_bits(mode) + prefix_index_bits(rep[1]) +
                    l_bits(rep[2]) + pcase[rep[3]] +
                    suffix_bits(rep[4]))
        if mode == M_LITERAL:
            return mode_bits(mode) + byte_seq_bits(
                word.encode("utf-8", "surrogateescape"))
        if mode == M_MAIN:
            return mode_bits(mode) + main_index_bits(word)
        base, trim, case, suffix, _l = cand
        return (mode_bits(mode) + mp_index_bits(base) +
                trim_bits(trim) + mpcase[case] + suffix_bits(suffix))

    def store_bits(word, form, cand=None):
        rep = reps[word]
        if form == 0:
            return (mainform_bits(0) + 0.05 +
                    prefix_index_bits(rep[1]) + l_bits(rep[2]) +
                    pcase[rep[3]] + suffix_bits(rep[4]))
        if form == 1:
            return mainform_bits(1) + byte_seq_bits(
                word.encode("utf-8", "surrogateescape"))
        base, trim, case, suffix, _l = cand
        return (mainform_bits(2) + ref_index_bits(base) +
                trim_bits(trim) + mpcase[case] + suffix_bits(suffix))

    return {"mode_bits": mode_bits, "main_index_bits": main_index_bits,
            "mp_index_bits": mp_index_bits,
            "ref_index_bits": ref_index_bits,
            "token_bits": token_bits, "store_bits": store_bits,
            "suffix_bits": suffix_bits, "trim_bits": trim_bits,
            "main_rank": main_rank,
            "total_main_stream": total_main_stream,
            "main_seed_total": main_seed_total}


def _bases_by3(base_words):
    by3 = {}
    for base in base_words:
        if base.isdigit() or len(base) < OPTS["min_mp_prefix"]:
            continue
        by3.setdefault(base.lower()[:3], []).append(
            (base, base.lower()))
    return by3


def _candidates(word, by3, costs, kind="mp", earlier_than=None,
                topk=3):
    """Best carrier candidates for a form, cheapest first.
    Candidate = (base, trim, case, suffix, L).  kind 'mp' prices
    a MAINPREFIX token, kind 'ref' prices dictionary storage as
    a main-reference (base must precede the entry)."""
    if word.isdigit():
        return []
    wl = word.lower()
    main_rank = costs["main_rank"]
    out = []
    for base, bl in by3.get(wl[:3], ()):
        if base == word:
            continue
        if earlier_than is not None and \
                main_rank.get(base, 1 << 30) >= earlier_than:
            continue
        lcp = 0
        maxl = min(len(bl), len(wl))
        while lcp < maxl and bl[lcp] == wl[lcp]:
            lcp += 1
        if lcp < OPTS["min_mp_prefix"]:
            continue
        for l_val in range(lcp,
                           max(OPTS["min_mp_prefix"] - 1, lcp - 3), -1):
            trim = len(bl) - l_val
            if trim > OPTS["max_trim"]:
                continue
            suffix = wl[l_val:]
            case = None
            for cand_case in (MPC_STORED, MPC_LOWER,
                              MPC_CAP, MPC_CAPS):
                if _apply_mp_case(base, l_val, suffix,
                                  cand_case) == word:
                    case = cand_case
                    break
            if case is None:
                continue
            cand = (base, trim, case, suffix, l_val)
            if kind == "mp":
                cost = costs["token_bits"](word, M_MAINPREFIX, cand)
            else:
                cost = costs["store_bits"](word, 2, cand)
            out.append((cost, cand))
    out.sort(key=lambda x: x[0])
    deduped, seen = [], set()
    for cost, cand in out:
        if cand[0] in seen:
            continue
        seen.add(cand[0])
        deduped.append((cost, cand))
        if len(deduped) >= topk:
            break
    return deduped


def _plan_once(counts, reps, main0, costs):
    if OPTS["main_order"] == "length":
        # Shorter entries first: a base is usually shorter than
        # its variants, so more main-reference storage becomes
        # legal (base must precede variant).  Index seeds are
        # flat past the first few dozen ranks, so moving a
        # frequent long entry later costs almost nothing.
        main0 = sorted(main0, key=lambda w: (len(w), -counts[w]))
    main_set = set(main0)
    main_rank = {w: i for i, w in enumerate(main0)}
    by3 = _bases_by3(main0)
    assignment = {w: (_default_mode(w, reps, main_set), None)
                  for w in counts}
    entry_form = {w: (0 if reps[w] is not None else 1, None)
                  for w in main0}
    cand_cache = {}

    def cands(word, kind="mp", earlier_than=None):
        key = (word, kind, earlier_than)
        v = cand_cache.get(key)
        if v is None:
            v = _candidates(word, by3, costs, kind, earlier_than)
            cand_cache[key] = v
        return v

    def default_total(word):
        mode = _default_mode(word, reps, main_set)
        if mode == M_MAIN:
            mode = M_PREFIX if reps[word] is not None else M_LITERAL
        return counts[word] * costs["token_bits"](word, mode), mode

    threshold = OPTS["mp_threshold_bits"]
    # 1. Non-MAIN forms -> MAINPREFIX.
    if OPTS["mp_nonmain"]:
        for word, c in counts.items():
            if word in main_set or _is_exact(reps[word]):
                continue
            cs = cands(word)
            if not cs:
                continue
            cur_total, _mode = default_total(word)
            if cur_total - c * cs[0][0] > threshold:
                assignment[word] = (M_MAINPREFIX, cs[0][1])
    # 2. MAIN forms: best storage (core/literal vs main-ref) and
    #    best alternative to staying in the dictionary.
    stay, alt = {}, {}
    for word in main0:
        c = counts[word]
        default_form = entry_form[word][0]
        best_store = costs["store_bits"](word, default_form)
        if OPTS["dict_ref"]:
            cs = cands(word, kind="ref",
                       earlier_than=main_rank[word])
            if cs and cs[0][0] < best_store - \
                    OPTS["ref_threshold_bits"]:
                best_store = cs[0][0]
                entry_form[word] = (2, cs[0][1])
        stay[word] = best_store + c * costs["token_bits"](
            word, M_MAIN)
        # Drop only to MAINPREFIX: dropping to core-prefix /
        # literal would be repricing the v18 MAIN selection,
        # not a carrier effect, and is out of scope here.
        options = []
        if OPTS["mp_drop_main"]:
            cs = cands(word)
            if cs:
                options.append((c * cs[0][0],
                                (M_MAINPREFIX, cs[0][1])))
        alt[word] = min(options, key=lambda x: x[0]) \
            if options else (float("inf"), (M_MAIN, None))
    # Dependents of each base: forms whose current plan uses it.
    dependents = {}
    for word, (mode, cand) in assignment.items():
        if mode == M_MAINPREFIX and word not in main_set:
            c = counts[word]
            fb_total, _ = default_total(word)
            for cost, cand2 in cands(word):
                if cand2[0] != cand[0]:
                    fb_total = min(fb_total, c * cost)
                    break
            loss = fb_total - c * cands(word)[0][0]
            if loss > 0:
                dependents.setdefault(cand[0], []).append(
                    (word, loss, "mp"))
    for word in main0:
        form, cand = entry_form[word]
        if form == 2:
            loss = costs["store_bits"](
                word, 0 if reps[word] is not None else 1) - \
                costs["store_bits"](word, 2, cand)
            if loss > 0:
                dependents.setdefault(cand[0], []).append(
                    (word, loss, "ref"))
    # 3. Greedy drops, charging dependent fallback loss.
    dropped = set()

    def fallback_action(word, banned):
        c = counts[word]
        fb_total, fb_mode = default_total(word)
        best = (fb_total, (fb_mode, None))
        for cost, cand in cands(word):
            if cand[0] not in banned:
                if c * cost < best[0]:
                    best = (c * cost, (M_MAINPREFIX, cand))
                break
        return best

    drop_order = sorted(
        (w for w in main0 if stay[w] - alt[w][0] > threshold),
        key=lambda w: -(stay[w] - alt[w][0]))
    for word in drop_order:
        alt_total, alt_action = alt[word]
        if alt_action[0] == M_MAINPREFIX and \
                alt_action[1][0] in dropped:
            alt_total, alt_action = fallback_action(
                word, dropped | {word})
        stay_total = stay[word]
        form, cand = entry_form[word]
        if form == 2 and cand[0] in dropped:
            stay_total += costs["store_bits"](
                word, 0 if reps[word] is not None else 1) - \
                costs["store_bits"](word, 2, cand)
        deps = []
        dep_loss = 0.0
        for dep_word, loss, kind in dependents.get(word, []):
            if dep_word == word:
                continue
            if kind == "ref" and dep_word in dropped:
                continue
            deps.append((dep_word, loss, kind))
            dep_loss += loss
        # Dropped forms now riding on this base as MAINPREFIX.
        for dep_word in dropped:
            mode, cand = assignment[dep_word]
            if mode == M_MAINPREFIX and cand[0] == word:
                fb_total, _fb = fallback_action(
                    dep_word, dropped | {word})
                loss = fb_total - counts[dep_word] * \
                    costs["token_bits"](dep_word, mode, cand)
                if loss > 0:
                    deps.append((dep_word, loss, "mp"))
                    dep_loss += loss
        if stay_total - alt_total - dep_loss > threshold:
            dropped.add(word)
            assignment[word] = alt_action
            for dep_word, _loss, kind in deps:
                if kind == "ref":
                    entry_form[dep_word] = (
                        0 if reps[dep_word] is not None else 1, None)
                else:
                    _total, action = fallback_action(
                        dep_word, dropped)
                    assignment[dep_word] = action
    main_words = [w for w in main0 if w not in dropped]
    entry_form = {w: entry_form[w] for w in main_words}
    # Repair: no assignment/entry may reference a dropped base
    # (a dependent reassigned during the greedy pass could have
    # landed on a base dropped later).
    main_final = set(main_words)
    final_rank = {w: i for i, w in enumerate(main_words)}
    for word, (mode, cand) in list(assignment.items()):
        if mode == M_MAINPREFIX and cand[0] not in main_final:
            _total, action = fallback_action(word, dropped)
            assignment[word] = action
    for word in main_words:
        form, cand = entry_form[word]
        if form == 2 and (cand[0] not in main_final or
                          final_rank[cand[0]] >= final_rank[word]):
            entry_form[word] = (
                0 if reps[word] is not None else 1, None)
    reorder_moves = 0
    if OPTS["main_reorder_ref"]:
        # Move a later base to just before a variant entry when
        # main-reference storage then saves more than any ref
        # entry the move breaks (mutual pairs net out).  Index
        # seeds are flat past the first few dozen ranks and the
        # moved base only gains seed, so rank shifts are ~free.
        while True:
            rank = {w: i for i, w in enumerate(main_words)}
            best = None
            for word in main_words:
                form, cand = entry_form[word]
                cur_store = costs["store_bits"](word, form, cand)
                for cost, cand2 in cands(word, kind="ref"):
                    base = cand2[0]
                    if base not in rank or rank[base] < rank[word]:
                        continue
                    saving = cur_store - cost
                    if saving <= 4.0:
                        continue
                    loss = 0.0
                    bform, bcand = entry_form[base]
                    if bform == 2 and rank[bcand[0]] >= rank[word]:
                        loss = costs["store_bits"](
                            base, 0 if reps[base] is not None
                            else 1) - costs["store_bits"](
                                base, 2, bcand)
                    net = saving - loss
                    if best is None or net > best[0]:
                        best = (net, word, cand2, loss)
                    break
            if best is None or best[0] <= 4.0:
                break
            _net, word, cand2, loss = best
            base = cand2[0]
            bform, bcand = entry_form[base]
            rank = {w: i for i, w in enumerate(main_words)}
            if bform == 2 and rank[bcand[0]] >= rank[word]:
                entry_form[base] = (
                    0 if reps[base] is not None else 1, None)
            main_words.remove(base)
            main_words.insert(main_words.index(word), base)
            entry_form[word] = (2, cand2)
            reorder_moves += 1
            if reorder_moves > 2000:
                break
    stats = {
        "reorder_moves": reorder_moves,
        "mp_forms": sum(1 for m, _ in assignment.values()
                        if m == M_MAINPREFIX),
        "mp_tokens": sum(counts[w] for w, (m, _) in
                         assignment.items() if m == M_MAINPREFIX),
        "main_dropped": len(dropped),
        "ref_entries": sum(1 for f, _ in entry_form.values()
                           if f == 2),
    }
    return main_words, assignment, entry_form, stats


def _plan(counts, reps, n_tokens):
    main0 = _initial_main(counts, reps, n_tokens)
    main_set = set(main0)
    assignment = {w: (_default_mode(w, reps, main_set), None)
                  for w in counts}
    entry_form = {w: (0 if reps[w] is not None else 1, None)
                  for w in main0}
    costs = _make_costs(counts, reps, main0, assignment, entry_form)
    main_words, stats = main0, {}
    for _ in range(max(1, OPTS["plan_passes"])):
        main_words, assignment, entry_form, stats = _plan_once(
            counts, reps, main0, costs)
        costs = _make_costs(counts, reps, main_words, assignment,
                            entry_form)
    if OPTS["carrier_admit"]:
        main_words, assignment, entry_form, admit_stats = \
            _carrier_admit(counts, reps, main_words, assignment,
                           entry_form, costs)
        stats.update(admit_stats)
    stats["main_entries"] = len(main_words)
    stats["main_initial"] = len(main0)
    cand_map = {}
    if OPTS["per_token_mp"]:
        by3 = _bases_by3(main_words)
        for word in counts:
            if _is_exact(reps[word]):
                continue
            cs = _candidates(word, by3, costs)
            if cs:
                cand_map[word] = cs[0][1]
    return main_words, assignment, entry_form, stats, cand_map


def _carrier_admit(counts, reps, main_words, assignment,
                   entry_form, costs):
    """Optional extension, off by default: admit a non-MAIN form
    as a new MAIN entry when its value as a carrier for variants
    (plus any saving on its own tokens) beats its storage cost.
    Reported separately because own-token savings conflate with
    repricing the v18 MAIN selection estimate."""
    main_set = set(main_words)
    # Relations: candidate base -> [(form, cand)] for non-exact
    # forms sharing a >=3-letter prefix.
    pool = [w for w in counts if not _is_exact(reps[w])
            and not w.isdigit()]
    by3 = _bases_by3(pool)
    relations = {}
    for word in pool:
        if word in main_set:
            continue
        for _cost, cand in _candidates(word, by3, costs, topk=8):
            if cand[0] not in main_set:
                relations.setdefault(cand[0], []).append((word, cand))
    admitted = 0
    # Current total cost per form under the plan.
    def form_total(word):
        mode, cand = assignment[word]
        total = counts[word] * costs["token_bits"](word, mode, cand)
        if word in entry_form:
            form, ecand = entry_form[word]
            total += costs["store_bits"](word, form, ecand)
        return total

    current = {w: form_total(w) for w in pool}
    while True:
        best = None
        cand_bases = [(b, []) for b in pool] \
            if OPTS["admit_mode"] == "own_only" \
            else list(relations.items())
        for base, variants in cand_bases:
            if base in main_set:
                continue
            family_tokens = counts[base] + sum(
                counts[w] for w, _ in variants)
            # Index cost for a newly admitted entry: seed 1 at
            # the end of the dictionary, usage = family tokens.
            idx_bits = -math.log2(
                (1 + 0.5 * family_tokens) /
                (costs["main_seed_total"] +
                 0.5 * (costs["total_main_stream"] + family_tokens)))
            mp_mode = costs["mode_bits"](M_MAINPREFIX)
            carrier_benefit = 0.0
            switches = []
            for word, cand in variants:
                if word in main_set:
                    continue
                _b, trim, case, suffix, _l = cand
                mp_bits = (mp_mode + idx_bits +
                           costs["trim_bits"](trim) +
                           [0.3, 4.0, 2.1, 4.5][case] +
                           costs["suffix_bits"](suffix))
                saving = current[word] - counts[word] * mp_bits
                if saving > 0:
                    carrier_benefit += saving
                    switches.append((word, cand, saving))
            if not switches and OPTS["admit_mode"] != "own_only":
                continue
            own_mode, own_cand = assignment[base]
            own_cur = counts[base] * costs["token_bits"](
                base, own_mode, own_cand)
            own_main = counts[base] * (
                costs["mode_bits"](M_MAIN) + idx_bits)
            own_benefit = 0.0 if OPTS["admit_mode"] == \
                "carrier_only" else max(0.0, own_cur - own_main)
            store = costs["store_bits"](
                base, 0 if reps[base] is not None else 1)
            net = carrier_benefit + own_benefit - store
            if best is None or net > best[0]:
                best = (net, base, switches, own_benefit > 0,
                        carrier_benefit, own_benefit, store)
        if best is None or best[0] <= OPTS["admit_threshold_bits"]:
            break
        _net, base, switches, switch_own, _cb, _ob, _store = best
        main_words.append(base)
        main_set.add(base)
        entry_form[base] = (0 if reps[base] is not None else 1, None)
        admitted += 1
        if switch_own:
            assignment[base] = (M_MAIN, None)
        current[base] = form_total(base)
        for word, cand, _saving in switches:
            if word in entry_form:
                del entry_form[word]
                main_words.remove(word)
                main_set.discard(word)
            assignment[word] = (M_MAINPREFIX, cand)
            current[word] = counts[word] * costs["token_bits"](
                word, M_MAINPREFIX, cand)
        # A switched form may itself have been a candidate base;
        # relations keyed by it are now stale but harmless: it is
        # in main_set only if admitted, otherwise it can still be
        # admitted later on its remaining variant value.
    stats = {"admitted_bases": admitted,
             "mp_forms": sum(1 for m, _ in assignment.values()
                             if m == M_MAINPREFIX),
             "mp_tokens": sum(counts[w] for w, (m, _) in
                              assignment.items()
                              if m == M_MAINPREFIX),
             "ref_entries": sum(1 for f, _ in entry_form.values()
                                if f == 2)}
    return main_words, assignment, entry_form, stats



# ---------------- encode ----------------

def _tokenize(text):
    items = []  # (sep_before, word)
    pos = 0
    pending = ""
    for m in WORD_RE.finditer(text):
        pending = text[pos:m.start()]
        items.append((pending, m.group()))
        pos = m.end()
    trailing = text[pos:]
    return items, trailing


def _repr_cost_bits(word, rep, count, total_tokens):
    """Estimated per-occurrence bits of core/literal representation."""
    if rep is None:
        return 4.0 + 3.2 * len(word.encode("utf-8", "surrogateescape"))
    mode, idx, l_val, case, suffix = rep
    if mode == M_EXACT:
        return 4.0  # mode + index (bigram) + L, rough average
    if OPTS["main_ending_aware"] and suffix in ENDING_ID:
        return 7.0 + 6.0
    return 7.0 + 2.2 * (len(suffix.encode("utf-8",
                                            "surrogateescape")) + 1)


def encode_bytes(raw, checksum=False):
    """Encode to a plain DZ20D blob under the currently loaded
    tables; checksum=True wraps the finished blob in DZ20K
    (dz20_checksum.py)."""
    text = raw.decode("utf-8", "surrogateescape")
    items, trailing = _tokenize(text)
    n = len(items)
    counts = Counter(w for _, w in items)
    reps = {w: _core_repr(w) for w in counts}

    # v18 MAIN set, then carrier planning (MAINPREFIX tokens,
    # MAIN drops, main-reference storage; see _plan).
    main_words, assignment, entry_form, plan_stats, cand_map = \
        _plan(counts, reps, n)
    main_index = {w: i for i, w in enumerate(main_words)}

    # Separator list, frequency order.
    sep_counts = Counter(sep for sep, _ in items)
    sep_counts[trailing] += 1
    sep_list = [s for s, _ in sep_counts.most_common()]
    sep_id = {s: i for i, s in enumerate(sep_list)}

    header = bytearray(MAGIC)
    header += _varint(n)
    header += _varint(len(main_words))
    header += _varint(len(sep_list))
    for s in sep_list:
        b = s.encode("utf-8", "surrogateescape")
        header += _varint(len(b)) + b

    coder = Coder(True, n_seps=len(sep_list), n_main=len(main_words))
    exact_seed = _exact_seed_counts()
    prefix_seed = _prefix_seed_counts()
    main_seed = _rank_seed(max(1, len(main_words)), scale=30.0)
    ref_seed = _ref_seed_counts(len(main_words))
    sep_seed = _sep_seed_counts(len(sep_list))
    stats = Counter(plan_stats)

    def mp_stream_seed():
        return main_seed if OPTS["mp_stream"] == "main" else ref_seed

    def ref_stream_seed():
        return main_seed if OPTS["ref_stream"] == "main" else ref_seed

    # MAIN dictionary block at head of stream.
    for word in main_words:
        form, cand = entry_form[word]
        if form == 2:
            base, trim, case, suffix, l_val = cand
            coder.sym("mainform", MAINFORM_SEED, 2)
            coder.index(OPTS["ref_stream"], ref_stream_seed(),
                        None, main_index[base])
            coder.sym("trim", TRIM_SEED, trim)
            coder.sym(_small_key("mpcase", OPTS["pcase_ctx"],
                                 SC_OTHER, M_EXACT, 0, 0),
                      _scaled(_mpcase_seed(SC_OTHER),
                              OPTS["case_seed_div"]), case)
            coder.suffix(suffix,
                         start_ctx=base[l_val - 1].encode()[0],
                         stats=stats)
        elif form == 0:
            rep = reps[word]
            coder.sym("mainform", MAINFORM_SEED, 0)
            mode, idx, l_val, case, suffix = rep
            coder.sym("mainmode", [2, 2], mode)  # EXACT never here
            coder.index("prefix", prefix_seed, None, idx)
            coder.sym(_small_key("Lpre", OPTS["lpre_ctx"], SC_OTHER,
                                 M_EXACT, 0, 0),
                      _scaled(_lpre_seed(), OPTS["l_seed_div"]),
                      l_val - 1)
            coder.sym(_small_key("pcase", OPTS["pcase_ctx"], SC_OTHER,
                                 M_EXACT, 0, 0),
                      _scaled(_pcase_seed(SC_OTHER),
                              OPTS["case_seed_div"]),
                      ("lower", "cap", "caps").index(case))
            coder.suffix(suffix,
                         start_ctx=CORE[idx][l_val - 1].encode()[0]
                         if l_val else TERM, stats=stats)
        else:
            coder.sym("mainform", MAINFORM_SEED, 1)
            coder.bytes_seq(word.encode("utf-8", "surrogateescape"))

    prev_id = None
    prevprev_id = None
    prev_mode = M_EXACT
    prev_scls = SC_START
    prev_class = prev_coarse = 0
    prev_rank_frequent = False
    prev_top_frequent = False
    id_counts = Counter()
    for i, (sep, word) in enumerate(items):
        coder.sym(_sep_key2(prev_mode, prev_scls, prev_class,
                            prev_coarse, prev_id,
                            prev_top_frequent), sep_seed, sep_id[sep])
        scls = _sep_class(sep, i == 0)
        old_prev_id = prev_id
        pfreq = _prev_frequent(prev_id, prev_rank_frequent, id_counts)
        mode_key = _mode_key(scls, prev_mode, prev_class,
                             prev_coarse, prev_id,
                             prev_top_frequent)
        mode_seed = _scaled(_mode_seed(), OPTS["mode_seed_div"])

        def ikeys(stream, _pid=prev_id, _ppid=prevprev_id,
                  _scls=scls, _pf=pfreq):
            return _index_keys(stream, _pid, _ppid, _scls, _pf)
        rep = reps[word]
        mode, cand = assignment[word]
        if OPTS["per_token_mp"] and word in cand_map and \
                mode in (M_PREFIX, M_LITERAL, M_MAIN, M_MAINPREFIX):
            # Per-occurrence choice by exact model cost under the
            # current coder state (greedy, as suffix ending vs
            # escape already is).  Decoder follows the mode.
            def token_cost(m, cnd):
                cost = coder._sym_cost(mode_key, mode_seed, m)
                if m == M_PREFIX:
                    _md, idx, l_val, case, suffix = rep
                    _bk, _pk = ikeys("prefix")
                    cost += coder.index_cost(
                        "prefix", prefix_seed, _bk, idx, _pk)
                    cost += coder._sym_cost(
                        _small_key("Lpre", OPTS["lpre_ctx"], scls,
                                   prev_mode, prev_class, prev_coarse),
                        _scaled(_lpre_seed(), OPTS["l_seed_div"]),
                        l_val - 1)
                    cost += coder._sym_cost(
                        _small_key("pcase", OPTS["pcase_ctx"], scls,
                                   prev_mode, prev_class, prev_coarse),
                        _scaled(_pcase_seed(scls),
                                OPTS["case_seed_div"]),
                        ("lower", "cap", "caps").index(case))
                    cost += coder.suffix_cost(
                        suffix, CORE[idx][l_val - 1].encode()[0])
                elif m == M_LITERAL:
                    cost += coder._bytes_cost(
                        word.encode("utf-8", "surrogateescape"),
                        TERM)
                elif m == M_MAIN:
                    _bk, _pk = ikeys("main")
                    cost += coder.index_cost(
                        "main", main_seed, _bk, main_index[word], _pk)
                else:
                    base, trim, case, suffix, l_val = cnd
                    _bk, _pk = ikeys(OPTS["mp_stream"])
                    cost += coder.index_cost(
                        OPTS["mp_stream"], mp_stream_seed(), _bk,
                        main_index[base], _pk)
                    cost += coder._sym_cost(
                        "trim", TRIM_SEED, trim)
                    cost += coder._sym_cost(
                        _small_key("mpcase", OPTS["pcase_ctx"], scls,
                                   prev_mode, prev_class, prev_coarse),
                        _scaled(_mpcase_seed(scls),
                                OPTS["case_seed_div"]), case)
                    cost += coder.suffix_cost(
                        suffix, base[l_val - 1].encode()[0])
                return cost
            if mode == M_MAINPREFIX:
                alt_mode = M_PREFIX if rep is not None else M_LITERAL
                alt = (alt_mode, None)
            else:
                alt = (M_MAINPREFIX, cand_map[word])
            if token_cost(*alt) + OPTS["per_token_margin_bits"] < \
                    token_cost(mode, cand):
                mode, cand = alt
                stats["per_token_switches"] += 1
        coder.sym(mode_key, mode_seed, mode)
        if mode == M_EXACT:
            _, idx, l_val, case, _ = rep
            _bk, _pk = ikeys("exact")
            coder.index("exact", exact_seed, _bk, idx, _pk)
            lsym = 0 if l_val == 0 and case == "lower" else \
                1 if l_val == 15 else 2
            coder.sym(_small_key("Lexact", OPTS["lexact_ctx"], scls,
                                 prev_mode, prev_class, prev_coarse),
                      _scaled(_lexact_seed(scls),
                              OPTS["l_seed_div"]), lsym)
            prev_id = ("e", idx, lsym) if OPTS["prev_id_style"] == "full" else ("e", idx)
            stats["exact_cap" if lsym == 1 else
                  "exact_caps" if lsym == 2 else "exact"] += 1
        elif mode == M_PREFIX:
            _, idx, l_val, case, suffix = rep
            _bk, _pk = ikeys("prefix")
            coder.index("prefix", prefix_seed, _bk, idx, _pk)
            coder.sym(_small_key("Lpre", OPTS["lpre_ctx"], scls,
                                 prev_mode, prev_class, prev_coarse),
                      _scaled(_lpre_seed(), OPTS["l_seed_div"]),
                      l_val - 1)
            coder.sym(_small_key("pcase", OPTS["pcase_ctx"], scls,
                                 prev_mode, prev_class, prev_coarse),
                      _scaled(_pcase_seed(scls),
                              OPTS["case_seed_div"]),
                      ("lower", "cap", "caps").index(case))
            coder.suffix(suffix,
                         start_ctx=CORE[idx][l_val - 1].encode()[0],
                         stats=stats)
            prev_id = ("p", idx, l_val, case) if OPTS["prev_id_style"] == "full" else ("p", idx, l_val)
            stats["prefix"] += 1
        elif mode == M_MAIN:
            midx = main_index[word]
            _bk, _pk = ikeys("main")
            coder.index("main", main_seed, _bk, midx, _pk)
            prev_id = ("m", midx)
            stats["main"] += 1
        elif mode == M_MAINPREFIX:
            base, trim, case, suffix, l_val = cand
            midx = main_index[base]
            _bk, _pk = ikeys(OPTS["mp_stream"])
            coder.index(OPTS["mp_stream"], mp_stream_seed(),
                        _bk, midx, _pk)
            coder.sym("trim", TRIM_SEED, trim)
            coder.sym(_small_key("mpcase", OPTS["pcase_ctx"], scls,
                                 prev_mode, prev_class, prev_coarse),
                      _scaled(_mpcase_seed(scls),
                              OPTS["case_seed_div"]), case)
            coder.suffix(suffix,
                         start_ctx=base[l_val - 1].encode()[0],
                         stats=stats)
            prev_id = ("m", midx) if OPTS["mp_prev"] == "m" else \
                ("mp", midx, trim)
            stats["mainprefix"] += 1
        else:
            coder.bytes_seq(word.encode("utf-8", "surrogateescape"))
            prev_id = ("lit", word)
            stats["literal"] += 1
        rank = idx if mode in (M_EXACT, M_PREFIX) else \
            midx if mode in (M_MAIN, M_MAINPREFIX) else None
        if OPTS["prev_id_style"] == "form":
            prev_id = ("w", word.lower())
        elif OPTS["prev_id_style"] == "formcase":
            prev_id = ("w", word)
        prevprev_id = old_prev_id
        id_counts[prev_id] += 1
        prev_class = _prev_class(mode, rank)
        prev_coarse = _prev_coarse(mode, rank)
        prev_rank_frequent = rank is not None and \
            _rank_frequent(mode, rank)
        prev_top_frequent = rank is not None and _rank_frequent(
            mode, rank, (OPTS["top_exact"], OPTS["top_main"],
                         OPTS["top_prefix"]))
        prev_mode = mode
        prev_scls = scls
    coder.sym(_sep_key2(prev_mode, prev_scls, prev_class,
                        prev_coarse, prev_id, prev_top_frequent),
              sep_seed, sep_id[trailing])
    stream = coder.core.finish()
    stats["seps"] = len(sep_list)
    blob = bytes(header) + stream
    if checksum:
        blob = dz20_checksum.wrap_blob(blob, len(raw))
    return blob, stats


# ---------------- language pairs (DZ20L) ----------------

def _save_tables():
    return (CORE_CURRENT, ENDINGS_CURRENT, OPTS["ending_seed_total"])


def _restore_tables(saved):
    core_file, endings_file, seed_total = saved
    OPTS["ending_seed_total"] = seed_total
    _init_core(core_file)
    _init_endings(endings_file)


def encode_lang(raw, lang_id, checksum=False):
    """Encode with one language pair under the v20 rules.

    English (id 5) is a plain DZ20D blob, en-old (id 0) a plain
    DZ20C blob; fr/de/tech carry DZ20L + the language byte +
    the v20 stream body, exactly as rust-v20/dz20 writes them.
    checksum=True wraps that
    finished blob in DZ20K (the payload keeps its own magic).
    The caller's core/endings/seed state is restored
    afterwards."""
    if lang_id not in LANGS:
        raise ValueError(f"unknown language id {lang_id}")
    name, core_file, endings_file = LANGS[lang_id]
    saved = _save_tables()
    try:
        OPTS["ending_seed_total"] = 16384
        _init_core(core_file)
        _init_endings(endings_file)
        blob, stats = encode_bytes(raw)
    finally:
        _restore_tables(saved)
    assert blob[:len(MAGIC)] == MAGIC
    if lang_id == 0:
        blob = V20C_MAGIC + blob[len(MAGIC):]
    elif lang_id != 5:
        blob = LANG_MAGIC + bytes([lang_id]) + blob[len(MAGIC):]
    if checksum:
        blob = dz20_checksum.wrap_blob(blob, len(raw))
    return blob, stats


def encode_auto(raw, checksum=False):
    """Encode with each auto-pick language pair (en/fr/de/tech;
    de-old excluded), keep the smallest blob (measured-size
    auto-pick; earliest language wins a tie, as in
    rust-v20/dz20 and frde_codec.py).  With checksum=True the
    comparison is on wrapped sizes, as in rust-v20/dz20."""
    results = {}
    for lang_id in AUTO_LANGS:
        results[lang_id] = encode_lang(raw, lang_id,
                                       checksum=checksum)
    best = min(results, key=lambda i: len(results[i][0]))
    return best, results


def _decode_lang_blob(blob):
    """DZ20L (v20 stream) and DZFDE1 (v18 stream) blobs: the
    language byte selects the shared core+endings pair, then the
    body decodes as DZ20D / DZ18C respectively.  Explicit
    core/endings files (CLI arguments) override the pair, as in
    rust-v20/dz20.  The caller's table state is restored."""
    if blob[:len(LANG_MAGIC)] == LANG_MAGIC:
        magic, header_len = MAGIC, len(LANG_MAGIC) + 1
    else:
        magic, header_len = V18_MAGIC, len(FRDE_MAGIC) + 1
    if len(blob) < header_len:
        raise ValueError(
            f"truncated {blob[:header_len - 1].decode()} header")
    lang_id = blob[header_len - 1]
    if lang_id not in LANGS or (magic == V18_MAGIC and lang_id > 3):
        # DZFDE1 (v18 stream) only ever carried ids 0-3; the
        # retrained German pair (4) exists only under DZ20L.
        raise ValueError(f"unknown language id {lang_id}")
    name, core_file, endings_file = LANGS[lang_id]
    saved = _save_tables()
    try:
        OPTS["ending_seed_total"] = 16384
        if not CORE_EXPLICIT:
            _init_core(core_file)
        if not ENDINGS_EXPLICIT:
            _init_endings(endings_file)
        return decode_bytes(magic + blob[header_len:],
                            _tables_preset=True)
    finally:
        _restore_tables(saved)


# ---------------- decode ----------------

_LEGACY_CTX_OPTS = {
    "mode_ctx": "base", "lpre_ctx": "base", "lexact_ctx": "base",
    "pcase_ctx": "base", "sep_ctx_v20": "none", "sep_seed_div": 1.0,
    "ctx_scls": "none", "tri_mode": "none", "mode_seed_div": 1.0,
    "l_seed_div": 1.0, "case_seed_div": 1.0,
    "prev_id_style": "word", "ctx_activate": 1, "esc_factor": 2.0,
    "sep_context": "none", "sep_seed_style": "rank",
    "mp_stream": "mainprefix",
    "mp_prev": "m", "ref_stream": "main",
}


def decode_bytes(blob, _tables_preset=False):
    if dz20_checksum.is_checked(blob):
        # DZ20K: verify exact length + CRC before decoding,
        # original length after; any failure raises
        # ChecksumError and no text is returned.
        payload, original_len = dz20_checksum.unwrap_blob(blob)
        return dz20_checksum.check_decoded(
            decode_bytes(payload), original_len)
    if blob[:len(LANG_MAGIC)] == LANG_MAGIC or \
            blob[:len(FRDE_MAGIC)] == FRDE_MAGIC:
        return _decode_lang_blob(blob)
    legacy = False
    legacy_ctx = False
    saved_opts = None
    if blob[:len(LEGACY_MAGIC)] == LEGACY_MAGIC:
        # Legacy DZ18A: carriers core + endings256 default +
        # seed 8,192 (explicit core/endings files respected; an
        # explicit endings file is used at the legacy seed).
        legacy = True
        if not CORE_EXPLICIT:
            _init_core(PREV_CORE_FILE)
        OPTS["ending_seed_total"] = 8192
        _init_endings(ENDINGS_CURRENT if ENDINGS_EXPLICIT
                      else LEGACY_ENDINGS_FILE)
    elif blob[:len(PREV_MAGIC)] == PREV_MAGIC:
        # DZ18B: carriers core + endings-big8192, seed 16,384
        # (explicit core/endings files respected).
        legacy = True
        if not CORE_EXPLICIT:
            _init_core(PREV_CORE_FILE)
        if not ENDINGS_EXPLICIT:
            _init_endings(PREV_ENDINGS_FILE)
    elif blob[:len(V18_MAGIC)] == V18_MAGIC:
        # DZ18C: old joint core + joint endings.
        legacy = True
        if not _tables_preset:
            if not CORE_EXPLICIT:
                _init_core(JOINT_CORE_FILE)
            if not ENDINGS_EXPLICIT:
                _init_endings(JOINT_ENDINGS_FILE)
    elif blob[:len(V19_MAGIC)] == V19_MAGIC:
        # DZ19M: v19 mode/mainform alphabets, v19 context rules,
        # old joint pair.
        legacy_ctx = True
        if not CORE_EXPLICIT:
            _init_core(JOINT_CORE_FILE)
        if not ENDINGS_EXPLICIT:
            _init_endings(JOINT_ENDINGS_FILE)
    elif blob[:len(V20C_MAGIC)] == V20C_MAGIC:
        # DZ20C: v20 context rules, old joint pair (superseded
        # as English default by DZ20D expanded-pool, 2026-12-16).
        if not CORE_EXPLICIT:
            _init_core(JOINT_CORE_FILE)
        if not ENDINGS_EXPLICIT:
            _init_endings(JOINT_ENDINGS_FILE)
    elif blob[:len(MAGIC)] == MAGIC:
        # DZ20D: expanded-pool pair (module defaults), unless
        # the caller preset tables (DZ20L language pair or
        # explicit core/endings arguments).
        if not _tables_preset:
            if not CORE_EXPLICIT:
                _init_core(CORE_FILE)
            if not ENDINGS_EXPLICIT:
                _init_endings(ENDINGS_FILE)
    else:
        raise ValueError(
            "not a DZ20K/DZ20D/DZ20C/DZ20L/DZ19M/DZ18C/DZ18B/"
            "DZ18A/DZFDE1 blob (corrupt or truncated?)")
    if legacy or legacy_ctx:
        # Older blobs decode under v19 context rules whatever
        # ablation OPTS are currently set; restore afterwards.
        saved_opts = {k: OPTS[k] for k in _LEGACY_CTX_OPTS}
        OPTS.update(_LEGACY_CTX_OPTS)
    pos = len(MAGIC)
    n, pos = _read_varint(blob, pos)
    n_main, pos = _read_varint(blob, pos)
    n_seps, pos = _read_varint(blob, pos)
    sep_list = []
    for _ in range(n_seps):
        ln, pos = _read_varint(blob, pos)
        sep_list.append(blob[pos:pos + ln].decode(
            "utf-8", "surrogateescape"))
        pos += ln
    coder = Coder(False, blob[pos:], n_seps=n_seps, n_main=n_main)
    exact_seed = _exact_seed_counts()
    prefix_seed = _prefix_seed_counts()
    main_seed = _rank_seed(max(1, n_main), scale=30.0)
    ref_seed = _ref_seed_counts(n_main)
    sep_seed = _sep_seed_counts(n_seps)
    mainform_seed = LEGACY_MAINFORM_SEED if legacy else MAINFORM_SEED

    def mp_stream_seed():
        return main_seed if OPTS["mp_stream"] == "main" else ref_seed

    def ref_stream_seed():
        return main_seed if OPTS["ref_stream"] == "main" else ref_seed

    main_words = []
    for _ in range(n_main):
        form = coder.sym("mainform", mainform_seed)
        if form == 2 and not legacy:
            midx = coder.index(OPTS["ref_stream"], ref_stream_seed(),
                               None)
            base = main_words[midx]
            trim = coder.sym("trim", TRIM_SEED)
            case = coder.sym(
                _small_key("mpcase", OPTS["pcase_ctx"], SC_OTHER,
                           M_EXACT, 0, 0),
                _scaled(_mpcase_seed(SC_OTHER),
                        OPTS["case_seed_div"]))
            l_val = len(base) - trim
            suffix = coder.suffix(
                start_ctx=base[l_val - 1].encode()[0])
            main_words.append(
                _apply_mp_case(base, l_val, suffix, case))
        elif form == 0:
            mode = coder.sym("mainmode", [2, 2])
            idx = coder.index("prefix", prefix_seed, None)
            l_val = coder.sym(
                _small_key("Lpre", OPTS["lpre_ctx"], SC_OTHER,
                           M_EXACT, 0, 0),
                _scaled(_lpre_seed(), OPTS["l_seed_div"])) + 1
            case = ("lower", "cap", "caps")[
                coder.sym(_small_key("pcase", OPTS["pcase_ctx"],
                                     SC_OTHER, M_EXACT, 0, 0),
                          _scaled(_pcase_seed(SC_OTHER),
                                  OPTS["case_seed_div"]))]
            suffix = coder.suffix(
                start_ctx=CORE[idx][l_val - 1].encode()[0]
                if l_val else TERM)
            word = CORE[idx][:l_val] + suffix
            if case == "cap":
                word = word[:1].upper() + word[1:]
            elif case == "caps":
                word = word.upper()
            main_words.append(word)
        else:
            main_words.append(coder.bytes_seq().decode(
                "utf-8", "surrogateescape"))

    out = []
    prev_id = None
    prevprev_id = None
    prev_mode = M_EXACT
    prev_scls = SC_START
    prev_class = prev_coarse = 0
    prev_rank_frequent = False
    prev_top_frequent = False
    id_counts = Counter()
    for i in range(n):
        sep = sep_list[coder.sym(
            _sep_key2(prev_mode, prev_scls, prev_class, prev_coarse,
                      prev_id, prev_top_frequent),
            sep_seed)]
        out.append(sep)
        scls = _sep_class(sep, i == 0)
        old_prev_id = prev_id
        pfreq = _prev_frequent(prev_id, prev_rank_frequent, id_counts)

        def ikeys(stream, _pid=prev_id, _ppid=prevprev_id,
                  _scls=scls, _pf=pfreq):
            return _index_keys(stream, _pid, _ppid, _scls, _pf)
        mode = coder.sym(
            _mode_key(scls, prev_mode, prev_class, prev_coarse,
                      prev_id, prev_top_frequent),
            _scaled(_mode_seed(legacy=legacy),
                    OPTS["mode_seed_div"]))
        if mode == M_EXACT:
            _bk, _pk = ikeys("exact")
            idx = coder.index("exact", exact_seed, _bk, None, _pk)
            lsym = coder.sym(
                _small_key("Lexact", OPTS["lexact_ctx"], scls,
                           prev_mode, prev_class, prev_coarse),
                _scaled(_lexact_seed(scls), OPTS["l_seed_div"]))
            entry = CORE[idx]
            if lsym == 0:
                word = entry
            elif lsym == 1:
                word = entry[:1].upper() + entry[1:]
            else:
                word = entry.upper()
            prev_id = ("e", idx, lsym) if OPTS["prev_id_style"] == "full" else ("e", idx)
        elif mode == M_PREFIX:
            _bk, _pk = ikeys("prefix")
            idx = coder.index("prefix", prefix_seed, _bk, None, _pk)
            l_val = coder.sym(
                _small_key("Lpre", OPTS["lpre_ctx"], scls,
                           prev_mode, prev_class, prev_coarse),
                _scaled(_lpre_seed(), OPTS["l_seed_div"])) + 1
            case = ("lower", "cap", "caps")[
                coder.sym(_small_key("pcase", OPTS["pcase_ctx"], scls,
                                     prev_mode, prev_class,
                                     prev_coarse),
                          _scaled(_pcase_seed(scls),
                                  OPTS["case_seed_div"]))]
            suffix = coder.suffix(
                start_ctx=CORE[idx][l_val - 1].encode()[0])
            word = CORE[idx][:l_val] + suffix
            if case == "cap":
                word = word[:1].upper() + word[1:]
            elif case == "caps":
                word = word.upper()
            prev_id = ("p", idx, l_val, case) if OPTS["prev_id_style"] == "full" else ("p", idx, l_val)
        elif mode == M_MAIN:
            _bk, _pk = ikeys("main")
            midx = coder.index("main", main_seed, _bk, None, _pk)
            word = main_words[midx]
            prev_id = ("m", midx)
        elif mode == M_MAINPREFIX and not legacy:
            _bk, _pk = ikeys(OPTS["mp_stream"])
            midx = coder.index(OPTS["mp_stream"], mp_stream_seed(),
                               _bk, None, _pk)
            base = main_words[midx]
            trim = coder.sym("trim", TRIM_SEED)
            case = coder.sym(
                _small_key("mpcase", OPTS["pcase_ctx"], scls,
                           prev_mode, prev_class, prev_coarse),
                _scaled(_mpcase_seed(scls), OPTS["case_seed_div"]))
            l_val = len(base) - trim
            suffix = coder.suffix(
                start_ctx=base[l_val - 1].encode()[0])
            word = _apply_mp_case(base, l_val, suffix, case)
            prev_id = ("m", midx) if OPTS["mp_prev"] == "m" else \
                ("mp", midx, trim)
        else:
            word = coder.bytes_seq().decode("utf-8", "surrogateescape")
            prev_id = ("lit", word)
        out.append(word)
        rank = idx if mode in (M_EXACT, M_PREFIX) else \
            midx if mode in (M_MAIN, M_MAINPREFIX) else None
        if OPTS["prev_id_style"] == "form":
            prev_id = ("w", word.lower())
        elif OPTS["prev_id_style"] == "formcase":
            prev_id = ("w", word)
        prevprev_id = old_prev_id
        id_counts[prev_id] += 1
        prev_class = _prev_class(mode, rank)
        prev_coarse = _prev_coarse(mode, rank)
        prev_rank_frequent = rank is not None and \
            _rank_frequent(mode, rank)
        prev_top_frequent = rank is not None and _rank_frequent(
            mode, rank, (OPTS["top_exact"], OPTS["top_main"],
                         OPTS["top_prefix"]))
        prev_mode = mode
        prev_scls = scls
    out.append(sep_list[coder.sym(
        _sep_key2(prev_mode, prev_scls, prev_class, prev_coarse,
                  prev_id, prev_top_frequent),
        sep_seed)])
    if saved_opts is not None:
        OPTS.update(saved_opts)
    return "".join(out).encode("utf-8", "surrogateescape")


def main(argv):
    checksum = "--checksum" in argv[2:]
    if checksum:
        argv = [a for a in argv if a != "--checksum"]
    if len(argv) not in (4, 5, 6) or argv[1] not in ("c", "d"):
        print(__doc__)
        return 2
    mode, src, dst = argv[1], Path(argv[2]), Path(argv[3])
    if checksum and mode != "c":
        print("--checksum is encode-only; decode auto-detects "
              "the DZ20K wrapper", file=sys.stderr)
        return 2
    lang_arg = argv[4] if len(argv) >= 5 and \
        (argv[4] in LANG_ID or argv[4] == "auto") else None
    if lang_arg is not None:
        if mode != "c":
            print("language argument is encode-only; decode reads "
                  "the language from the DZ20L/DZFDE1 header")
            return 2
        if len(argv) == 6:
            print("language argument takes no endings file")
            return 2
        raw = src.read_bytes()
        if lang_arg == "auto":
            best, results = encode_auto(raw, checksum=checksum)
            blob, stats = results[best]
            sizes = {LANGS[i][0]: len(b)
                     for i, (b, _) in results.items()}
            print(f"{src.name} -> {dst.name} "
                  f"[auto->{LANGS[best][0]}]: {len(raw):,} -> "
                  f"{len(blob):,} bytes "
                  f"({100 * len(blob) / max(1, len(raw)):.1f}%)  "
                  f"all={sizes}  {stats}")
        else:
            lang_id = LANG_ID[lang_arg]
            blob, stats = encode_lang(raw, lang_id,
                                      checksum=checksum)
            print(f"{src.name} -> {dst.name} [{lang_arg}]: "
                  f"{len(raw):,} -> {len(blob):,} bytes "
                  f"({100 * len(blob) / max(1, len(raw)):.1f}%)  "
                  f"{stats}")
        dst.write_bytes(blob)
        return 0
    if len(argv) >= 5:
        globals()["CORE_EXPLICIT"] = True
        _init_core(argv[4])
    if len(argv) == 6:
        globals()["ENDINGS_EXPLICIT"] = True
        _init_endings(argv[5])
    if mode == "c":
        raw = src.read_bytes()
        blob, stats = encode_bytes(raw, checksum=checksum)
        dst.write_bytes(blob)
        print(f"{src.name} -> {dst.name}: {len(raw):,} -> {len(blob):,} "
              f"bytes ({100 * len(blob) / max(1, len(raw)):.1f}%)  "
              f"{ {k: round(v, 1) if isinstance(v, float) else v for k, v in stats.items()} }")
    else:
        try:
            raw = decode_bytes(src.read_bytes())
        except Exception as e:
            # Corrupt/truncated input (ChecksumError for DZ20K)
            # is a clean error, not a traceback, and no output
            # file is written.
            print(f"error: {src.name}: {e}", file=sys.stderr)
            return 1
        dst.write_bytes(raw)
        print(f"{src.name} -> {dst.name}: decoded {len(raw):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
