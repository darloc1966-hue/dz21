# Prefix-truncation text compression: design, results, and open questions

A shareable write-up of a lossless, byte-exact text-compression project,
prepared for review by other AIs (and humans). It describes the method,
parameters, measured results, failures, and caveats. It deliberately does
not include the contents of the shared word/endings tables or any training
corpus text. Public-domain book titles and sizes are named; one private
text collection appears as sizes only.

Date of the results: 16 December 2026. All sizes below are actual encoded
file bytes, and every quoted encoding was decoded and compared
byte-for-byte with the original unless stated otherwise.

## 1. The core idea

### 1.1 Indexed word + 4-bit truncation length

Both encoder and decoder hold a shared **core table**: an ordered list of
8,192 words (the current English size), each at most 15 letters. A word in
the text can be coded as:

- a **core index**, plus
- a 4-bit value **L**:
  - **L = 0**: the exact core entry, lowercase;
  - **L = 15**: the exact core entry, Capitalized;
  - **L = 1..14**: only the first L letters of the core entry are taken,
    as a **prefix** (the core entry is then called the *carrier*), and the
    remaining suffix of the actual word is coded separately.

So one shared entry does double duty: it is a whole word in its own right,
and it is a carrier for every other word that shares a prefix with it.
Abstractly, if a carrier entry is `ABCDEFG` and the text word is `ABCDxy`,
the token is (index of `ABCDEFG`, L=4) plus the suffix `xy`. If the text
word is exactly the entry, L=0 or L=15 also carries the common case
distinction for free — no separate capitalisation channel is needed for
the two most common case forms. ALL-CAPS and mixed-case forms use small
additional case symbols or fall back to literal coding (below).

The design question the project explored is: **what should the 8,192
entries be, given that an entry's value is the sum of its exact-word value
and its carrier value for all the words it can prefix?** That turns out
to have a non-obvious answer (sections 3–6).

### 1.2 Tokenisation and the fallback paths

Text is split into word tokens and the **separators** between them
(spaces, punctuation, newlines, and anything else). Separators are coded
as symbols from a per-text separator list, so punctuation and layout are
preserved exactly. Input is handled as UTF-8 with surrogateescape, so
arbitrary bytes — including invalid UTF-8 — round-trip; anything that
cannot be reconstructed exactly from a core/prefix/MAIN form is coded
literally. The codec is lossless only; there is no lossy mode.

Each word token is coded in one of these modes (the mode itself is an
arithmetic-coded symbol):

- **EXACT** — core index + L ∈ {0, 15, ALL-CAPS};
- **PREFIX** — carrier index + L ∈ 1..14 + case + suffix (section 4);
- **MAIN** — index into a small per-text dictionary stored at the head of
  the stream. Only forms where storing once plus an index per use beats
  repeated prefix coding are admitted (minimum count 2). Because almost
  every word is exact- or prefix-codable, MAIN is mostly repeated names
  and other forms the core handles badly;
- **MAINPREFIX** (added later, section 5.2) — a MAIN entry used as a
  carrier, with a trim and a suffix;
- **LITERAL** — the exact bytes;
- **COPY** (added last, section 8) — a phrase copy from earlier in the
  text.

### 1.3 Everything in one adaptive arithmetic stream

From v17 onward, everything — separators, modes, indexes, L, case,
suffixes, the MAIN dictionary block — is interleaved in text order in a
**single adaptive arithmetic-coded stream**. Models are
decoder-synchronous: both sides update identical counts as symbols are
coded, so no frequency tables are transmitted. Static priors (shared
formulas and seeded counts) are the only head start.

This matters for interpreting the results: the (index, L) token is not a
fixed-width field in the current codec. Its cost is approximately
−log₂ p(index, L | context), so a frequent exact word can cost well under
a byte, and the 4-bit L is usually far cheaper than 4 bits because the
separator class predicts it (a sentence-ending separator predicts L=15
capitals, for example).

### 1.4 Baseline and test texts

The predecessor codec (v15) used shared 8,192-word cores, per-text
dictionaries for non-core words, and arithmetic coding with word-context
models, but no prefix truncation: a word was either in a dictionary or it
was not. The three main English test books, excluded from all English
core/endings training, are:

| text | original bytes | v15 |
|---|---:|---:|
| *A Christmas Carol* | 158,424 | 54,243 (34.2%) |
| *The Count of Monte Cristo* | 2,704,318 | 703,182 (26.0%) |
| *War and Peace* | 3,274,131 | 833,954 (25.5%) |

English training used six other public-domain books (*Great Expectations*,
*Jane Eyre*, *Moby Dick*, *Pride and Prejudice*, *Ulysses*, *The Tale of
Peter Rabbit*). One honest caveat on evaluation discipline: the test books
were excluded from table training, but some context-model parameters were
tuned on the Carol and Monte Cristo with War and Peace as validation, so
the three-book figures are not a fully untouched holdout for every
parameter. Section 11 returns to this.

## 2. Current standing sizes (headline)

Two English formats currently stand side by side:

- **DZ20D** — the standing English default, implemented identically in
  Python and Rust (byte-identical output, cross-decoding).
- **DZ21P** — a newer Python chooser candidate that adds a phrase-copy
  channel, an in-stream separator list, and rank-seeded index models
  (section 8). The encoder returns min(DZ20D, DZ21P), so it is never
  worse than DZ20D on any input. It is not yet the default because the
  Rust implementation does not speak it yet.

