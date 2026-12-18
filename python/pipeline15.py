#!/usr/bin/env python3
"""Full build v13 ( 2026-12-06): the held lever released.

Step 3 is now a WORD-CONTEXT model. The old two passes (choice
pass + per-dictionary index streams) become ONE stream of
global symbols. Each symbol is coded with a model chosen by
the PREVIOUS word: once a word has served as a predecessor 4
times, its own follower model switches on — symbols it has
been seen to precede are coded in that sparse context (with
an escape back to the global unigram model for new followers).
Everything else is the v12 design: quick-read profile, cores
at corpus limits, step-2 decomposition (German compound
splitter included), arithmetic-coded dictionary block, joint
separator+capital layout channel, compact binary header.
encode_text / decode_blob as before; decode is byte-exact.
"""

import json
import math
import re
import struct
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
if not (HERE / "core1024.txt").exists() and (HERE.parent / "tables").is_dir():
    HERE = HERE.parent / "tables"  # GitHub package layout
sys.path.insert(0, str(HERE))
from arith2 import MultiDecoder, MultiEncoder
from pipeline5 import (HALF, Q1, Q3, TOP, Model, arith_decode,
                       arith_encode)
from pipeline10 import is_sentence_initial, varint_bytes

LETTERS = r"A-Za-zÀ-ÖØ-öø-ÿŒœ"
TOKEN_RE = re.compile(rf"[{LETTERS}]+(?:['’][{LETTERS}]+)?|\d+")
APOS_CHARS = "'’"
PACK_NARROW = "abcdefghijklmnopqrstuvwxyz"
PACK_WIDE = PACK_NARROW + "àáâäèéêëìíîïòóôöùúûüçñÿæœß"
TAGS = ["CORE", "SMALL", "MAIN", "APOS", "NAME", "NUM"]
K_GROUP, K_REF, K_APOSREF, K_END = 0, 1, 2, 3
ITEM_OH = 0.35  # per-item overhead estimate for decomposition DP


def _load_core(fname):
    return [w.strip() for w in
            (HERE / fname).read_text().splitlines() if w.strip()]


CORES = {
    "general": _load_core("coremax-en.txt"),
    "tech": _load_core("core8192-tech.txt"),
    "french": _load_core("coremax-fr.txt"),
    "german": _load_core("core8192-de.txt"),
}


def cap_first(lf):
    return lf[0].upper() + lf[1:]


def raw_cost(w):
    return len(w.encode("utf-8"))


def has_apos(w):
    return any(c in w for c in APOS_CHARS)


# ---------------- analysis ----------------

