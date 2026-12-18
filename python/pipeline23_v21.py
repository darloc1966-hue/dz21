#!/usr/bin/env python3
"""v21 phrase-copy prototype (2026-12-16, compression list item 2).

Beside DZ20D, not replacing it.  approved revisiting the
words-only rule: the known weak case is phrase-repetitive text
collections (a private text collection all-concat 121,697 -> DZ20C 39,396 vs
brotli -q11 20,486; prose alone ~ties brotli, see DESIGN.md
V20 BENCHMARK).  Two designs were built and measured:

1. Byte-copy wrapper (phrase_byte_proto.py, kept for the
   record): LZ77 byte copies in a side stream, literal runs
   concatenated into one DZ20D blob.  All-concat 28,984 at best
   (min match 10) vs DZ20D 40,033 -- a win, but the literal
   residue codes at ~68% because word context is scrambled at
   every fragment boundary and joiners/MAIN overhead pile up.
   Rejected in favour of the integrated design below.

2. Integrated byte-span copy (this file, magic DZ21P): COPY is
   a sixth token mode in the ordinary v20 arithmetic stream.
   Grammar per token position: the separator before the token
   is coded exactly as in DZ20D; then the mode symbol (alphabet
   6 = EXACT/PREFIX/MAIN/LITERAL/MAINPREFIX/COPY, seed
   [60,12,2,1,1,8] scaled as v20 scales mode seeds).  A COPY
   payload is a repeat-previous-distance flag, then
   byte-distance-1 and byte-length-8, each an adaptive slot
   (bit-length) symbol plus adaptive binary mantissa bits, all
   in the same arithmetic stream.  The copy reproduces a byte
   span of earlier output starting at the current word start
   and ending at a word end (token boundary); the source starts
   at an earlier token-boundary position, so template text with
   a differing date/name/number token can be copied up to that
   token, the token coded literally, and copying resumed at
   the next word.  (A token-exact copy variant was measured
   first: all-concat 36,246 -- exact separator+word matching
   breaks at every differing token.  A mode-before-separator
   grammar, letting the span cover the separator too, also
   measured worse: 25,608 vs 25,462 at the time.)  Overlap
   (distance < length) is allowed; the decoder appends byte by
   byte, then tokenizes the span (it starts and ends on token
   boundaries) to recover the covered tokens for context state.

   Encoder: greedy/lazy byte matcher, 8-byte anchor hash
   chains over token-boundary source positions, candidates
   newest-first (max 256 examined), searched only at word
   starts, match trimmed to a word-end boundary, minimum span
   16 bytes.  A copy is taken only when the estimated literal
   cost of the covered tokens (v20 _repr_cost_bits per word
   plus a separator allowance, prefix-summed) beats the
   estimated copy cost (mode + distance/length slots) by
   20 bits -- so common-word phrases in book prose, which the
   word model already codes for a few bits, are left alone.
   MAIN planning and the separator list cover only tokens
   that are actually coded literally (copied tokens need
   neither a dictionary entry nor a separator-list slot for
   their internal separators).

   Context state after a copy is the state the last copied
   token would have left if coded normally, as far as both
   sides can compute it from the word alone: prev word form,
   prev-prev form, id counts for every copied token, prev
   separator class from the last internal separator, and prev
   mode/class/rank from the word's MAIN index or core
   representation (a pure function of word + transmitted MAIN
   list, so decoder-synchronous).  Copied tokens also silently
   replay into the follower/trigram, index-unigram and mode
   models (no bits emitted; separator models are not replayed,
   internal copied separators need not be in the list).

   Two further format changes are bundled in the new magic,
   each attributed separately in phrase-copy-results.md:
   (a) Separator list in-stream.  Root cause of the weak case
       turned out to be largely this, not phrase repetition
       alone: on all-concat, separators are 51,762 of 121,697
       bytes (mostly non-ASCII/emoji), 617 distinct, and DZ20D
       stores the list plaintext in the header -- 18,043 of its
       40,033-byte blob.  DZ21P codes the list at the head of
       the arithmetic stream, each separator as a prefix
       reference to an earlier separator (slot-coded prefix
       length + index; emoji separators share long prefixes)
       plus a bytes_seq suffix under the order-1 byte model.
       (An order-2 suffix model measured far worse, dilution.)
   (b) Rank seeds for the exact/prefix index unigrams, from
       the short-text prototype (item 5): the joint core is
       frequency-ordered, DZ20D seeds flat.  Exact seed
       1+int(16000/(rank+4)**1.2), prefix seed
       1+int(200/(rank+50)**0.5).  The short-text knobs
       measured worse at these sizes and are not adopted.

Header: magic + varint n_tokens + varint n_main + varint
n_seps, then the one arithmetic stream (separator list, MAIN
block, tokens, trailing separator).  English expanded-pool
tables (DZ20D's pair) only; fr/de/tech stay DZ20L.

Chooser (pre-2026-12-17 form; see DEFAULT below):
encode_bytes() returned the smaller of plain DZ20D
(pipeline22_v20, untouched) and DZ21P, never worse than DZ20D;
decode_bytes() dispatches DZ21P here and every earlier magic
(DZ20K/DZ20D/DZ20C/DZ20L/DZ19M/DZ18C/DZ18B/DZ18A/DZFDE1) to
pipeline22_v20, so existing blobs decode unchanged.  DZ20K
checksum wrapping composes over either candidate.

DEFAULT (2026-12-17, approved all): DZ21P is the
standing English default candidate and the default encode is
the hybrid chooser -- min(DZ20D, DZ21P, brotli+7, zstd+7)
under the DZHYB1 wrapper (dz_hybrid.py).  DZ wins are emitted
unwrapped, exactly the old chooser blob (Carol 43,600);
brotli/zstd wins carry DZHYB1 + candidate-id (7 B overhead)
and only win when they beat the best DZ blob including that
overhead, so the default is never worse than the old chooser
and never worse than brotli/zstd + 7.  DZ20K, when requested,
is always outermost: DZ20K(DZHYB1|...) or DZ20K(DZ21P).
--no-hybrid restores the DZ-only chooser; --phrase / --dz20d
force the old single candidates; --brotli / --zstd force a
wrapped external candidate.  Decode auto-detects DZHYB1
beside every earlier magic.  Rust dz21 mirrors this exactly
(byte-identical blobs).  Details hybrid-results.md.

English tables can also load from the brotli-stored package
(rust-v21/tables/en-expandedpool.br, 51,506 B, dz_tablepack.py)
with --packaged-tables; reconstructed core/names/seeds are
identical, so blobs are byte-identical either way.

Lossless, byte-exact: matches are verified token-by-token at
encode time; the decoder validates copy distance against the
history produced so far and the total token count.

Usage:
  python3 pipeline23_v21.py c [--checksum] [--no-hybrid]
      [--phrase|--dz20d|--brotli|--zstd] [--packaged-tables]
      <in> <out>
  python3 pipeline23_v21.py d [--packaged-tables] <in> <out>
    c             hybrid chooser (default): min(DZ20D, DZ21P,
                  brotli+7, zstd+7), never worse than DZ-only
    c --no-hybrid DZ-only chooser min(DZ20D, DZ21P)
    c --phrase    force DZ21P (measurement; may be larger)
    c --dz20d     force plain DZ20D
    c --brotli    force DZHYB1 brotli candidate
    c --zstd      force DZHYB1 zstd candidate
"""