| text | original | DZ20D | DZ21P |
|---|---:|---:|---:|
| *A Christmas Carol* | 158,424 | 44,652 (28.2%) | **43,600 (27.5%)** |
| *The Count of Monte Cristo* | 2,704,318 | 634,926 (23.5%) | **632,006 (23.4%)** |
| *War and Peace* | 3,274,131 | 763,461 (23.3%) | **760,588 (23.2%)** |

Other languages/domains use the same stream design with their own shared
core+endings pairs, auto-picked by measured encoded size (format DZ20L
plus a language byte):

| text | original | size |
|---|---:|---:|
| *Les Misérables*, Tome I (French) | 676,624 | 177,595 (26.2%) |
| *Die Verwandlung* (German, retrained pair, section 7) | 124,191 | 34,131 (27.5%) |
| A technical article on quantum computing | 12,402 | 3,199 (25.8%) |

**The shared tables are not counted in any of these sizes.** The current
English core+endings pair is 135,240 bytes held by both sides. That is
the single most important caveat in this write-up, and section 10 deals
with it properly.

## 3. The carriers rule, and flat-vs-arithmetic economics

### 3.1 The rule

The originating insight: **if a smaller word is a prefix of a larger core
entry, the smaller word does not need its own entry.** Coding it via the
larger entry with the right L reproduces it exactly (empty suffix). The
slot it frees can hold another carrier, which brings its own set of
usable prefixes. A core built this way — no entry a proper prefix of
another — is a **carriers core**.

Measured on the candidate pool then in use (9,996 words of ≤15 letters
from a top-10k list):

- Only 7,008 pool words are **leaves** (not a proper prefix of any other
  pool word). A zero-redundancy core can contain only leaves.
- At 4,096 entries, a greedy carriers core (leaves only, chosen by
  marginal saving on a training book) has zero prefix-redundant entries,
  versus 4,058 of 4,096 in a conventionally chosen core. Average entry
  length rises from 6.35 to 7.38 letters, and distinct usable prefixes
  (L=1..14) from 11,515 to 15,800.
- At 8,192 entries, zero redundancy is impossible from that pool: at
  least 8,192 − 7,008 = 1,184 entries must be contained smaller words.
  A core achieving exactly that minimum (all 7,008 leaves plus the 1,184
  contained words with the largest marginal saving — which brings back
  the most frequent short words) has 24,148 distinct usable prefixes.

One cost of removing a smaller word: it loses its L=15 Capitalized exact
form and must route through prefix+case coding instead. That is priced
into all the measurements below.

### 3.2 Flat fixed-width tokens: carriers help, but flat loses

The first prototype (v16) coded the token at fixed width: 12-bit index +
4-bit L = exactly 16 bits per core token, with suffixes, tags and
separators in a zlib auxiliary stream.

| text | v15 | v16 flat, conventional 4,096 core | v16 flat, 4,096 carriers |
|---|---:|---:|---:|
| Carol | 54,243 | 77,723 (49.1%) | 76,448 (48.3%) |
| Monte Cristo | 703,182 | 1,172,343 (43.4%) | 1,124,355 (41.6%) |
| War and Peace | 833,954 | 1,420,632 (43.4%) | 1,369,090 (41.8%) |

The carriers rule is a real improvement even here (−1.6% to −4.1%), but
flat loses to v15 by 41–64%. Exact words dominate the token stream, and
each pays a full 2 bytes where arithmetic coding pays well under a byte
for common words. Part of the gap is also the weak zlib auxiliary
channel, not the token alone.

Two follow-up measurements sharpen the economics:

- **Upping the index to 8,192 does not help flat.** The token becomes
  17 bits, and the extra bit taxes *every* core token. Coverage improves
  a lot (tokens bypassing the core on the Carol fall from 45.5% to
  30.4%), yet the Carol improves by only 28 bytes (76,420) and the big
  books get 2.3–2.4% *worse* (1,150,126 / 1,401,728).
- **A pruned conventional core looks best flat but is an artifact.**
  Deleting every entry that is a proper prefix of a larger entry from
  the old 8,192 core leaves 5,760 entries and the best flat sizes
  (71,563 / 1,026,505 / 1,248,079). But 70–76% of tokens then bypass the
  flat token entirely and ride the zlib MAIN/literal channel, which
  prices frequent words well under the flat token cost. Any core that
  forces tokens off a weak channel "wins" — it is not evidence of a
  better core.

### 3.3 Arithmetic coding reverses the verdict

Under an entropy model of the token stream, index width stops mattering:
what matters is coverage and how predictable each index is. The same
8,192 carriers core that lost flat measured **−5.0% / −1.3% / −1.1%**
(Carol / Monte Cristo / War and Peace) against the 4,096 carriers core
in the arithmetic token model, while the pruned core was only level with
4,096 carriers (±0.5%) despite its flat "win".

Building the full arithmetic codec (v17) on the 8,192 carriers core
confirmed it:

| text | v15 | v17 arithmetic (index, L) | vs v15 |
|---|---:|---:|---:|
| Carol | 54,243 | 48,677 (30.7%) | −10.3% |
| Monte Cristo | 703,182 | 661,835 (24.5%) | −5.9% |
| War and Peace | 833,954 | 792,893 (24.2%) | −4.9% |