def analyze(text):
    matches = list(TOKEN_RE.finditer(text))
    forms = [m.group() for m in matches]
    n = len(forms)
    seps = []
    prev_end = 0
    for m in matches:
        seps.append(text[prev_end:m.start()])
        prev_end = m.end()
    seps.append(text[prev_end:])
    lower_forms = [f.lower() for f in forms]

    letters = [c for f in forms for c in f if c.isalpha()]
    accented = sum(1 for c in letters if ord(c) > 127)
    acc_share = accented / max(1, len(letters))
    wide = acc_share > 0.01
    ALPHA = PACK_WIDE if wide else PACK_NARROW

    def pack_cost(s, extra=0):
        if not s:
            return 0
        if any(c not in ALPHA for c in s if c.isalpha()):
            return raw_cost(s)
        return math.ceil(len(s) * math.log2(len(ALPHA) + 1 + extra) / 8)

    coverage = {}
    for name, core in CORES.items():
        cs = set(core)
        coverage[name] = sum(1 for lf in lower_forms if lf in cs) / n
    core_name = max(coverage, key=lambda k: coverage[k])
    CORE = CORES[core_name]
    CORE_ID = {w: i + 1 for i, w in enumerate(CORE)}
    german = core_name == "german"

    name_form = {}
    n_num = n_apos = 0
    num_set = set()
    leading_zero = False
    for f, m in zip(forms, matches):
        if f.isdigit():
            n_num += 1
            num_set.add(f)
            if len(f) > 1 and f.startswith("0"):
                leading_zero = True
            continue
        if has_apos(f):
            n_apos += 1
        if f.islower():
            continue
        lf = f.lower()
        if lf in CORE_ID or len(lf) <= 1:
            continue
        if not is_sentence_initial(text, m.start()):
            name_form.setdefault(lf, f)
    names_on = len(name_form) >= 5
    apos_on = n_apos >= 10
    if n_num == 0:
        num_mode = "none"
    elif leading_zero or len(num_set) < 3:
        num_mode = "fold into MAIN"
    else:
        num_mode = "delta chain"

    def classify(form):
        if form.isdigit():
            if num_mode == "delta chain":
                return "NUM", form, 0
            return "MAIN", form, 0
        lf = form.lower()
        if names_on and lf in name_form and form == name_form[lf]:
            return "NAME", lf, 0
        if form == lf:
            state = 0
        elif form == cap_first(lf):
            state = 1
        elif len(form) > 1 and form == lf.upper():
            state = 2
        else:
            return "MAIN", form, 0
        if lf in CORE_ID:
            return "CORE", lf, state
        if has_apos(lf):
            return ("APOS" if apos_on else "MAIN"), lf, state
        if len(lf) <= 2:
            return "SMALL", lf, state
        return "MAIN", lf, state

    classified = [classify(f) for f in forms]
    freq = Counter(k for _, k, _ in classified)

    def freq_sorted(keys):
        return sorted(keys, key=lambda w: (-freq[w], w))

    dicts = {
        "CORE": CORE,
        "SMALL": freq_sorted({k for t, k, _ in classified
                              if t == "SMALL"}),
        "MAIN": freq_sorted({k for t, k, _ in classified
                             if t == "MAIN"}),
        "APOS": freq_sorted({k for t, k, _ in classified
                             if t == "APOS"}),
        "NAME": freq_sorted({k for t, k, _ in classified
                             if t == "NAME"}),
        "NUM": sorted({k for t, k, _ in classified if t == "NUM"},
                      key=lambda s: (int(s), s)),
    }
    return {
        "forms": forms, "n": n, "seps": seps, "classified": classified,
        "dicts": dicts, "core_name": core_name, "coverage": coverage,
        "wide": wide, "acc_share": acc_share, "german": german,
        "name_form": name_form, "names_on": names_on,
        "apos_on": apos_on, "num_mode": num_mode, "pack_cost": pack_cost,
    }


# ---------------- step 2: decomposition ----------------

def decompose_small(w, small_all, pack_cost):
    """Classic rule: at most one small-word anchor, anywhere."""
    best = (raw_cost(w), None)
    if w.isalpha():
        for inner in small_all:
            p = w.find(inner)
            if p >= 0:
                left, right = w[:p], w[p + len(inner):]
                cost = pack_cost(left) + 1 + pack_cost(right)
                if cost < best[0]:
                    toks = ([("G", left)] if left else []) \
                        + [("W", inner)] \
                        + ([("G", right)] if right else [])
                    best = (cost, toks)
    return best[1] if best[1] is not None else [("G", w)]


def decompose_dp(w, anchors, pack_cost):
    """German compound splitter: DP over the word, anchors of any
    length, letter groups between them."""
    n = len(w)
    anchor_set = set(anchors)
    INF = float("inf")
    cost = [INF] * (n + 1)
    cost[n] = 0
    nxt = [None] * (n + 1)
    for i in range(n - 1, -1, -1):
        for L in range(1, n - i + 1):
            c = pack_cost(w[i:i + L]) + ITEM_OH + cost[i + L]
            if c < cost[i]:
                cost[i] = c
                nxt[i] = ("G", w[i:i + L], i + L)
        for L in range(2, n - i + 1):
            a = w[i:i + L]
            if a in anchor_set:
                est = 1.2 if len(a) <= 2 else 2.2
                c = est + ITEM_OH + cost[i + L]
                if c < cost[i]:
                    cost[i] = c
                    nxt[i] = ("W", a, i + L)
    items = []
    i = 0
    while i < n:
        kind, s, j = nxt[i]
        items.append((kind, s))
        i = j
    return items


# ---------------- dictionary block ----------------

def letters_alphabet(wide=None):
    # The dictionary block always uses the full letter set:
    # tokens admit accented letters even in narrow-packing texts
    # (a stray "coöperation" in Dickens), so entries may too.
    base = PACK_WIDE
    out = list(base)
    for ch in base:
        up = ch.upper()
        if len(up) == 1 and up not in out:
            out.append(up)
    for ch in "'’0123456789":
        if ch not in out:
            out.append(ch)
    return out


def build_anchors(CORE, small_entries, german):
    anchors = [w for w in CORE if len(w) <= 2] + list(small_entries)
    if german:
        anchors += [w for w in CORE if len(w) >= 3]
    return anchors