import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
sys.path.insert(0, str(HERE))
import dz20_checksum
import dz_hybrid
import pipeline22_v20 as v20

MAGIC = b"DZ21P"
_PACKAGED_TABLES = False  # --packaged-tables / use_packaged_tables()
M_COPY = 5
MIN_BYTES = 8           # format floor: lengths coded as len-MIN_BYTES

# Encoder knobs (format-free unless noted).
OPTS = {
    "min_bytes": 16,        # shortest copy the matcher may emit
    "max_chain": 128,       # hash-chain candidates examined
    "window": 1 << 22,      # max byte distance
    "lazy": 1,              # 1-token lazy matching
    "margin_bits": 20.0,    # est. saving required over copy cost
    "sep_bits": 1.0,        # est. separator symbol cost, plus
    "sep_byte_bits": 0.0,   # this per separator byte (list entry
                            # amortised), capped in token_cost
    "cost_scale": 1.0,      # scale on _repr_cost_bits
    "copy_seed": 8,         # FORMAT: COPY seed in mode model
    "replay": 2,            # FORMAT: silent model replay of copies
}

_SLOT_SEED = [max(1, 64 >> (s // 2)) for s in range(32)]


def _mode_seed6():
    return v20._mode_seed() + [OPTS["copy_seed"]]


# Rank seeds (FORMAT), from the short-text prototype
# (short-text-results.md, item 5): DZ20D's exact/prefix index
# unigrams start flat over 8,192 entries (exact_seed=0), but
# the joint core is frequency-ordered ("the/and/of/to/a" first),
# so a Zipf rank prior is a large win at every size measured
# there and here.  DZ21P adopts the seeds; the short-text
# knobs (mode_seed_div/esc_factor/sep_seed_mass) measured
# worse at book/text-collection sizes and are not adopted.
def _exact_seed_counts():
    return [1 + int(16000.0 / ((i + 4) ** 1.2))
            for i in range(len(v20.CORE))]


def _prefix_seed_counts():
    return [1 + int(200.0 / ((i + 50) ** 0.5))
            for i in range(len(v20.CORE))]


# ---------------- slot+mantissa values in the v20 stream -------

def _slot_value(coder, kind, value=None):
    """Adaptive slot (bit-length) + adaptive binary mantissa.
    Encode when coder.encoding (value given), else decode."""
    if coder.encoding:
        slot = value.bit_length()
        coder.sym((kind, "slot"), _SLOT_SEED, slot)
        if slot:
            mant = value - (1 << (slot - 1))
            for pos in range(slot - 2, -1, -1):
                coder.sym((kind, pos), [4, 4], (mant >> pos) & 1)
        return value
    slot = coder.sym((kind, "slot"), _SLOT_SEED)
    if slot == 0:
        return 0
    mant = 0
    for pos in range(slot - 2, -1, -1):
        mant |= coder.sym((kind, pos), [4, 4]) << pos
    return (1 << (slot - 1)) + mant


def _copy_payload(coder, prev_dist, dist=None, count=None):
    """Encode or decode one COPY payload.  Returns (dist, count)."""
    if coder.encoding:
        if prev_dist is not None:
            rep = 1 if dist == prev_dist else 0
            coder.sym("copyrep", [2, 8], rep)
            if rep:
                _slot_value(coder, "copylen", count - MIN_BYTES)
                return dist, count
        _slot_value(coder, "copydist", dist - 1)
        _slot_value(coder, "copylen", count - MIN_BYTES)
        return dist, count
    if prev_dist is not None and coder.sym("copyrep", [2, 8]):
        return prev_dist, _slot_value(coder, "copylen") + MIN_BYTES
    dist = _slot_value(coder, "copydist") + 1
    count = _slot_value(coder, "copylen") + MIN_BYTES
    return dist, count


# ---------------- byte-span matcher ----------------

def _match_len(data, cand, i, maxlen):
    """Longest common prefix of data[cand:] and data[i:], capped
    at maxlen.  Caller has verified the first 4 bytes match."""
    lo, hi = 4, maxlen
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if data[cand:cand + mid] == data[i:i + mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def find_copies(data, items, word_start, word_end, bounds,
                token_cost, opts=None):
    """Greedy/lazy byte matcher searched at word starts.
    Candidate sources are token-boundary positions only
    (separator starts and word starts): template repeats align
    to boundaries, and restricting sources keeps hash chains
    short enough that the long match is actually examined.
    Anchor is 12 bytes (8 measured far too slow on big books:
    common anchors saturate the chains).  items = [(sep, word)];
    word_start[i] = byte offset of token i's word,
    word_end[i] = byte offset just after it, bounds =
    candidate source positions; token_cost[i] = estimated
    literal bits for token i.  Returns {token_index:
    (byte_dist, byte_len, token_count)}; the span runs from
    word_start[i] to word_end[i+token_count-1] (the separator
    before token i is coded normally; internal separators are
    inside the span)."""
    from array import array
    import bisect
    o = dict(OPTS)
    if opts:
        o.update(opts)
    n = len(items)
    nbytes = len(data)
    min_bytes = max(MIN_BYTES, o["min_bytes"])
    if n == 0 or nbytes < min_bytes + 12:
        return {}
    prefix = [0.0] * (n + 1)
    for i, c in enumerate(token_cost):
        prefix[i + 1] = prefix[i] + c
    nb = len(bounds)
    hb = 20
    head = [-1] * (1 << hb)
    prev = array("i", [-1]) * nb
    inserted = 0          # bounds[:inserted] are in the chains

    def h12(p):
        u = int.from_bytes(data[p:p + 12], "little")
        return ((u * 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF) \
            >> (64 - hb)

    def insert_upto(p):
        nonlocal inserted
        while inserted < nb and bounds[inserted] < p:
            bp = bounds[inserted]
            if bp + 12 <= nbytes:
                h = h12(bp)
                prev[inserted] = head[h]
                head[h] = inserted
            inserted += 1

    def search(i):
        """Best (byte_len, dist, token_count, est_saving) for a
        copy starting at token i, or (0, 0, 0, -inf)."""
        p = word_start[i]
        if p + 12 > nbytes:
            return 0, 0, 0, float("-inf")
        insert_upto(p)
        maxlen = nbytes - p
        best = (0, 0, 0, float("-inf"))
        best_raw = 0
        cand_idx = head[h12(p)]
        examined = 0
        while cand_idx >= 0 and examined < o["max_chain"]:
            cand = bounds[cand_idx]
            dist = p - cand
            if dist > o["window"]:
                break
            examined += 1
            if data[cand:cand + 12] == data[p:p + 12] and (
                    best_raw < 12 or p + best_raw >= nbytes
                    or data[cand + best_raw] == data[p + best_raw]):
                raw = _match_len(data, cand, p, maxlen)
                if raw >= min_bytes:
                    end_tok = bisect.bisect_right(
                        word_end, p + raw) - 1
                    if end_tok >= i:
                        byte_len = word_end[end_tok] - p
                        if byte_len >= min_bytes:
                            k = end_tok - i + 1
                            est_copy = 7.0 + dist.bit_length() \
                                + byte_len.bit_length()
                            saving = (prefix[i + k] - prefix[i]) \
                                - est_copy
                            if saving > best[3]:
                                best = (byte_len, dist, k, saving)
                                best_raw = raw
            cand_idx = prev[cand_idx]
        return best

    copies = {}
    i = 0
    cached = None
    while i < n:
        byte_len, dist, k, saving = cached if cached is not None \
            else search(i)
        cached = None
        if k and saving > o["margin_bits"]:
            if o["lazy"] and i + 1 < n:
                bl2, dist2, k2, saving2 = search(i + 1)
                if k2 and saving2 > saving + token_cost[i]:
                    i += 1
                    cached = (bl2, dist2, k2, saving2)
                    continue
            copies[i] = (dist, byte_len, k)
            i += k
        else:
            i += 1
    return copies


# ---------------- shared state helpers ----------------

def _word_mode_rank(word, main_index):
    """(mode, rank) a word would leave as prev state, as a pure
    function of the word and the transmitted MAIN list."""
    midx = main_index.get(word)
    if midx is not None:
        return v20.M_MAIN, midx
    rep = v20._core_repr(word)
    if rep is not None:
        return rep[0], rep[1]
    return v20.M_LITERAL, None


class _State:
    """Prev-token context state, mirroring pipeline22_v20."""

    def __init__(self):
        self.prev_id = None
        self.prevprev_id = None
        self.prev_mode = v20.M_EXACT
        self.prev_scls = v20.SC_START
        self.prev_class = 0
        self.prev_coarse = 0
        self.prev_rank_frequent = False
        self.prev_top_frequent = False
        self.id_counts = Counter()

    def advance(self, word, mode, rank, scls):
        self.prevprev_id = self.prev_id
        self.prev_id = ("w", word.lower())
        self.id_counts[self.prev_id] += 1
        self.prev_class = v20._prev_class(mode, rank)
        self.prev_coarse = v20._prev_coarse(mode, rank)
        self.prev_rank_frequent = rank is not None and \
            v20._rank_frequent(mode, rank)
        self.prev_top_frequent = rank is not None and \
            v20._rank_frequent(mode, rank, (v20.OPTS["top_exact"],
                                            v20.OPTS["top_main"],
                                            v20.OPTS["top_prefix"]))
        self.prev_mode = mode
        self.prev_scls = scls


def _replay(coder, st, word, mode, rank, scls, seeds):
    """Silent model replay of one copied token (OPTS["replay"]):
    train the follower/trigram contexts (and, at level 2, the
    index unigram and mode models) exactly as both sides can
    compute from the word, without emitting bits.  Separator
    models are not replayed: internal copied separators need
    not be in the separator list."""
    level = OPTS["replay"]
    if not level:
        return
    stream = {v20.M_EXACT: "exact", v20.M_PREFIX: "prefix",
              v20.M_MAIN: "main"}.get(mode)
    if stream is not None and rank is not None:
        pfreq = v20._prev_frequent(st.prev_id,
                                   st.prev_rank_frequent,
                                   st.id_counts)
        bk, pk = v20._index_keys(stream, st.prev_id,
                                 st.prevprev_id, scls, pfreq)
        ctx, model, tri = coder._stream(stream, seeds[stream])
        if bk is not None:
            ctx.learn(bk, rank)
            ctx.served(bk)
        if pk is not None:
            tri.learn(pk, rank)
            tri.served(pk)
        if level >= 2:
            model.update(rank)
    if level >= 2:
        mode_key = v20._mode_key(scls, st.prev_mode, st.prev_class,
                                 st.prev_coarse, st.prev_id,
                                 st.prev_top_frequent)
        coder._model(mode_key, seeds["mode"]).update(mode)


# ---------------- encode ----------------

def encode_phrase(raw, opts=None):
    """DZ21P blob for raw (no chooser).  Returns (blob, stats).
    English expanded-pool tables (DZ20D's pair) are forced, as
    the literal channel is DZ20D's."""
    o = dict(OPTS)
    if opts:
        o.update(opts)
    saved = v20._save_tables()
    try:
        v20.OPTS["ending_seed_total"] = 16384
        if _PACKAGED_TABLES:
            use_packaged_tables()
        else:
            v20._init_core(v20.CORE_FILE)
            v20._init_endings(v20.ENDINGS_FILE)
        return _encode_phrase_inner(raw, o)
    finally:
        if _PACKAGED_TABLES:
            use_packaged_tables()
        else:
            v20._restore_tables(saved)


def _encode_phrase_inner(raw, o):
    text = raw.decode("utf-8", "surrogateescape")
    items, trailing = v20._tokenize(text)
    n = len(items)
    all_counts = Counter(w for _, w in items)
    reps = {w: v20._core_repr(w) for w in all_counts}
    token_cost = [
        o["cost_scale"] * v20._repr_cost_bits(
            w, reps[w], all_counts[w], n)
        + min(14.0, o["sep_bits"] + o["sep_byte_bits"]
              * len(sep.encode("utf-8", "surrogateescape")))
        for sep, w in items]
    token_start, word_start, word_end = [], [], []
    byte_pos = 0
    for sep, w in items:
        token_start.append(byte_pos)
        byte_pos += len(sep.encode("utf-8", "surrogateescape"))
        word_start.append(byte_pos)
        byte_pos += len(w.encode("utf-8", "surrogateescape"))
        word_end.append(byte_pos)
    bounds = sorted(set([0] + token_start + word_start + word_end))
    copies = find_copies(raw, items, word_start, word_end,
                         bounds, token_cost, o)
    copied = [False] * n
    for start, (dist, byte_len, k) in copies.items():
        for t in range(start, start + k):
            copied[t] = True

    # Planner + separator list over literally-coded tokens only.
    counts = Counter(w for i, (_, w) in enumerate(items)
                     if not copied[i])
    lit_reps = {w: reps[w] for w in counts}
    n_lit = sum(counts.values())
    main_words, assignment, entry_form, plan_stats, cand_map = \
        v20._plan(counts, lit_reps, n_lit)
    main_index = {w: i for i, w in enumerate(main_words)}

    sep_counts = Counter()
    for i, (sep, _) in enumerate(items):
        if not copied[i] or i in copies:
            sep_counts[sep] += 1
    sep_counts[trailing] += 1
    sep_list = [s for s, _ in sep_counts.most_common()]
    sep_id = {s: i for i, s in enumerate(sep_list)}

    header = bytearray(MAGIC)
    header += v20._varint(n)
    header += v20._varint(len(main_words))
    header += v20._varint(len(sep_list))

    coder = v20.Coder(True, n_seps=len(sep_list),
                      n_main=len(main_words))
    # Separator list in-stream (DZ20D stores it plaintext in the
    # header; on emoji-heavy text collections that was 18,043 of
    # a 40,033-byte blob).  Each separator, in frequency order
    # as in DZ20D, is coded as a prefix reference to an earlier
    # separator (slot-coded prefix length + earlier index; emoji
    # separators share long prefixes) plus the remaining suffix
    # as a bytes_seq under the order-1 byte model.
    prefix_ref = {}       # prefix bytes -> earlier sep index
    for idx, s in enumerate(sep_list):
        b = s.encode("utf-8", "surrogateescape")
        plen = 0
        for ln in range(1, len(b) + 1):
            if b[:ln] in prefix_ref:
                plen = ln
            else:
                break
        _slot_value(coder, "sepprefix", plen)
        if plen:
            _slot_value(coder, "sepref", prefix_ref[b[:plen]])
        coder.bytes_seq(b[plen:],
                        start_ctx=b[plen - 1] if plen else v20.TERM)
        for ln in range(1, len(b) + 1):
            prefix_ref.setdefault(b[:ln], idx)
    exact_seed = _exact_seed_counts()
    prefix_seed = _prefix_seed_counts()
    main_seed = v20._rank_seed(max(1, len(main_words)), scale=30.0)
    ref_seed = v20._ref_seed_counts(len(main_words))
    sep_seed = v20._sep_seed_counts(len(sep_list))
    stats = Counter(plan_stats)
    stats["copies"] = len(copies)
    stats["copied_tokens"] = sum(k for _, _, k in copies.values())
    stats["copied_bytes"] = sum(bl for _, bl, _ in copies.values())

    def mp_stream_seed():
        return main_seed if v20.OPTS["mp_stream"] == "main" \
            else ref_seed

    def ref_stream_seed():
        return main_seed if v20.OPTS["ref_stream"] == "main" \
            else ref_seed

    # MAIN dictionary block, identical to DZ20D.
    for word in main_words:
        form, cand = entry_form[word]
        if form == 2:
            base, trim, case, suffix, l_val = cand
            coder.sym("mainform", v20.MAINFORM_SEED, 2)
            coder.index(v20.OPTS["ref_stream"], ref_stream_seed(),
                        None, main_index[base])
            coder.sym("trim", v20.TRIM_SEED, trim)
            coder.sym(v20._small_key("mpcase",
                                     v20.OPTS["pcase_ctx"],
                                     v20.SC_OTHER, v20.M_EXACT, 0, 0),
                      v20._scaled(v20._mpcase_seed(v20.SC_OTHER),
                                  v20.OPTS["case_seed_div"]), case)
            coder.suffix(suffix,
                         start_ctx=base[l_val - 1].encode()[0],
                         stats=stats)
        elif form == 0:
            rep = reps[word]
            coder.sym("mainform", v20.MAINFORM_SEED, 0)
            mode, idx, l_val, case, suffix = rep
            coder.sym("mainmode", [2, 2], mode)
            coder.index("prefix", prefix_seed, None, idx)
            coder.sym(v20._small_key("Lpre", v20.OPTS["lpre_ctx"],
                                     v20.SC_OTHER, v20.M_EXACT, 0, 0),
                      v20._scaled(v20._lpre_seed(),
                                  v20.OPTS["l_seed_div"]), l_val - 1)
            coder.sym(v20._small_key("pcase", v20.OPTS["pcase_ctx"],
                                     v20.SC_OTHER, v20.M_EXACT, 0, 0),
                      v20._scaled(v20._pcase_seed(v20.SC_OTHER),
                                  v20.OPTS["case_seed_div"]),
                      ("lower", "cap", "caps").index(case))
            coder.suffix(suffix,
                         start_ctx=v20.CORE[idx][l_val - 1]
                         .encode()[0] if l_val else v20.TERM,
                         stats=stats)
        else:
            coder.sym("mainform", v20.MAINFORM_SEED, 1)
            coder.bytes_seq(word.encode("utf-8", "surrogateescape"))

    st = _State()
    prev_dist = None
    i = 0
    while i < n:
        sep, word = items[i]
        coder.sym(v20._sep_key2(st.prev_mode, st.prev_scls,
                                st.prev_class, st.prev_coarse,
                                st.prev_id, st.prev_top_frequent),
                  sep_seed, sep_id[sep])
        scls = v20._sep_class(sep, i == 0)
        pfreq = v20._prev_frequent(st.prev_id,
                                   st.prev_rank_frequent,
                                   st.id_counts)
        mode_key = v20._mode_key(scls, st.prev_mode, st.prev_class,
                                 st.prev_coarse, st.prev_id,
                                 st.prev_top_frequent)
        mode_seed = v20._scaled(_mode_seed6(),
                                v20.OPTS["mode_seed_div"])

        def ikeys(stream, _pid=st.prev_id, _ppid=st.prevprev_id,
                  _scls=scls, _pf=pfreq):
            return v20._index_keys(stream, _pid, _ppid, _scls, _pf)

        if i in copies:
            dist, byte_len, k = copies[i]
            coder.sym(mode_key, mode_seed, M_COPY)
            _copy_payload(coder, prev_dist, dist, byte_len)
            prev_dist = dist
            # Advance state over the copied tokens.  The first
            # token's separator class is the coded one; later
            # ones come from the copied separators.
            for t in range(i, i + k):
                w = items[t][1]
                mode, rank = _word_mode_rank(w, main_index)
                s = scls if t == i else v20._sep_class(
                    items[t][0], False)
                _replay(coder, st, w, mode, rank, s,
                        {"exact": exact_seed, "prefix": prefix_seed,
                         "main": main_seed, "mode": mode_seed})
                st.advance(w, mode, rank, s)
            i += k
            continue

        rep = reps[word]
        mode, cand = assignment[word]
        if v20.OPTS["per_token_mp"] and word in cand_map and \
                mode in (v20.M_PREFIX, v20.M_LITERAL, v20.M_MAIN,
                         v20.M_MAINPREFIX):
            def token_cost(m, cnd):
                cost = coder._sym_cost(mode_key, mode_seed, m)
                if m == v20.M_PREFIX:
                    _md, idx, l_val, case, suffix = rep
                    _bk, _pk = ikeys("prefix")
                    cost += coder.index_cost(
                        "prefix", prefix_seed, _bk, idx, _pk)
                    cost += coder._sym_cost(
                        v20._small_key("Lpre", v20.OPTS["lpre_ctx"],
                                       scls, st.prev_mode,
                                       st.prev_class, st.prev_coarse),
                        v20._scaled(v20._lpre_seed(),
                                    v20.OPTS["l_seed_div"]),
                        l_val - 1)
                    cost += coder._sym_cost(
                        v20._small_key("pcase",
                                       v20.OPTS["pcase_ctx"], scls,
                                       st.prev_mode, st.prev_class,
                                       st.prev_coarse),
                        v20._scaled(v20._pcase_seed(scls),
                                    v20.OPTS["case_seed_div"]),
                        ("lower", "cap", "caps").index(case))
                    cost += coder.suffix_cost(
                        suffix, v20.CORE[idx][l_val - 1].encode()[0])
                elif m == v20.M_LITERAL:
                    cost += coder._bytes_cost(
                        word.encode("utf-8", "surrogateescape"),
                        v20.TERM)
                elif m == v20.M_MAIN:
                    _bk, _pk = ikeys("main")
                    cost += coder.index_cost(
                        "main", main_seed, _bk, main_index[word], _pk)
                else:
                    base, trim, case, suffix, l_val = cnd
                    _bk, _pk = ikeys(v20.OPTS["mp_stream"])
                    cost += coder.index_cost(
                        v20.OPTS["mp_stream"], mp_stream_seed(), _bk,
                        main_index[base], _pk)
                    cost += coder._sym_cost(
                        "trim", v20.TRIM_SEED, trim)
                    cost += coder._sym_cost(
                        v20._small_key("mpcase",
                                       v20.OPTS["pcase_ctx"], scls,
                                       st.prev_mode, st.prev_class,
                                       st.prev_coarse),
                        v20._scaled(v20._mpcase_seed(scls),
                                    v20.OPTS["case_seed_div"]), case)
                    cost += coder.suffix_cost(
                        suffix, base[l_val - 1].encode()[0])
                return cost
            if mode == v20.M_MAINPREFIX:
                alt_mode = v20.M_PREFIX if rep is not None \
                    else v20.M_LITERAL
                alt = (alt_mode, None)
            else:
                alt = (v20.M_MAINPREFIX, cand_map[word])
            if token_cost(*alt) + \
                    v20.OPTS["per_token_margin_bits"] < \
                    token_cost(mode, cand):
                mode, cand = alt
                stats["per_token_switches"] += 1
        coder.sym(mode_key, mode_seed, mode)
        idx = midx = None
        if mode == v20.M_EXACT:
            _, idx, l_val, case, _ = rep
            _bk, _pk = ikeys("exact")
            coder.index("exact", exact_seed, _bk, idx, _pk)
            lsym = 0 if l_val == 0 and case == "lower" else \
                1 if l_val == 15 else 2
            coder.sym(v20._small_key("Lexact",
                                     v20.OPTS["lexact_ctx"], scls,
                                     st.prev_mode, st.prev_class,
                                     st.prev_coarse),
                      v20._scaled(v20._lexact_seed(scls),
                                  v20.OPTS["l_seed_div"]), lsym)
            stats["exact"] += 1
        elif mode == v20.M_PREFIX:
            _, idx, l_val, case, suffix = rep
            _bk, _pk = ikeys("prefix")
            coder.index("prefix", prefix_seed, _bk, idx, _pk)
            coder.sym(v20._small_key("Lpre", v20.OPTS["lpre_ctx"],
                                     scls, st.prev_mode,
                                     st.prev_class, st.prev_coarse),
                      v20._scaled(v20._lpre_seed(),
                                  v20.OPTS["l_seed_div"]), l_val - 1)
            coder.sym(v20._small_key("pcase", v20.OPTS["pcase_ctx"],
                                     scls, st.prev_mode,
                                     st.prev_class, st.prev_coarse),
                      v20._scaled(v20._pcase_seed(scls),
                                  v20.OPTS["case_seed_div"]),
                      ("lower", "cap", "caps").index(case))
            coder.suffix(suffix,
                         start_ctx=v20.CORE[idx][l_val - 1]
                         .encode()[0], stats=stats)
            stats["prefix"] += 1
        elif mode == v20.M_MAIN:
            midx = main_index[word]
            _bk, _pk = ikeys("main")
            coder.index("main", main_seed, _bk, midx, _pk)
            stats["main"] += 1
        elif mode == v20.M_MAINPREFIX:
            base, trim, case, suffix, l_val = cand
            midx = main_index[base]
            _bk, _pk = ikeys(v20.OPTS["mp_stream"])
            coder.index(v20.OPTS["mp_stream"], mp_stream_seed(),
                        _bk, midx, _pk)
            coder.sym("trim", v20.TRIM_SEED, trim)
            coder.sym(v20._small_key("mpcase",
                                     v20.OPTS["pcase_ctx"], scls,
                                     st.prev_mode, st.prev_class,
                                     st.prev_coarse),
                      v20._scaled(v20._mpcase_seed(scls),
                                  v20.OPTS["case_seed_div"]), case)
            coder.suffix(suffix,
                         start_ctx=base[l_val - 1].encode()[0],
                         stats=stats)
            stats["mainprefix"] += 1
        else:
            coder.bytes_seq(word.encode("utf-8", "surrogateescape"))
            stats["literal"] += 1
        rank = idx if mode in (v20.M_EXACT, v20.M_PREFIX) else \
            midx if mode in (v20.M_MAIN, v20.M_MAINPREFIX) else None
        st.advance(word, mode, rank, scls)
        i += 1

    coder.sym(v20._sep_key2(st.prev_mode, st.prev_scls,
                            st.prev_class, st.prev_coarse,
                            st.prev_id, st.prev_top_frequent),
              sep_seed, sep_id[trailing])
    blob = bytes(header) + coder.core.finish()
    return blob, stats


# ---------------- decode ----------------

def decode_phrase(blob):
    if blob[:len(MAGIC)] != MAGIC:
        raise ValueError("not a DZ21P blob")
    saved = v20._save_tables()
    try:
        v20.OPTS["ending_seed_total"] = 16384
        if _PACKAGED_TABLES:
            use_packaged_tables()
        else:
            v20._init_core(v20.CORE_FILE)
            v20._init_endings(v20.ENDINGS_FILE)
        return _decode_phrase_inner(blob)
    finally:
        if _PACKAGED_TABLES:
            use_packaged_tables()
        else:
            v20._restore_tables(saved)


def _decode_phrase_inner(blob):
    pos = len(MAGIC)
    n, pos = v20._read_varint(blob, pos)
    n_main, pos = v20._read_varint(blob, pos)
    n_seps, pos = v20._read_varint(blob, pos)
    coder = v20.Coder(False, blob[pos:], n_seps=n_seps,
                      n_main=n_main)
    # Separator list in-stream, mirroring the encoder.
    sep_list = []
    sep_bytes_list = []
    for _ in range(n_seps):
        plen = _slot_value(coder, "sepprefix")
        if plen:
            ref = _slot_value(coder, "sepref")
            if ref >= len(sep_bytes_list) or \
                    plen > len(sep_bytes_list[ref]):
                raise ValueError("DZ21P: separator prefix reference "
                                 "out of range")
            prefix = sep_bytes_list[ref][:plen]
        else:
            prefix = b""
        suffix = coder.bytes_seq(
            start_ctx=prefix[-1] if prefix else v20.TERM)
        b = prefix + suffix
        sep_bytes_list.append(b)
        sep_list.append(b.decode("utf-8", "surrogateescape"))
    exact_seed = _exact_seed_counts()
    prefix_seed = _prefix_seed_counts()
    main_seed = v20._rank_seed(max(1, n_main), scale=30.0)
    ref_seed = v20._ref_seed_counts(n_main)
    sep_seed = v20._sep_seed_counts(n_seps)

    def mp_stream_seed():
        return main_seed if v20.OPTS["mp_stream"] == "main" \
            else ref_seed

    def ref_stream_seed():
        return main_seed if v20.OPTS["ref_stream"] == "main" \
            else ref_seed

    main_words = []
    for _ in range(n_main):
        form = coder.sym("mainform", v20.MAINFORM_SEED)
        if form == 2:
            midx = coder.index(v20.OPTS["ref_stream"],
                               ref_stream_seed(), None)
            base = main_words[midx]
            trim = coder.sym("trim", v20.TRIM_SEED)
            case = coder.sym(
                v20._small_key("mpcase", v20.OPTS["pcase_ctx"],
                               v20.SC_OTHER, v20.M_EXACT, 0, 0),
                v20._scaled(v20._mpcase_seed(v20.SC_OTHER),
                            v20.OPTS["case_seed_div"]))
            l_val = len(base) - trim
            suffix = coder.suffix(
                start_ctx=base[l_val - 1].encode()[0])
            main_words.append(
                v20._apply_mp_case(base, l_val, suffix, case))
        elif form == 0:
            coder.sym("mainmode", [2, 2])
            idx = coder.index("prefix", prefix_seed, None)
            l_val = coder.sym(
                v20._small_key("Lpre", v20.OPTS["lpre_ctx"],
                               v20.SC_OTHER, v20.M_EXACT, 0, 0),
                v20._scaled(v20._lpre_seed(),
                            v20.OPTS["l_seed_div"])) + 1
            case = ("lower", "cap", "caps")[
                coder.sym(v20._small_key("pcase",
                                         v20.OPTS["pcase_ctx"],
                                         v20.SC_OTHER, v20.M_EXACT,
                                         0, 0),
                          v20._scaled(v20._pcase_seed(v20.SC_OTHER),
                                      v20.OPTS["case_seed_div"]))]
            suffix = coder.suffix(
                start_ctx=v20.CORE[idx][l_val - 1].encode()[0]
                if l_val else v20.TERM)
            word = v20.CORE[idx][:l_val] + suffix
            if case == "cap":
                word = word[:1].upper() + word[1:]
            elif case == "caps":
                word = word.upper()
            main_words.append(word)
        else:
            main_words.append(coder.bytes_seq().decode(
                "utf-8", "surrogateescape"))
    main_index = {w: i for i, w in enumerate(main_words)}

    history = []          # (sep, word) per token produced
    out_bytes = bytearray()
    st = _State()
    prev_dist = None
    i = 0
    while i < n:
        sep = sep_list[coder.sym(
            v20._sep_key2(st.prev_mode, st.prev_scls, st.prev_class,
                          st.prev_coarse, st.prev_id,
                          st.prev_top_frequent), sep_seed)]
        scls = v20._sep_class(sep, i == 0)
        pfreq = v20._prev_frequent(st.prev_id,
                                   st.prev_rank_frequent,
                                   st.id_counts)

        def ikeys(stream, _pid=st.prev_id, _ppid=st.prevprev_id,
                  _scls=scls, _pf=pfreq):
            return v20._index_keys(stream, _pid, _ppid, _scls, _pf)

        mode = coder.sym(
            v20._mode_key(scls, st.prev_mode, st.prev_class,
                          st.prev_coarse, st.prev_id,
                          st.prev_top_frequent),
            v20._scaled(_mode_seed6(), v20.OPTS["mode_seed_div"]))
        if mode == M_COPY:
            dist, byte_len = _copy_payload(coder, prev_dist)
            prev_dist = dist
            # Current output ends with the coded separator; the
            # copy span starts at the word start after it.
            if dist < 1 or byte_len < MIN_BYTES:
                raise ValueError("DZ21P: copy out of range")
            out_bytes += sep.encode("utf-8", "surrogateescape")
            start = len(out_bytes) - dist
            if start < 0:
                raise ValueError("DZ21P: copy out of range")
            span_start = len(out_bytes)
            for j in range(byte_len):
                out_bytes.append(out_bytes[start + j])
            span = bytes(out_bytes[span_start:]).decode(
                "utf-8", "surrogateescape")
            span_items, span_trailing = v20._tokenize(span)
            if not span_items or span_items[0][0] or span_trailing:
                raise ValueError("DZ21P: copy span not on token "
                                 "boundaries")
            if i + len(span_items) > n:
                raise ValueError("DZ21P: copy overruns token count")
            for t, (s_sep, w) in enumerate(span_items):
                if t == 0:
                    s_sep = sep
                    s = scls
                else:
                    s = v20._sep_class(s_sep, False)
                history.append((s_sep, w))
                wmode, rank = _word_mode_rank(w, main_index)
                _replay(coder, st, w, wmode, rank, s,
                        {"exact": exact_seed, "prefix": prefix_seed,
                         "main": main_seed,
                         "mode": v20._scaled(
                             _mode_seed6(),
                             v20.OPTS["mode_seed_div"])})
                st.advance(w, wmode, rank, s)
            i += len(span_items)
            continue
        idx = midx = None
        if mode == v20.M_EXACT:
            _bk, _pk = ikeys("exact")
            idx = coder.index("exact", exact_seed, _bk, None, _pk)
            lsym = coder.sym(
                v20._small_key("Lexact", v20.OPTS["lexact_ctx"],
                               scls, st.prev_mode, st.prev_class,
                               st.prev_coarse),
                v20._scaled(v20._lexact_seed(scls),
                            v20.OPTS["l_seed_div"]))
            entry = v20.CORE[idx]
            word = entry if lsym == 0 else \
                entry[:1].upper() + entry[1:] if lsym == 1 else \
                entry.upper()
        elif mode == v20.M_PREFIX:
            _bk, _pk = ikeys("prefix")
            idx = coder.index("prefix", prefix_seed, _bk, None, _pk)
            l_val = coder.sym(
                v20._small_key("Lpre", v20.OPTS["lpre_ctx"], scls,
                               st.prev_mode, st.prev_class,
                               st.prev_coarse),
                v20._scaled(v20._lpre_seed(),
                            v20.OPTS["l_seed_div"])) + 1
            case = ("lower", "cap", "caps")[
                coder.sym(v20._small_key("pcase",
                                         v20.OPTS["pcase_ctx"], scls,
                                         st.prev_mode, st.prev_class,
                                         st.prev_coarse),
                          v20._scaled(v20._pcase_seed(scls),
                                      v20.OPTS["case_seed_div"]))]
            suffix = coder.suffix(
                start_ctx=v20.CORE[idx][l_val - 1].encode()[0])
            word = v20.CORE[idx][:l_val] + suffix
            if case == "cap":
                word = word[:1].upper() + word[1:]
            elif case == "caps":
                word = word.upper()
        elif mode == v20.M_MAIN:
            _bk, _pk = ikeys("main")
            midx = coder.index("main", main_seed, _bk, None, _pk)
            word = main_words[midx]
        elif mode == v20.M_MAINPREFIX:
            _bk, _pk = ikeys(v20.OPTS["mp_stream"])
            midx = coder.index(v20.OPTS["mp_stream"],
                               mp_stream_seed(), _bk, None, _pk)
            base = main_words[midx]
            trim = coder.sym("trim", v20.TRIM_SEED)
            case = coder.sym(
                v20._small_key("mpcase", v20.OPTS["pcase_ctx"], scls,
                               st.prev_mode, st.prev_class,
                               st.prev_coarse),
                v20._scaled(v20._mpcase_seed(scls),
                            v20.OPTS["case_seed_div"]))
            l_val = len(base) - trim
            suffix = coder.suffix(
                start_ctx=base[l_val - 1].encode()[0])
            word = v20._apply_mp_case(base, l_val, suffix, case)
        else:
            word = coder.bytes_seq().decode("utf-8",
                                            "surrogateescape")
        history.append((sep, word))
        out_bytes += sep.encode("utf-8", "surrogateescape")
        out_bytes += word.encode("utf-8", "surrogateescape")
        rank = idx if mode in (v20.M_EXACT, v20.M_PREFIX) else \
            midx if mode in (v20.M_MAIN, v20.M_MAINPREFIX) else None
        st.advance(word, mode, rank, scls)
        i += 1
    trailing = sep_list[coder.sym(
        v20._sep_key2(st.prev_mode, st.prev_scls, st.prev_class,
                      st.prev_coarse, st.prev_id,
                      st.prev_top_frequent), sep_seed)]
    out = "".join(sep + w for sep, w in history) + trailing
    return out.encode("utf-8", "surrogateescape")


# ---------------- chooser / dispatch ----------------

def use_packaged_tables():
    """Swap v20's English tables for the brotli-stored package
    (dz_tablepack.py, rust-v21/tables/en-expandedpool.br).
    Reconstructed core/names/seeds are identical to the .txt
    pair, so every blob is byte-identical; this proves the
    packaging in the Python load path.  Legacy/other-language
    decode in v20 re-inits its own tables as before."""
    global _PACKAGED_TABLES
    _PACKAGED_TABLES = True
    import dz_tablepack
    core, endings, seeds = dz_tablepack.unpack()
    v20.CORE = core
    v20.CORE_INDEX = {w: i for i, w in enumerate(core)}
    v20.PREFIX_INDEX = {}
    for i, w in enumerate(core):
        for l_val in range(1, min(14, len(w)) + 1):
            p = w[:l_val]
            if p not in v20.PREFIX_INDEX or l_val == len(w):
                v20.PREFIX_INDEX[p] = (i, l_val)
    v20.ENDINGS = endings
    v20.ENDING_ID = {e: i for i, e in enumerate(endings)}
    v20.ENDING_SEED = seeds
    # CORE_CURRENT/ENDINGS_CURRENT keep the standing filenames:
    # the packaged tables are identical to that pair and v20's
    # save/restore works by filename.


def encode_candidates(raw, opts=None, hybrid=True):
    """All default-chooser candidates as (name, blob) in
    tie-break order: DZ20D, DZ21P (256+ bytes), then wrapped
    brotli and zstd when hybrid.  DZ candidates are unwrapped;
    external candidates carry the 7-byte DZHYB1 header, so
    min() by length is the never-worse guarantee in
    dz_hybrid.py."""
    plain, _ = v20.encode_bytes(raw)
    candidates = [("DZ20D", plain)]
    if len(raw) >= 256:
        blob, _ = encode_phrase(raw, opts)
        candidates.append(("DZ21P", blob))
    if hybrid:
        candidates.append(("brotli", dz_hybrid.wrap(
            dz_hybrid.CAND_BROTLI, dz_hybrid.brotli_compress(raw))))
        candidates.append(("zstd", dz_hybrid.wrap(
            dz_hybrid.CAND_ZSTD, dz_hybrid.zstd_compress(raw))))
    return candidates


def encode_bytes(raw, checksum=False, phrase_only=False, opts=None,
                 hybrid=True, dz20d_only=False, force=None):
    """Default encode (2026-12-17): hybrid chooser
    min(DZ20D, DZ21P, brotli+7, zstd+7), never worse than the
    DZ-only chooser; DZ21P is the standing English default
    candidate (tried at 256+ bytes).  hybrid=False restores
    the DZ-only chooser.  phrase_only / dz20d_only / force
    ("brotli"|"zstd") force one candidate for measurement.
    With checksum, each candidate is DZ20K-wrapped before
    picking, so DZ20K is always outermost."""
    forced = [name for name, on in
              (("phrase", phrase_only), ("dz20d", dz20d_only),
               (force, force is not None)) if on]
    if len(forced) > 1:
        raise ValueError(f"conflicting forced candidates: {forced}")
    if phrase_only:
        blob, _ = encode_phrase(raw, opts)
        candidates = [blob]
    elif dz20d_only:
        plain, _ = v20.encode_bytes(raw)
        candidates = [plain]
    elif force == "brotli":
        candidates = [dz_hybrid.wrap(
            dz_hybrid.CAND_BROTLI, dz_hybrid.brotli_compress(raw))]
    elif force == "zstd":
        candidates = [dz_hybrid.wrap(
            dz_hybrid.CAND_ZSTD, dz_hybrid.zstd_compress(raw))]
    elif force is not None:
        raise ValueError(f"unknown forced candidate {force!r}")
    else:
        candidates = [blob for _, blob in
                      encode_candidates(raw, opts, hybrid=hybrid)]
    if checksum:
        candidates = [dz20_checksum.wrap_blob(b, len(raw))
                      for b in candidates]
    return min(candidates, key=len)


def decode_bytes(blob):
    """DZ20K unwrap (outermost) then dispatch; DZHYB1 hybrid;
    DZ21P here; every earlier magic to pipeline22_v20
    unchanged."""
    if dz20_checksum.is_checked(blob):
        payload, original_len = dz20_checksum.unwrap_blob(blob)
        return dz20_checksum.check_decoded(
            decode_bytes(payload), original_len)
    if dz_hybrid.is_hybrid(blob):
        candidate_id, payload = dz_hybrid.unwrap(blob)
        if candidate_id == dz_hybrid.CAND_BROTLI:
            return dz_hybrid.brotli_decompress(payload)
        if candidate_id == dz_hybrid.CAND_ZSTD:
            return dz_hybrid.zstd_decompress(payload)
        # Ids 0/1: payload is a complete DZ blob.
        return decode_bytes(payload)
    if blob[:len(MAGIC)] == MAGIC:
        return decode_phrase(blob)
    return v20.decode_bytes(blob)


_FLAGS = ("--checksum", "--phrase", "--dz20d", "--no-hybrid",
          "--hybrid", "--brotli", "--zstd", "--packaged-tables")


def main(argv):
    args = list(argv[1:])
    if not args or args[0] not in ("c", "d"):
        print(__doc__)
        return 2
    cmd = args.pop(0)
    flags = {a for a in args if a in _FLAGS}
    args = [a for a in args if a not in _FLAGS]
    if len(args) != 2:
        print(__doc__)
        return 2
    if "--packaged-tables" in flags:
        use_packaged_tables()
    src, dst = args
    raw = Path(src).read_bytes()
    if cmd == "c":
        force = ("brotli" if "--brotli" in flags else
                 "zstd" if "--zstd" in flags else None)
        try:
            blob = encode_bytes(
                raw, checksum="--checksum" in flags,
                phrase_only="--phrase" in flags,
                dz20d_only="--dz20d" in flags,
                hybrid="--no-hybrid" not in flags, force=force)
        except ValueError as e:
            print(f"dz21: {e}", file=sys.stderr)
            return 2
        Path(dst).write_bytes(blob)
        # Name the winning candidate, unwrapping DZ20K/DZHYB1
        # for display only.
        inner = blob
        if dz20_checksum.is_checked(inner):
            inner, _ = dz20_checksum.unwrap_blob(inner)
        if dz_hybrid.is_hybrid(inner):
            cid, _ = dz_hybrid.unwrap(inner)
            label = f"DZHYB1/{dz_hybrid.CAND_NAMES[cid]}"
        else:
            label = inner[:5].decode("ascii", "replace")
        if dz20_checksum.is_checked(blob):
            label = f"DZ20K({label})"
        print(f"{len(raw)} -> {len(blob)} ({label})")
    else:
        try:
            out = decode_bytes(raw)
        except Exception as e:
            print(f"dz21: {e}", file=sys.stderr)
            return 1
        Path(dst).write_bytes(out)
        print(f"{len(raw)} -> {len(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