Where the gain comes from: (a) carriers+prefix shrinks the per-text
dictionary drastically — v15's dictionary block alone was 11,329 bytes on
the Carol; v17 stores 387 MAIN forms; (b) L=15 capitals are predicted by
separator class instead of a separate layout/case channel; (c) aggressive
word-context follower models (section 6). The arithmetic layer is worth
roughly 36–43% against the same idea coded flat.

**Lesson:** the carriers rule and prefix truncation are only worth their
keep under entropy coding. Fixed-width economics punish exactly the
frequent exact words that dominate prose, and reward gaming tokens into
whatever side channel is cheaper.

## 4. The endings index

In v17, a PREFIX suffix was coded letter by letter in an order-1 byte
model. v18 replaces that with one arithmetic symbol: an **ending id**
from a shared table of common suffixes, or ESCAPE followed by the literal
suffix bytes. The encoder picks whichever is cheaper under the current
adaptive state, by exact −log₂ p. The ending model is adaptive, seeded
from training counts (prior mass is a shared parameter, nothing is
transmitted). MAIN admission is ending-aware: a form whose suffix is in
the table is priced cheaper both as a repeated prefix and as a stored
dictionary form, so fewer forms enter MAIN.

Findings:

- **At 256 entries the win is small**: Carol 48,268 (−0.84% vs v17),
  Monte Cristo 661,381 (−0.07%), War and Peace 792,212 (−0.09%).
  PREFIX tokens are only ~1.5% of tokens, and the byte model already
  predicts common endings. The Carol gains more because it is short
  (models still warming up, suffix share higher).
- **Bigger keeps helping, to a real optimum.** A table-size sweep
  (32 → 2,663, trained on one book) improved monotonically on all three
  test books. Retrained on the six training books (64,864 suffix
  occurrences, 13,359 distinct), the optimum is **8,192 entries** with
  seed mass 16,384: Carol 47,255, Monte Cristo 657,074, War and Peace
  787,780 (−2.92% / −0.72% / −0.64% vs v17). 10,240 entries and the full
  13,359 are worse on every book — adaptive-model dilution over rare
  suffixes outweighs coverage (in-table share at 8,192 is already 97.0%
  / 88.6% / 85.3% of suffix occurrences).
- The root cause is byte-model prior dilution: roughly 17–21 bits for a
  ~3-letter suffix coded as letters, so suffix-as-symbol keeps paying
  until the table itself dilutes.
- Choosing a shorter L specifically to land on a table ending adds only
  ~0.2–0.5 points of coverage over longest-prefix representations, so
  representations were left unchanged. Conditioning the ending model on
  the prefix's last byte measured worse/neutral and is off.

Note what happened conceptually: past a few hundred entries this stops
being a "small endings table" and becomes a **shared suffix dictionary**
(the 8,192-entry table file is about 71 KB). That is accepted, with eyes
open, in the shared-table accounting of section 10.

## 5. Joint training of core and endings; MAIN as carriers

### 5.1 Joint core+endings retraining

Core and endings interact: which carriers are worth holding depends on
what suffixes cost, and which endings occur depends on the core. The
joint builder iterates (3 rounds to near-stability; core overlap
8,186/8,192 between rounds 2 and 3):

1. Select an 8,192-entry core by lazy greedy marginal saving over the
   candidate pool, pricing prefix representations with the current
   endings table (exact entry priced at 4 bits in the proxy objective;
   the alternative is literal bytes, capped by the MAIN route for
   repeated forms).
2. Rebuild the 8,192-entry endings table from suffix occurrences under
   the new core, with ending-aware MAIN selection.

Result (format DZ18C): Carol **47,082**, Monte Cristo **656,211**,
War and Peace **785,968** — a further −0.37% / −0.13% / −0.23% over the
separately trained pair. Most of it is core reselection (MAIN entries
fall roughly 5–9%); rebuilding endings under the new core adds a further
~50–250 bytes per book; rounds 2–3 are negligible.

**Important nuance:** the winning joint core *relaxes* the strict
carriers rule. Full greedy selection drops rare leaf carriers in favour
of frequent contained words, ending with 2,336 prefix-redundant entries
versus the 1,184 minimum. Forcing the carriers rule at minimum
redundancy (with endings-aware pricing) measured **worse than the
previous default on all three books**. So the carriers rule is the right
starting insight and the right shape, but enforced strictly it is not
optimal once endings and exact-word frequency are priced properly. The
proxy objective's exact-entry price (4 bits) was swept (2.5 / 6 bits;
6 was much worse) — see the open questions on proxy-vs-actual cost.

### 5.2 MAIN entries as carriers (v19)

The same trick applied to the per-text dictionary: a MAIN entry can
serve as a carrier for its variants (MAINPREFIX mode: MAIN index, a trim
of 0–8 letters from the end of the base, case, then suffix through the
endings index). MAIN entries can also be *stored* as references to an
earlier MAIN entry plus trim/case/suffix, instead of a core-prefix form.
Any shared prefix of ≥3 letters qualifies, not just morphology —
spurious bases are used when they measurably pay; reconstruction is
verified exact at encode time.

Result (DZ19M): Carol **47,011**, Monte Cristo **653,677**,
War and Peace **782,520** (−0.15% / −0.39% / −0.44% vs DZ18C). Each
mechanism (variant tokens, dropping MAIN entries that variants replace,
reference storage) pays independently in ablation; the full combination
is subadditive. Gains scale with dictionary size — the Carol's MAIN is
only 207 entries, so there are few bases to ride on.