def encode_dict_block(small_entries, main_items, name_items,
                      apos_items, anchors, known, wide):
    enc = MultiEncoder()
    L = letters_alphabet(wide)
    lidx = {c: i for i, c in enumerate(L)}
    aidx = {a: i for i, a in enumerate(anchors)}
    kidx = {k: i for i, k in enumerate(known)}

    def letters(s):
        for ch in s:
            enc.encode("letters", lidx[ch], len(L))

    def group(s):
        for i in range(0, len(s), 24):
            chunk = s[i:i + 24]
            enc.encode("kind", K_GROUP, 4)
            enc.encode("len", len(chunk) - 1, 24)
            letters(chunk)

    def entry(items):
        for it in items:
            if it[0] == "G":
                group(it[1])
            elif it[0] == "W":
                enc.encode("kind", K_REF, 4)
                enc.encode("refidx", aidx[it[1]], len(anchors))
            elif it[0] == "A":
                enc.encode("kind", K_APOSREF, 4)
                enc.encode("baseidx", kidx[it[1]], len(known))
                enc.encode("len", len(it[2]) - 1, 24)
                letters(it[2])
        enc.encode("kind", K_END, 4)

    for w in small_entries:
        entry([("G", w)])
    for items in main_items:
        entry(items)
    for items in name_items:
        entry(items)
    for items in apos_items:
        entry(items)
    return enc.finish()


def decode_dict_block(data, counts, CORE, german, wide):
    dec = MultiDecoder(data)
    L = letters_alphabet(wide)

    def read_letters():
        ln = dec.decode("len", 24) + 1
        return "".join(L[dec.decode("letters", len(L))]
                       for _ in range(ln))

    def entry(anchors, known):
        parts = []
        while True:
            k = dec.decode("kind", 4)
            if k == K_END:
                return "".join(parts)
            if k == K_GROUP:
                parts.append(read_letters())
            elif k == K_REF:
                parts.append(anchors[dec.decode("refidx", len(anchors))])
            elif k == K_APOSREF:
                base = known[dec.decode("baseidx", len(known))]
                parts.append(base + read_letters())

    small = [entry(None, None) for _ in range(counts["SMALL"])]
    anchors = build_anchors(CORE, small, german)
    main = [entry(anchors, None) for _ in range(counts["MAIN"])]
    name_forms = [entry(anchors, None) for _ in range(counts["NAME"])]
    known = CORE + small + main + [f.lower() for f in name_forms]
    apos = [entry(anchors, known) for _ in range(counts["APOS"])]
    return {"SMALL": small, "MAIN": main, "NAME_FORMS": name_forms,
            "APOS": apos}



# ---------------- step 3: word-context model ----------------

CTX_ACTIVATE = 25       # predecessor serves 25 times, then its
                        # follower model switches on
CTX_MAX_DISTINCT = 512  # followers tracked per context


class ArithCore:
    """Range coder core; the caller supplies cumulative counts."""

    def __init__(self):
        self.out = bytearray()
        self.bitbuf = 0
        self.bitcnt = 0
        self.low = 0
        self.high = TOP - 1
        self.pending = 0

    def _emit(self, bit):
        for b in [bit] + [1 - bit] * self.pending:
            self.bitbuf = (self.bitbuf << 1) | b
            self.bitcnt += 1
            if self.bitcnt == 8:
                self.out.append(self.bitbuf)
                self.bitbuf, self.bitcnt = 0, 0
        self.pending = 0

    def encode_range(self, cum_lo, cum_hi, total):
        rng = self.high - self.low + 1
        self.high = self.low + rng * cum_hi // total - 1
        self.low = self.low + rng * cum_lo // total
        while True:
            if self.high < HALF:
                self._emit(0)
            elif self.low >= HALF:
                self._emit(1)
                self.low -= HALF
                self.high -= HALF
            elif self.low >= Q1 and self.high < Q3:
                self.pending += 1
                self.low -= Q1
                self.high -= Q1
            else:
                break
            self.low = (self.low << 1) & (TOP - 1)
            self.high = ((self.high << 1) | 1) & (TOP - 1)

    def finish(self):
        self.pending += 1
        self._emit(0 if self.low < Q1 else 1)
        if self.bitcnt:
            self.out.append(self.bitbuf << (8 - self.bitcnt))
        return bytes(self.out)