One measured extension was left **off**: admitting a *new* MAIN entry
because its whole variant family pays for the storage. It measured a
further −61 / −335 / −402 bytes, but it interacts with MAIN-selection
repricing generally, and combining both without re-measuring would
double-count. It is still open (section 11).

## 6. Context modelling (v20)

v20 (DZ20C) keeps the joint core+endings pair and deepens the adaptive
context models. Everything is decoder-synchronous; no in-sample table is
transmitted. Adopted mechanisms:

1. **Separator model conditioned on previous-word class, with a shaped
   rank prior.** The biggest single lever. Punctuation after a function
   word is rare; after a content/name word it is common. The old global
   separator model also had a badly shaped seed (it put ~11.5% on the
   most frequent separator, which is actually 73–78% of gaps). The new
   prior is a fixed rank shape — top separator 75% share, tail ∝ i^−1.5,
   prior mass 1,024 per class model — which is decoder-known because the
   separator list is frequency-ordered.
2. **Index follower contexts keyed by (previous word, separator class)**,
   all five separator classes, learned from the first occurrence.
   (Earlier versions activated contexts only after the predecessor had
   served 25 times, then once; both measured worse. Escape count is
   2× the number of distinct followers, PPM-C style, so escapes are
   cheap exactly where novelty is high.)
3. **Two-word (trigram) follower context for frequent previous words**
   only (exact core rank < 64 or MAIN rank < 32 — rank is known from the
   first token). Pair model activates after the pair has served once;
   escape 3× distinct followers to the bigram model, which escapes to
   unigram. Both levels learn every occurrence, hit or miss, so backoff
   stays trained. Trigram-for-all-words, adaptive-frequency triggers,
   and other rank cutoffs all measured worse.
4. **Mode conditioned on the specific previous word** when it is
   frequent by the same rank rule, else on previous-word class.
5. **L/case split by previous-word coarse class** (in addition to
   separator class), and previous-word identity = actual lowercase word
   form. Both tiny; L without separator class is catastrophic
   (sentence-start capitals need it).

Result: Carol **46,373**, Monte Cristo **639,403**, War and Peace
**767,891** (−1.36% / −2.18% / −1.87% vs v19). Every mechanism pays in
ablation. Separator context is the largest piece; the shaped prior alone
is worth a comparable amount on the Carol (with the old seed, class
context was a net loss there — dilution/prior shape, not the context,
was the blocker). Trigram is small on the Carol (−9 bytes in combo) and
large on the big books (−2,193 / −4,016). Gains also held on four sanity
books (including a 5.9 KB text), so dilution does not eat small texts.

Caveats: parameters (prior mass 1,024, escape factors, rank cutoffs)
were tuned on the Carol/Monte Cristo with War and Peace as validation.
The shaped separator prior assumes a space-like top separator at ~75%;
on text where that fails (code, tables, verse) the class models still
adapt, but a measured-choice flag for the separator prior would be the
guard. Token costs also changed under the MAIN planner's feet; repricing
MAIN selection against the new context costs is unmeasured overlap.

## 7. Core size, the candidate pool, and other languages

### 7.1 The pool was the problem, not the size (DZ20D)

A core-size sweep (joint retraining at 2,048–16,384, endings kept at
8,192 to isolate the variable, actual blobs on the three test books)
found something unexpected: **every variant beat the standing 8,192
core, including a 2,048 core**, and a retrain control reproduced the
standing tables exactly, so it was not retrain noise. The candidate pool
— a top-10k word list, 9,996 words of ≤15 letters — was starving the
greedy selection.

Widening the pool to top-10k ∪ training-book word types with frequency
≥2 (26,757 candidates; hapax types excluded as mostly names/foreign
forms) at the same 8,192 size gave the best aggregate:

| core | pool | Carol | Monte Cristo | War and Peace | total |
|---|---|---:|---:|---:|---:|
| 4,096 | top-10k | 45,686 | 636,496 | 763,514 | 1,445,696 |
| 6,144 | expanded | 44,952 | 635,472 | 762,957 | 1,443,381 |
| 7,168 | expanded | 44,847 | 635,152 | 763,075 | 1,443,074 |
| **8,192** | **expanded** | **44,652** | **634,926** | **763,461** | **1,443,039** |
| 8,192 | top-10k (previous) | 46,373 | 639,403 | 767,891 | 1,453,667 |
| 9,216 | expanded | 44,532 | 634,713 | 763,954 | 1,443,199 |
| 12,288 | expanded | 44,429 | 635,257 | 765,641 | 1,445,327 |
| 16,384 | expanded | 44,633 | 638,219 | 769,781 | 1,452,633 |

Half the expanded-pool core (4,176 of 8,192 entries; overlap with the
previous core only 4,016) is ordinary English absent from the top-10k
list, and those carriers are worth more than the frequent contained
words they replace. Within the expanded pool the curve is flat from
6,144 to 10,240 (within 691 bytes aggregate), minimum at 8,192;
16,384 clearly overshoots. Per-book minima scatter, i.e. no size is a
clear per-book winner. Note the trade-off a reviewer should poke at:
6,144-expanded is within 342 bytes aggregate of 8,192-expanded with
shared tables of 119,083 instead of 135,240 bytes, and 4,096-expanded
tables are 102,391 bytes. If table size counts for anything, smaller may
be the better engineering point (section 10).

The 8,192 expanded-pool pair was adopted as DZ20D (sizes in section 2).
Adoption criterion was fixed before measuring: beat the standing default
on all three books and by ≥0.25% aggregate. It passed (−0.73%
aggregate; Carol −3.7%, Monte Cristo −0.70%, War and Peace −0.58%).

### 7.2 German: exact words beat carriers

The German pair originally rested on a single play (~31k tokens). It was
retrained on ten public-domain German texts (640,675 tokens), with three
held-out test texts by authors absent from training:
*Die Verwandlung* (124,191 bytes), *Effi Briest* (602,294), and
*Aus dem Leben eines Taugenichts* (194,481).

The interesting finding: **German wants exact words in the core far more
than English does** (capitalised nouns, compounds). The English recipe's
pricing, which favours long carriers (average core length 10.49),
lost badly; forcing more frequency words into the core won monotonically,
and a plain frequency core finished within ~20 bytes total of the
adopted joint variant over the three tests. Union endings tables (joint
∪ frequency-bootstrap, uncapped at 8,775 entries) beat either alone and
beat capping at 8,192. Bigger cores (12,288/16,384) did not pay for
their table growth.

Adopted pair results: *Die Verwandlung* 37,238 → **34,131** (−8.3%),
*Effi Briest* 168,707 → **162,563** (−3.6%), *Taugenichts* 56,615 →
**53,499** (−5.5%). MAIN entries drop sharply (e.g. 378 → 90 on
*Die Verwandlung*): the corpus core exact-covers far more of an unseen
German text. Honest caveat: the recipe/variant choice was measured on
the held-out texts (about ten variants, all within ~0.5% except the
English recipe); the third text was downloaded after the builds as a
tie-breaker and confirms the ordering.

French and technical-English pairs exist under the same scheme
(*Les Misérables* T1 177,595; quantum-computing article 3,199), with
auto-pick by measured size. Their training recipes differ in the same
spirit (French pricing already favoured exact words more than English).

### 7.3 Short texts and rank seeds

At short lengths the overhead is not the MAIN dictionary (the planner
admits ~0 entries below ~1 KB) but two other things: the separator list
stored in plaintext in the header (12.2 bytes of a 62.5-byte mean blob at
100-byte inputs; 100.8 bytes at 5 KB), and **model warm-up** — the
exact/prefix index unigrams started flat over 8,192 entries. Flat
seeding was a leftover from the carriers core, where frequent exact
words sat at the end of the table; the joint core is frequency-ordered,
so a rank seed now helps:

- exact seed `1 + int(16000/(rank+4)**1.2)`,
- prefix seed `1 + int(200/(rank+50)**0.5)`.

A prototype combining rank seeds with a 24-entry preset separator set
(and short-tuned knobs) cut Carol-slice means from 62.5 → 44.0 bytes at
100-byte inputs (−30%) and 1,883 → 1,592 at 5 KB (−15.5%), and — no
upward crossover — also won on full books (Carol 45,266 vs 46,373 at
DZ20C). The rank seeds were later folded into DZ21P (section 8), where
they combine fine with the expanded-pool core; the preset separators and
short knobs were not (short knobs measured worse on top of rank seeds in
the DZ21P context). Whether rank seeds and the in-stream separator list
transfer to French/German/technical pairs is unmeasured; their cores are
also frequency-ordered at the top, but separator habits differ by
language.

## 8. Phrase copy, and the separator-list finding (DZ21P)

The known weak case was a private text collection (sizes only):
121,697 bytes concatenated, of which a 29,656-byte prose/drafts subset.
DZ20C coded the concatenation to 39,396 bytes against brotli -q11's
20,486 (+92%); prose alone essentially tied brotli (9,337 vs 9,074).

### 8.1 Root cause: mostly not phrase repetition

The weak case turned out to be only partly phrase repetition. In that
collection, separators are 51,762 of 121,697 bytes (43%, mostly
non-ASCII/emoji), with 617 distinct separators, and DZ20D stored the
separator list **in plaintext in the header: 18,043 of its 40,033-byte
blob was header**. Any copy channel leaving that header in place fights
for the remaining stream only. (DZ20D was also slightly worse than DZ20C
on this collection — 40,033/9,851 vs 39,396/9,337 — the expanded-pool
core is book-fitted and loses a little on other text.)

This connects to an earlier negative result: recompressing finished
blobs with gzip/zstd/brotli/xz gains almost nothing, because the
arithmetic stream is incompressible by construction (7.9997+ bits/byte;
every tool grows it). The only whole-blob gains on big books (zstd
−2,123 bytes on Monte Cristo, −1,673 on War and Peace) came entirely
from the plaintext separator header. Flush/padding waste is ≤2 bytes
(one bit-packed stream, no alignment). Verdict then: no external final
stage; encode the separator list in-stream in a future format. DZ21P is
that format.

### 8.2 Design

DZ21P bundles three changes, each attributed separately below:

1. **COPY as a sixth token mode** in the ordinary arithmetic stream.
   Per token: separator symbol as before, then mode symbol. COPY payload
   is a repeat-previous-distance flag, then byte-distance−1 and
   byte-length−8, each an adaptive slot (bit-length) symbol plus
   adaptive binary mantissa bits. The span starts at the current word
   start, ends at a word end, source at an earlier token-boundary
   position; overlap allowed; the decoder appends byte-by-byte and
   tokenises the span to recover covered tokens. Encoder: greedy/lazy
   matcher, 12-byte anchor hash chains over token-boundary sources
   (8-byte anchors saturated the chains and were far too slow on big
   books), max 128 candidates, minimum span 16 bytes, copy taken only
   when estimated literal cost beats estimated copy cost by 20 bits.
   MAIN planning and the separator list cover only literally coded
   tokens. Context state after a copy is the state the last copied token
   would have left, and copied tokens silently replay into the
   follower/trigram/unigram/mode models (worth −50 bytes on the
   collection, −6 on prose, +1 on the Carol, vs no replay).