class ArithCoreDec:
    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.value = 0
        for _ in range(32):
            self.value = (self.value << 1) | self._next_bit()
        self.low = 0
        self.high = TOP - 1

    def _next_bit(self):
        byte = self.data[self.pos >> 3] \
            if (self.pos >> 3) < len(self.data) else 0
        b = (byte >> (7 - (self.pos & 7))) & 1
        self.pos += 1
        return b

    def get_cum(self, total):
        rng = self.high - self.low + 1
        return ((self.value - self.low + 1) * total - 1) // rng

    def narrow(self, cum_lo, cum_hi, total):
        rng = self.high - self.low + 1
        self.high = self.low + rng * cum_hi // total - 1
        self.low = self.low + rng * cum_lo // total
        while True:
            if self.high < HALF:
                pass
            elif self.low >= HALF:
                self.low -= HALF
                self.high -= HALF
                self.value -= HALF
            elif self.low >= Q1 and self.high < Q3:
                self.low -= Q1
                self.high -= Q1
                self.value -= Q1
            else:
                break
            self.low = (self.low << 1) & (TOP - 1)
            self.high = ((self.high << 1) | 1) & (TOP - 1)
            self.value = ((self.value << 1) & (TOP - 1)) \
                | self._next_bit()


class Contexts:
    """Per-predecessor follower models, identical on both sides."""

    def __init__(self):
        self.used = Counter()
        self.models = {}

    def active(self, prev):
        return self.used[prev] >= CTX_ACTIVATE

    def get(self, prev):
        m = self.models.get(prev)
        if m is None:
            m = [[], {}, 0]
            self.models[prev] = m
        return m

    def learn(self, prev, sym):
        order, counts, _ = self.get(prev)
        if sym in counts:
            counts[sym] += 1
            self.models[prev][2] += 1
        elif len(order) < CTX_MAX_DISTINCT:
            order.append(sym)
            counts[sym] = 1
            self.models[prev][2] += 1
        if self.models[prev][2] >= (1 << 15):
            for t in order:
                counts[t] = max(1, counts[t] // 2)
            self.models[prev][2] = sum(counts.values())

    def served(self, prev):
        self.used[prev] += 1


def _enc_global(core, model, s):
    cum_lo = model.fenwick.prefix(s)
    cum_hi = cum_lo + model.counts[s]
    core.encode_range(cum_lo, cum_hi, model.fenwick.total)
    model.update(s)


def _dec_global(core, model):
    total = model.fenwick.total
    cum = core.get_cum(total)
    s = model.fenwick.find(cum)
    cum_lo = model.fenwick.prefix(s)
    core.narrow(cum_lo, cum_lo + model.counts[s], total)
    model.update(s)
    return s


def encode_step3(symbols, vocab):
    core = ArithCore()
    gmodel = Model(vocab)
    ctx = Contexts()
    for i, s in enumerate(symbols):
        prev = symbols[i - 1] if i else None
        if prev is not None and ctx.active(prev):
            order, counts, total = ctx.get(prev)
            esc = max(1, len(order))
            if s in counts:
                cum = 0
                for t in order:
                    if t == s:
                        break
                    cum += counts[t]
                core.encode_range(cum, cum + counts[s], total + esc)
            else:
                core.encode_range(total, total + esc, total + esc)
                _enc_global(core, gmodel, s)
            ctx.learn(prev, s)
        else:
            _enc_global(core, gmodel, s)
        if prev is not None:
            ctx.served(prev)
    return core.finish()


def decode_step3(data, vocab, n):
    core = ArithCoreDec(data)
    gmodel = Model(vocab)
    ctx = Contexts()
    symbols = []
    for i in range(n):
        prev = symbols[i - 1] if i else None
        if prev is not None and ctx.active(prev):
            order, counts, total = ctx.get(prev)
            esc = max(1, len(order))
            cum = core.get_cum(total + esc)
            acc = 0
            s = None
            for t in order:
                if cum < acc + counts[t]:
                    s, lo, hi = t, acc, acc + counts[t]
                    break
                acc += counts[t]
            if s is None:
                core.narrow(total, total + esc, total + esc)
                s = _dec_global(core, gmodel)
            else:
                core.narrow(lo, hi, total + esc)
            ctx.learn(prev, s)
        else:
            s = _dec_global(core, gmodel)
        symbols.append(s)
        if prev is not None:
            ctx.served(prev)
    return symbols


# ---------------- encode / decode ----------------

def encode_text(text):
    a = analyze(text)
    dicts, n = a["dicts"], a["n"]
    pack_cost = a["pack_cost"]
    CORE = dicts["CORE"]

    small_all = [w for w in CORE if len(w) <= 2] + dicts["SMALL"]
    anchors = build_anchors(CORE, dicts["SMALL"], a["german"])
    known = CORE + dicts["SMALL"] + dicts["MAIN"] + dicts["NAME"]

    def items_for(w):
        if a["german"] and w.isalpha():
            return decompose_dp(w, anchors, pack_cost)
        return decompose_small(w, small_all, pack_cost)

    main_items = [items_for(w) for w in dicts["MAIN"]]
    name_items = [items_for(a["name_form"][w]) for w in dicts["NAME"]]
    apos_items = []
    known_set = set(known)
    for w in dicts["APOS"]:
        cut = min(w.index(c) for c in APOS_CHARS if c in w)
        base, suffix = w[:cut], w[cut:]
        if base in known_set and len(base) > 2:
            apos_items.append([("A", base, suffix)])
        else:
            apos_items.append([("G", w)])

    dict_block = encode_dict_block(
        dicts["SMALL"], main_items, name_items, apos_items,
        anchors, known, a["wide"])

    num_bytes = b""
    prev = 0
    for s in dicts["NUM"]:
        v = int(s)
        num_bytes += varint_bytes(v - prev)
        prev = v

    local_id = {}
    for tag, words in dicts.items():
        for i, w in enumerate(words):
            local_id[(tag, w)] = i

    offsets = {}
    off = 0
    for tag in TAGS:
        offsets[tag] = off
        off += len(dicts[tag])
    symbols = [offsets[t] + local_id[(t, k)]
               for t, k, _ in a["classified"]]
    step3 = encode_step3(symbols, off)

    sep_list = sorted(set(a["seps"]))
    sep_id = {s: i for i, s in enumerate(sep_list)}
    case_seq = [st for _, _, st in a["classified"]]
    joint = [sep_id[a["seps"][i]] * 4 + case_seq[i] for i in range(n)]
    joint.append(sep_id[a["seps"][n]] * 4 + 3)
    layout = arith_encode(joint, len(sep_list) * 4)

    header = pack_header(a, dicts, sep_list, {
        "dict": len(dict_block), "num": len(num_bytes),
        "step3": len(step3), "layout": len(layout)})
    blob = header + dict_block + num_bytes + step3 + layout
    stats = {
        "header": len(header), "dict": len(dict_block),
        "num": len(num_bytes), "step3": len(step3),
        "layout": len(layout), "total": len(blob),
        "analysis": a, "sep_count": len(sep_list),
    }
    return blob, stats


def read_varints(data, count, pos=0):
    vals = []
    for _ in range(count):
        shift = result = 0
        while True:
            b = data[pos]
            pos += 1
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
        vals.append(result)
    return vals, pos


CORE_NAMES = ["french", "general", "german", "tech"]
NUM_MODES = ["none", "fold into MAIN", "delta chain"]


def pack_header(a, dicts, sep_list, lens):
    out = bytearray()
    out += varint_bytes(CORE_NAMES.index(a["core_name"]))
    out += varint_bytes(1 if a["wide"] else 0)
    out += varint_bytes(a["n"])
    for t in ("SMALL", "MAIN", "APOS", "NAME", "NUM"):
        out += varint_bytes(len(dicts[t]))
    out += varint_bytes(NUM_MODES.index(a["num_mode"]))
    out += varint_bytes(len(sep_list))
    for s in sep_list:
        b = s.encode("utf-8")
        out += varint_bytes(len(b))
        out += b
    for k in ("dict", "num", "step3", "layout"):
        out += varint_bytes(lens[k])
    return bytes(out)


def unpack_header(blob):
    pos = 0

    def one():
        nonlocal pos
        (v,), pos = read_varints(blob, 1, pos)
        return v

    header = {}
    header["core"] = CORE_NAMES[one()]
    header["wide"] = bool(one())
    header["n"] = one()
    counts = {}
    for t in ("SMALL", "MAIN", "APOS", "NAME", "NUM"):
        counts[t] = one()
    header["counts"] = counts
    header["num_mode"] = NUM_MODES[one()]
    nseps = one()
    seps = []
    for _ in range(nseps):
        ln = one()
        seps.append(blob[pos:pos + ln].decode("utf-8"))
        pos += ln
    header["seps"] = seps
    lens = {}
    for k in ("dict", "num", "step3", "layout"):
        lens[k] = one()
    header["lens"] = lens
    return header, pos


def decode_blob(blob):
    header, pos = unpack_header(blob)
    lens = header["lens"]
    dict_block = blob[pos:pos + lens["dict"]]
    pos += lens["dict"]
    num_bytes = blob[pos:pos + lens["num"]]
    pos += lens["num"]
    step3 = blob[pos:pos + lens["step3"]]
    pos += lens["step3"]
    layout = blob[pos:pos + lens["layout"]]

    CORE = CORES[header["core"]]
    german = header["core"] == "german"
    decoded = decode_dict_block(dict_block, header["counts"], CORE,
                                german, header["wide"])
    name_keys = [f.lower() for f in decoded["NAME_FORMS"]]
    name_form = dict(zip(name_keys, decoded["NAME_FORMS"]))
    dicts = {"CORE": CORE, "SMALL": decoded["SMALL"],
             "MAIN": decoded["MAIN"], "APOS": decoded["APOS"],
             "NAME": name_keys}
    if header["num_mode"] == "delta chain":
        deltas, _ = read_varints(num_bytes, header["counts"]["NUM"])
        vals = []
        cur = 0
        for d in deltas:
            cur += d
            vals.append(str(cur))
        dicts["NUM"] = vals
    else:
        dicts["NUM"] = []

    n = header["n"]
    offsets = {}
    off = 0
    for tag in TAGS:
        offsets[tag] = off
        off += len(dicts[tag])
    symbols = decode_step3(step3, off, n)
    sym_tags = []
    for s in symbols:
        for tag in TAGS:
            if s < offsets[tag] + len(dicts[tag]):
                sym_tags.append((tag, s - offsets[tag]))
                break
    sep_list = header["seps"]
    joint = arith_decode(layout, len(sep_list) * 4, n + 1)
    seps = [sep_list[j // 4] for j in joint]
    cases = [j % 4 for j in joint]

    parts = []
    for i in range(n):
        tag, li = sym_tags[i]
        key = dicts[tag][li]
        base = name_form[key] if tag == "NAME" else key
        state = cases[i]
        if state == 1:
            base = cap_first(base)
        elif state == 2:
            base = base.upper()
        parts.append(seps[i])
        parts.append(base)
    parts.append(seps[n])
    return "".join(parts)


def main():
    src, label, out_prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    text = src.read_text(errors="replace")
    blob, stats = encode_text(text)
    assert decode_blob(blob) == text, "round-trip failed"
    a = stats["analysis"]
    raw_size = len(text.encode("utf-8"))
    Path(out_prefix + "-final.dz").write_bytes(blob)
    lines = [
        f"Full build v13 (word-context step 3) — {label}",
        "",
        f"Text: {a['n']:,} tokens, {raw_size:,} bytes (full text)",
        "Quick read: core coverage "
        + ", ".join(f"{k} {100 * v:.0f}%" for k, v in
                    sorted(a["coverage"].items()))
        + f" -> {a['core_name']} core picked | accented "
          f"{100 * a['acc_share']:.1f}% -> "
          f"{'wide' if a['wide'] else 'narrow'} packing | names "
          f"{'on' if a['names_on'] else 'off'}, apostrophe "
          f"{'on' if a['apos_on'] else 'off'}, numbers "
          f"{a['num_mode']}"
          f"{' | German compound splitter ON' if a['german'] else ''}",
        "",
        f"Header: {stats['header']:,} bytes",
        f"Dictionaries (arithmetic-coded): {stats['dict']:,} bytes "
        f"+ numbers {stats['num']} = "
        f"{stats['dict'] + stats['num']:,} bytes",
        f"Step 3 (word-context model): {stats['step3']:,} bytes",
        f"Layout channel (separators + capitals jointly): "
        f"{stats['layout']:,} bytes ({stats['sep_count']} distinct "
        f"separators)",
        "",
        f"Grand total: {stats['total']:,} bytes = "
        f"{100 * stats['total'] / raw_size:.1f}% of the full text",
        "LOSSLESS: a real compressed file — it decodes back to "
        "the original byte for byte.",
    ]
    report = "\n".join(lines) + "\n"
    Path(out_prefix + "-report.txt").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