2. **Separator list in-stream.** Header is magic + three varints only;
   the list heads the arithmetic stream, each separator coded as a
   prefix reference to an earlier separator (slot-coded prefix length +
   index) plus a byte-model suffix.
3. **Rank seeds** from section 7.3.

Rejected designs, measured: a byte-copy wrapper with literal runs in one
blob (best 28,984 on the collection; residue codes at ~68% because word
context is scrambled at fragment boundaries); token-exact copy (36,246;
breaks at every differing date/name/number token); mode-before-separator
grammar (25,608 vs 25,462); order-2 separator-suffix byte model
(26,102 vs 25,042, context dilution).

### 8.3 Results and attribution

| text | original | DZ20D | DZ21P, copy disabled* | DZ21P | brotli -q11 |
|---|---:|---:|---:|---:|---:|
| Private collection, all | 121,697 | 40,033 | 27,980 | **25,042 (20.6%)** | 20,486 |
| Private collection, prose only | 29,656 | 9,851 | 9,457 | **9,323 (31.4%)** | 9,074 |
| Carol | 158,424 | 44,652 | 43,604 | **43,600 (27.5%)** | 54,424 |
| Monte Cristo | 2,704,318 | 634,926 | 632,104 | **632,006 (23.4%)** | 760,849 |
| War and Peace | 3,274,131 | 763,461 | 760,786 | **760,588 (23.2%)** | 919,280 |

\* Separator list in-stream + prefix references + rank seeds only. The
difference from full DZ21P is the phrase channel itself: collection
−2,938, prose −134, Carol −4, Monte Cristo −98, War and Peace −198.
Ablation order on the collection: 40,033 → separator list in-stream
30,118 → + prefix references 28,345 → + rank seeds 27,980 → + copy
channel 25,042. Copy counts: collection 517 copies / 42,587 copied
bytes; Carol 5 / 191; Monte Cristo 436 / 11,925; War and Peace
623 / 19,041.

Reading: the separator header was the biggest single item overall
(−11,688 of the −14,991 total on the collection); the phrase channel is
the biggest stream-side lever there but **nearly neutral on book prose
by design** (the 20-bit margin keeps it out of the word model's way);
the book gains over DZ20D are mostly rank seeds + separator list. The
collection gap to brotli narrows from +92% to +22%; the remaining gap is
high-entropy residue (unique emoji separators, names, numbers) that a
byte-context model with a built-in dictionary codes better. Prose is
within 249 bytes of brotli (+2.7%). Nothing hurts: the chooser
guarantees never worse than DZ20D.

Speed (Python): collection ~1.3 s, Carol ~1.6 s, Monte Cristo encode
93 s / decode 30 s, War and Peace 148 s / 36 s; the chooser encodes
twice. The matcher is no longer the bottleneck at 12-byte anchor; the
planner/token loop is. **Rust parity gap:** the Rust implementation
neither encodes nor decodes DZ21P yet; porting matcher, separator list,
rank seeds and replay is the follow-up before DZ21P becomes the standing
default.

## 9. Integrity: the DZ20K checksum wrapper

Plain blobs had no integrity check: a flipped byte near the end of the
Carol stream decoded silently to wrong text (same length, 4 bytes
differ); mid-stream flips raised a cryptic index error. The fix is an
opt-in, codec-agnostic wrapper around the complete unchanged inner blob:

```
magic "DZ20K" | varint payload_len | varint original_len |
CRC-32/IEEE (little-endian) over magic + both varints + payload |
inner blob (any magic)
```

- CRC-32 was chosen over a stronger hash deliberately: it provably
  catches every single-byte error and every burst ≤32 bits, and random
  multi-byte corruption passes at 2^−32. It is not authentication —
  anyone can recompute it, and a truncated cryptographic hash would be
  equally recomputable, so crypto buys nothing without a key.
- `payload_len` makes truncation/trailing garbage fail before decoding;
  `original_len` checked after decoding catches wrong-table or
  decoder-bug output. Varints are strict canonical LEB128.
- Cost is 11 bytes minimum: an 18-byte hello-world blob becomes 29
  (+61%); Carol +15 bytes (+0.032% at DZ20C size; DZ20D wrapped is
  44,667); Monte Cristo / War and Peace +16 (~+0.002%).
- Verified: exhaustive single-byte corruption (every offset × two XOR
  values on a small blob) and truncation at every length all fail
  loudly with a clear message, no output file; Python/Rust wrapped
  output byte-identical and cross-decoding; old plain blobs decode
  unchanged; a corrupt wrapped DZ21P blob is rejected.
- Recommendation: **opt-in**. Plain remains the benchmark format and the
  11-byte floor matters on tiny payloads; use the wrapper as the normal
  choice for blobs stored, transferred, or archived, where the cost is
  noise. Whether the CLI file-encode default should flip to always-on
  is an open decision.

## 10. Benchmark vs general compressors, with caveats

Method: v20 (DZ20C English / DZ20L other languages; this benchmark
predates DZ20D, DZ21P, and the German retrain — updated standing sizes
are in section 2) against rivals fed via stdin: gzip 1.12 `-9 -n`,
zstd 1.5.5 `--ultra -22`, brotli `-q 11` (python-brotli, default
lgwin 22), xz 5.4.5 `-9e`. Every encoding round-trip verified.

| text | original | v20 | gzip -9 | zstd -22 | brotli -q11 | xz -9e |
|---|---:|---:|---:|---:|---:|---:|
| Christmas Carol | 158,424 | **46,373 (29.3%)** | 63,158 | 57,839 | 54,424 | 57,004 |
| Count of Monte Cristo | 2,704,318 | **639,403 (23.6%)** | 991,787 | 772,951 | 760,849 | 764,388 |
| War and Peace | 3,274,131 | **767,891 (23.5%)** | 1,199,032 | 930,715 | 919,280 | 921,700 |
| Les Misérables T1 (fr) | 676,624 | **177,595 (26.2%)** | 256,482 | 214,704 | 211,575 | 212,008 |
| Die Verwandlung (de, pre-retrain) | 124,191 | **37,238 (30.0%)** | 46,776 | 43,053 | 42,299 | 42,592 |
| Quantum computing (tech) | 12,402 | **3,199 (25.8%)** | 4,702 | 4,530 | 3,509 | 4,632 |
| Private collection, all | 121,697 | 39,396 (32.4%) | 27,520 | 22,833 | **20,486 (16.8%)** | 22,176 |
| Private collection, prose only | 29,656 | 9,337 (31.5%) | 11,092 | 10,732 | **9,074 (30.6%)** | 10,624 |

Brotli -q11 is the strongest general rival on every row. v20 beats it on
all six book/tech texts by 8.8% (quantum article) to 16.5% (War and
Peace); against gzip the book margin is 20–36%. With DZ21P and the
German retrain, the current margins over brotli are larger still on
books (Carol 43,600 vs 54,424; Monte Cristo 632,006 vs 760,849; War and
Peace 760,588 vs 919,280; *Die Verwandlung* 34,131 vs 42,299), and the
one clear loss remains the phrase-repetitive, separator-heavy private
collection (25,042 vs 20,486), with prose essentially tied (9,323 vs
9,074).

### Honest caveats — please hold the project to these

1. **Shared tables are not counted.** English core+endings = 135,240
   bytes (DZ20D pair); at benchmark time roughly 133 KB English,
   114 KB French, 119 KB German (old pair; the retrained German pair is
   about 69 KB core + 83 KB endings, with the old pair retained for
   decoding old blobs), 136 KB technical. Brotli also has a built-in
   dictionary that is not counted per file, but it is much smaller and
   not language-fitted. The rivals are general-purpose; this codec is
   text-specialised with per-language/domain tables.
   Amortisation arithmetic (derived, not measured): against brotli,
   DZ21P saves 10,824 bytes on a Carol-sized book, so transmitting the
   135,240-byte English tables once breaks even after roughly 12–13
   such books; on Monte Cristo it saves 128,843 bytes and on War and
   Peace 158,692 bytes, so one big book roughly pays for the tables.
   If the tables are pre-installed at both ends, the per-file sizes are
   the whole story; if they must travel with a single small file, this
   codec loses badly and should not be used.
2. **Weak cases are real.** Phrase-repetitive collections with heavy
   non-word content (the private collection above) still lose to
   brotli by ~22% even after the copy channel. Binary data expands
   (5,000 random bytes → ~7,600) though it round-trips. Code, tables,
   verse, and other text where the top separator is not a space at ~75%
   are unmeasured and the shaped separator prior may mislead there.
   Very short texts pay an 8–9 byte fixed header plus separator list;
   rank seeds help, but brotli's fixed overhead is ~1–2 bytes.
3. **Evaluation discipline is imperfect.** Test books were excluded
   from English table training, but context parameters were tuned on
   two of the three test books, and the German recipe was selected on
   held-out texts. A fully untouched holdout evaluation has not been
   run for the current DZ21P configuration.
4. **Speed is asymmetric and Python is slow.** DZ21P encodes Monte
   Cristo in ~93 s in Python (chooser encodes twice); the Rust DZ20D
   implementation is byte-identical and roughly 19–32× faster than the
   Python v20, but DZ21P has no Rust port yet. Decode is also
   model-bound, not a simple table lookup.
5. **Format churn.** Each adopted change took a new magic; old magics
   still decode (dispatch by magic, tables switched accordingly), but
   the table set that must be retained for decoding grows, and changing
   any shared table breaks blobs written with it unless a new
   identifier is allocated. There is no general table-versioning scheme
   beyond magic/language bytes yet.
6. **No encryption.** This is compression only. The checksum is
   corruption detection, not authentication.

## 11. Open questions and next steps

Known follow-ups, roughly in order:

1. **Rust port of DZ21P** (matcher, in-stream separator list, rank
   seeds, context replay), then decide whether DZ21P replaces DZ20D as
   the standing English default, and what the magic should be given it
   bundles three changes.
2. **Transfer to French/German/technical**: rank seeds, in-stream
   separator list, and copy channel are English-only so far. Separator
   habits and core ordering differ; measure before assuming transfer.
3. **MAIN-selection repricing, together with carrier-aware admission**
   (section 5.2). Planner cost estimates still assume older model costs
   in places (flat-seed era, pre-context); recalibrating against the
   seeded/context/copy costs may gain a little and would settle the
   admission question without double-counting.
4. **Endings size re-sweep under current conditions.** 8,192 was optimal
   at v18 and was deliberately held fixed during the core sweep and
   since, to isolate variables. With the expanded core, context models,
   rank seeds and copy channel, the optimum (and seed mass) may have
   moved. Same for core size per language, and for the
   6,144-vs-8,192 table-size trade-off.
5. **Candidate-pool widening further.** The expanded pool was the single
   biggest recent English win. How much more is in a larger, more
   diverse training corpus (more genres, modern text), and where does
   pool quality stop mattering? Conversely, how small can the shared
   tables get before the ratio visibly suffers?
6. **Separator modelling.** A measured-choice flag for the shaped
   separator prior (for code/tables/verse); preset separators vs the
   in-stream list at short lengths; better modelling of high-entropy
   separator residue (the remaining private-collection gap).
7. **Copy-channel tuning.** Minimum span, 20-bit margin, anchor length,
   candidate cap, distance/length slot modelling, and whether copies
   should be allowed to start mid-word or cover separators under the
   new grammar. Currently near-neutral on books by design — is that the
   right operating point, or is there book gain being left behind?
8. **Context modelling headroom.** Class-based contexts, longer
   contexts for very frequent words, better escape/backoff schemes
   (PPM variants), or a small learned model — weighed against decode
   speed and the dilution failures already measured (per-word separator
   models and trigram-for-all both lost).
9. **Joint-training objective.** Greedy selection uses proxy prices
   (exact = 4 bits, etc.), not actual arithmetic-coded cost under the
   full context model. How much is lost to the proxy, and is a
   closer-to-actual objective tractable?
10. **Evaluation protocol.** A genuinely untouched holdout (new books,
    new genres, modern text, code, logs) for DZ21P, with table
    amortisation stated explicitly per scenario.
11. **Format consolidation and table versioning**, checksum default
    policy, and robustness/fuzzing beyond the current edge cases
    (empty, binary, CRLF, emoji, invalid UTF-8 all round-trip; corrupt
    wrapped blobs are rejected).

## 12. Questions for a reviewing AI

If you are reviewing this design, the most useful criticism would
address:

1. **Attribution check.** Do the ablations actually support the claimed
   sources of gain (carriers vs arithmetic coding; separator header vs
   copy channel; rank seeds vs preset separators)? Where might
   interactions be double-counted or a confound be hiding, as the
   candidate pool was hiding inside the core-size sweep?
2. **The carriers rule, relaxed.** Joint training ends with 2,336
   prefix-redundant entries and beats the strict rule. Is that a sign
   the proxy objective is mispricing exact words, or genuinely the
   right optimum? What would you expect the redundancy to be under an
   exact-cost objective?
3. **Table-size economics.** Given 135,240 bytes of English tables, is
   8,192+8,192 the right operating point, or should the design target a
   much smaller shared table (e.g. the 6,144-core point, or smaller
   still) and accept a slightly worse ratio? What amortisation
   assumptions would change your answer?
4. **Endings as a suffix dictionary.** Is an 8,192-entry shared suffix
   table the best use of ~71 KB, versus spending those bytes on a larger
   core, phrase entries, or context-model priors?
5. **Context model.** What is the next context mechanism you would try,
   given that per-word separator models, trigram-for-all, and
   order-2 separator-suffix models all lost to dilution? How would you
   test it without tuning on the test books?
6. **Copy channel.** Is token-boundary, word-start-to-word-end copying
   with a 20-bit margin the right design, or would a different span
   grammar (byte-level, separator-inclusive, fuzzy) do better on both
   books and collections? What does the near-neutrality on books imply?
7. **Separator residue.** For separator-heavy text (emoji, markup,
   logs), what modelling would close the remaining ~22% gap to brotli
   without hurting prose?
8. **Language transfer.** German preferred exact words over carriers;
   English the opposite. What property of a language (morphology,
   capitalisation, compounding) predicts the right recipe, and how
   would you set the pricing for a new language with a small corpus?
9. **Evaluation.** What holdout set and reporting format would convince
   you the gains are real and general, including table amortisation,
   speed, and weak cases? Which numbers here do you distrust most, and
   why?
10. **What is missing?** Any structural idea — representation, model,
    training objective, format — that this design is overlooking, or any
    known result from the compression literature it is reinventing
    badly?

## Appendix: version progression (English test books, bytes)

| version | change | Carol | Monte Cristo | War and Peace |
|---|---|---:|---:|---:|
| v15 | dictionaries + arithmetic + context | 54,243 | 703,182 | 833,954 |
| v16 flat | (index, L), 4,096 carriers, fixed 16-bit | 76,448 | 1,124,355 | 1,369,090 |
| v17 | arithmetic (index, L), 8,192 carriers | 48,677 | 661,835 | 792,893 |
| v18 | + endings index (8,192 table) | 47,255 | 657,074 | 787,780 |
| v18 joint | joint core+endings retrain | 47,082 | 656,211 | 785,968 |
| v19 | + MAIN entries as carriers | 47,011 | 653,677 | 782,520 |
| v20 | + deeper context | 46,373 | 639,403 | 767,891 |
| DZ20D | expanded candidate pool, same 8,192 | 44,652 | 634,926 | 763,461 |
| DZ21P | + copy channel, in-stream separators, rank seeds (chooser) | 43,600 | 632,006 | 760,588 |

Original sizes: Carol 158,424; Monte Cristo 2,704,318; War and Peace
3,274,131. Shared core+endings tables (not counted above): 135,240 bytes
for the DZ20D/DZ21P English pair.
