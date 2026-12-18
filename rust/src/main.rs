//! dz21 — Rust port of the author's v21/v20 compression codecs
//! (pipeline22_v20.py, magic DZ20D: expanded-pool joint core
//! + endings, MAIN carriers, deeper word context).  Faithful
//! port at the DZ20D defaults: same tokenizer, MAIN planning, adaptive
//! arithmetic stream and context models, so the encoder's
//! output is byte-identical to the Python build and each
//! implementation decodes the other's blobs.
//!
//! The fr/de/tech core+endings pairs (frde_codec.py, which
//! wraps the older v18 stream as DZFDE1) are included under
//! the v20 rules: `--lang` is not needed, a 5th argument of
//! en|en-old|fr|de|de-old|tech|auto selects measured-size
//! auto-pick.  English blobs are plain DZ20D (expanded-pool
//! pair adopted 2026-12-16, ../core-size-sweep-results.md);
//! en-old is plain DZ20C under the old joint pair, which
//! DZ20C/DZ19M/DZ18C blobs also decode with.  fr/de/tech
//! blobs carry magic DZ20L + 1 language byte + the v20
//! stream body (the same wrapping frde_codec.py uses around
//! v18).  Language byte: 5=en, 0=en-old, 1=fr, 3=tech, 4=de
//! (German pair retrained 2026-12-16 on a 640k-token corpus),
//! 2=de-old (the superseded Faust-only German pair, kept so
//! existing DZ20L blobs decode; auto-pick tries en/fr/de/tech
//! only).  DZFDE1 blobs only ever carried ids 0-3.
//! The decoder also reads DZ20C / DZ19M / DZ18C / DZ18B /
//! DZ18A and
//! DZFDE1 blobs under their legacy context rules, mirroring
//! pipeline22_v20.py's decoder.
//!
//! Checksum wrapper (2026-12-16, compression list item 6,
//! ../dz20_checksum.py): `--checksum` on encode wraps the
//! finished blob in magic DZ20K + payload/original length
//! varints + CRC-32 (IEEE) over header and payload, 11-15
//! bytes overhead; plain output without the flag is
//! byte-identical to before.  Decode auto-detects DZ20K,
//! verifies length and CRC before decoding and the original
//! length after, and fails with a plain error (no output
//! file) on any corruption or truncation instead of
//! returning wrong text.  Wrapped blobs are byte-identical
//! to pipeline22_v20.py's.
//!
//! DZ21P phrase-copy channel (2026-12-16, compression list
//! item 2, ../pipeline23_v21.py, ../phrase-copy-results.md):
//! COPY is a sixth token mode in the v20 stream (separator as
//! DZ20D, mode seed [60,12,2,1,1,8], repeat-distance flag +
//! slot/mantissa distance and length, span word-start to
//! word-end from a token-boundary source, overlap allowed),
//! copied tokens silently replay into the follower/trigram,
//! unigram and mode models, the separator list is coded
//! in-stream (prefix references + bytes_seq suffixes; header
//! is magic + 3 varints) and exact/prefix unigrams use rank
//! seeds.  English expanded-pool tables only.  DZ21P is the
//! standing English default candidate (2026-12-17, the author
//! approved): default English encode is the hybrid chooser
//! min(DZ20D, DZ21P, brotli+7, zstd+7) exactly as
//! pipeline23_v21.py (DZ21P tried at 256+ bytes).  DZ wins
//! are emitted unwrapped, exactly the old chooser blob
//! (Carol 43,600); brotli/zstd wins carry the DZHYB1 wrapper
//! (magic + candidate-id byte, 7 B overhead, ../dz_hybrid.py)
//! and only win including that overhead, so the default is
//! never worse than the DZ-only chooser and never worse than
//! brotli/zstd + 7.  `--no-hybrid` restores the DZ-only
//! chooser, `--phrase` forces DZ21P, `--dz20d` forces plain
//! DZ20D, `--brotli`/`--zstd` force a wrapped external
//! candidate.  DZ20K is always outermost when requested:
//! DZ20K(DZHYB1|...) or DZ20K(DZ21P).  The decoder reads
//! DZHYB1 and DZ21P beside every earlier magic.  Brotli
//! (q11/lgwin22) and zstd (level 19, one-shot) are FFI to
//! the system C libraries -- no crates are available
//! offline; see build.rs for linking and the Android note.
//! This crate is rust-v20 copied forward (dz20 there is
//! untouched and still speaks DZ20D/DZ20L/legacy + DZ20K);
//! see ../rust-v21-results.md and ../hybrid-results.md.
//!
//! Usage:
//!   dz21 c [--checksum] [--no-hybrid]
//!          [--phrase|--dz20d|--brotli|--zstd] <in> <out>
//!          [core-file] [endings-file]
//!   dz21 c [--checksum] [--no-hybrid]
//!          [--phrase|--dz20d|--brotli|--zstd] <in> <out>
//!          [en|en-old|fr|de|de-old|tech|auto]
//!   dz21 d <in> <out> [core-file] [endings-file]
//!
//! The standing English pair is embedded brotli-stored
//! (tables/en-expandedpool.br, 51,506 B, names + seed runs,
//! ../dz_tablepack.py) and inflated at load; reconstructed
//! core/names/seeds are identical to the .txt pair, so blobs
//! are byte-identical (DZ21_EN_TABLES=disk forces the files).
//! Other core/endings tables are loaded from the same data
//! files the Python codec uses: searched as given, then
//! $DZ20_TABLE_DIR, the executable's directory, its parent
//! (so a binary in rust-v21/ finds compression/*.txt), the
//! current directory and its parent.

mod unicode_tables;

use std::collections::HashMap;
use std::env;
use std::fs;
use std::hash::{BuildHasherDefault, Hash, Hasher};
use std::path::PathBuf;
use std::process::exit;
use std::rc::Rc;
use std::time::Instant;

use unicode_tables::{is_decimal, is_digit_char, is_word_letter};

// ---------------- constants (pipeline22_v20.py defaults) ----------------

const M_EXACT: u8 = 0;
const M_PREFIX: u8 = 1;
const M_MAIN: u8 = 2;
const M_LITERAL: u8 = 3;
const M_MAINPREFIX: u8 = 4;
// MAINPREFIX / main-reference case symbols
const MPC_STORED: usize = 0;
const MPC_LOWER: usize = 1;
const MPC_CAP: usize = 2;
const MPC_CAPS: usize = 3;
const TRIM_SEED: [i64; 9] = [36, 11, 18, 8, 3, 1, 1, 1, 1];
const MAINFORM_SEED: [i64; 3] = [36, 1, 10];
const LEGACY_MAINFORM_SEED: [i64; 2] = [3, 1];
// separator classes
const SC_START: usize = 0;
const SC_SENTEND: usize = 1;
const SC_NEWLINE: usize = 2;
const SC_SPACE: usize = 3;
const SC_OTHER: usize = 4;
const TERM: usize = 256; // byte-model terminator symbol
const RESCALE_AT: i64 = 1 << 15;
const CTX_MAX_DISTINCT: usize = 512;

// stream ids
const ST_EXACT: usize = 0;
const ST_PREFIX: usize = 1;
const ST_MAIN: usize = 2;
const ST_MAINPREFIX: usize = 3;

// language pairs by id: (name, core file, endings file).
// tech shares the old English joint endings, as in
// frde_codec.py.  German retrained 2026-12-16
// (de-build-corpus.py): id 4 is the new pair, id 2 the
// Faust-only pair kept for decoding existing DZ20L blobs
// (and DZFDE1, ids 0-3 only).  English likewise: id 5 is
// the expanded-pool pair adopted 2026-12-16 (core-size
// sweep), id 0 the DZ20C joint pair kept so
// DZ20C/DZ19M/DZ18C and DZ20L id-0 blobs decode.
const LANGS: [(&str, &str, &str); 6] = [
    ("en-old", "core8192-joint.txt", "endings-joint8192.txt"),
    ("fr", "core-fr-joint.txt", "endings-fr-joint.txt"),
    ("de-old", "core-de-faust.txt", "endings-de-unionk.txt"),
    ("tech", "core-tech-joint.txt", "endings-joint8192.txt"),
    ("de", "core-de-joint.txt", "endings-de-joint.txt"),
    (
        "en",
        "core8192-expandedpool-joint.txt",
        "endings-joint-core8192-expandedpool.txt",
    ),
];
// auto-pick candidates in tie-break order (*-old excluded)
const AUTO_LANGS: [usize; 4] = [5, 1, 4, 3];
const PREV_CORE_FILE: &str = "core8192-prefix-carriers.txt";
const PREV_ENDINGS_FILE: &str = "endings-big8192.txt";
const LEGACY_ENDINGS_FILE: &str = "endings256.txt";

// ---------------- small helpers ----------------

/// Python round(): round half to even.
fn py_round(x: f64) -> i64 {
    x.round_ties_even() as i64
}

fn char_len(s: &str) -> usize {
    s.chars().count()
}

/// First n chars of s (Python s[:n]).
fn prefix_chars(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

/// s[n:] by chars.
fn suffix_from(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[i..],
        None => "",
    }
}

fn char_at(s: &str, n: usize) -> Option<char> {
    s.chars().nth(n)
}

/// Python s[:1].upper() + s[1:].
fn cap_first(s: &str) -> String {
    let mut it = s.chars();
    match it.next() {
        None => String::new(),
        Some(c) => {
            let mut out: String = c.to_uppercase().collect();
            out.push_str(it.as_str());
            out
        }
    }
}

// Case kinds: 0 lower, 1 cap, 2 caps, 3 mixed.
fn case_kind(word: &str) -> u8 {
    if word == word.to_lowercase() {
        return 0;
    }
    if char_len(word) > 1 && word == word.to_uppercase() {
        return 2;
    }
    let first_upper = word.chars().next().map_or(false, |c| c.is_uppercase());
    if first_upper {
        let rest = suffix_from(word, 1);
        if rest == rest.to_lowercase() {
            return 1;
        }
    }
    3
}

fn is_digit_word(word: &str) -> bool {
    !word.is_empty() && word.chars().all(is_digit_char)
}

/// Reconstruct a MAINPREFIX / main-ref word (Python
/// _apply_mp_case).  suffix is the lowercase ending string.
fn apply_mp_case(base: &str, l_val: usize, suffix: &str, case: usize) -> String {
    if case == MPC_STORED {
        let mut out = prefix_chars(base, l_val).to_string();
        out.push_str(suffix);
        return out;
    }
    let mut lowered = prefix_chars(base, l_val).to_lowercase();
    lowered.push_str(suffix);
    match case {
        MPC_LOWER => lowered,
        MPC_CAP => cap_first(&lowered),
        _ => lowered.to_uppercase(),
    }
}

/// Apply pcase (0 lower / 1 cap / 2 caps) to a built word.
fn apply_pcase(word: String, case: usize) -> String {
    match case {
        1 => cap_first(&word),
        2 => word.to_uppercase(),
        _ => word,
    }
}

// Surrogateescape bridge: literal/suffix bytes that are not
// valid UTF-8 (only possible in a crafted blob; encoder words
// are always valid) map byte b to U+E000+b so char counts,
// slicing and case ops behave as Python's surrogates do, and
// map back to the single byte on output.  Real U+E080..U+E0FF
// cannot occur in a token word (private-use is not a word
// character), a core entry or an ending.
fn bytes_to_word(data: &[u8]) -> String {
    let mut out = String::with_capacity(data.len());
    let mut i = 0;
    while i < data.len() {
        match decode_utf8_char(&data[i..]) {
            Some((c, len)) => {
                out.push(c);
                i += len;
            }
            None => {
                out.push(char::from_u32(0xE000 + data[i] as u32).unwrap());
                i += 1;
            }
        }
    }
    out
}

fn word_to_bytes(word: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(word.len());
    for c in word.chars() {
        let v = c as u32;
        if (0xE080..=0xE0FF).contains(&v) {
            out.push((v - 0xE000) as u8);
        } else {
            let mut buf = [0u8; 4];
            out.extend_from_slice(c.encode_utf8(&mut buf).as_bytes());
        }
    }
    out
}

fn surrogate_byte_len(word: &str) -> usize {
    word.chars()
        .map(|c| {
            let v = c as u32;
            if (0xE080..=0xE0FF).contains(&v) {
                1
            } else {
                c.len_utf8()
            }
        })
        .sum()
}

/// First byte of s[n].encode('utf-8', 'surrogateescape').
fn first_byte_of_char_at(s: &str, n: usize) -> usize {
    match char_at(s, n) {
        Some(c) => {
            let v = c as u32;
            if (0xE080..=0xE0FF).contains(&v) {
                (v - 0xE000) as usize
            } else {
                let mut buf = [0u8; 4];
                c.encode_utf8(&mut buf).as_bytes()[0] as usize
            }
        }
        None => TERM,
    }
}

/// Strict UTF-8 decode of one char at the start of data
/// (Python utf-8/surrogateescape validity: no overlongs, no
/// surrogates, <= U+10FFFF).  None = invalid lead byte.
fn decode_utf8_char(data: &[u8]) -> Option<(char, usize)> {
    let b0 = *data.first()?;
    if b0 < 0x80 {
        return Some((b0 as char, 1));
    }
    let (len, lo2, hi2): (usize, u8, u8) = match b0 {
        0xC2..=0xDF => (2, 0x80, 0xBF),
        0xE0 => (3, 0xA0, 0xBF),
        0xE1..=0xEC => (3, 0x80, 0xBF),
        0xED => (3, 0x80, 0x9F),
        0xEE..=0xEF => (3, 0x80, 0xBF),
        0xF0 => (4, 0x90, 0xBF),
        0xF1..=0xF3 => (4, 0x80, 0xBF),
        0xF4 => (4, 0x80, 0x8F),
        _ => return None,
    };
    if data.len() < len {
        return None;
    }
    if !(lo2..=hi2).contains(&data[1]) {
        return None;
    }
    for &b in &data[2..len] {
        if !(0x80..=0xBF).contains(&b) {
            return None;
        }
    }
    let s = std::str::from_utf8(&data[..len]).ok()?;
    Some((s.chars().next()?, len))
}

fn varint(n: usize, out: &mut Vec<u8>) {
    let mut n = n;
    loop {
        let b = (n & 0x7F) as u8;
        n >>= 7;
        if n != 0 {
            out.push(b | 0x80);
        } else {
            out.push(b);
            return;
        }
    }
}

fn read_varint(buf: &[u8], pos: &mut usize) -> Result<usize, String> {
    let (mut n, mut shift) = (0usize, 0u32);
    loop {
        let b = *buf.get(*pos).ok_or("truncated varint")?;
        *pos += 1;
        n |= ((b & 0x7F) as usize) << shift;
        if b & 0x80 == 0 {
            return Ok(n);
        }
        shift += 7;
        if shift >= 63 {
            return Err("varint too long".to_string());
        }
    }
}

// ---------------- DZ20K checksum wrapper ----------------
// Mirrors ../dz20_checksum.py exactly (format, strict varints,
// error wording): magic + varint payload_len + varint
// original_len + CRC-32/IEEE (little-endian) over the header
// bytes before it plus the payload, then the complete inner
// blob.  No external crates, so the CRC table is built here.

const CHECK_MAGIC: &[u8] = b"DZ20K";

const CRC32_TABLE: [u32; 256] = {
    let mut table = [0u32; 256];
    let mut i = 0;
    while i < 256 {
        let mut c = i as u32;
        let mut k = 0;
        while k < 8 {
            c = if c & 1 != 0 {
                0xEDB8_8320 ^ (c >> 1)
            } else {
                c >> 1
            };
            k += 1;
        }
        table[i] = c;
        i += 1;
    }
    table
};

fn crc32(parts: &[&[u8]]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for part in parts {
        for &b in *part {
            crc = CRC32_TABLE[((crc ^ b as u32) & 0xFF) as usize]
                ^ (crc >> 8);
        }
    }
    crc ^ 0xFFFF_FFFF
}

fn varint_len(mut n: usize) -> usize {
    let mut len = 1;
    while n >= 0x80 {
        n >>= 7;
        len += 1;
    }
    len
}

fn checked_overhead(payload_len: usize, original_len: usize) -> usize {
    CHECK_MAGIC.len() + varint_len(payload_len)
        + varint_len(original_len) + 4
}

fn wrap_checked(payload: &[u8], original_len: usize) -> Vec<u8> {
    let mut out = Vec::with_capacity(
        payload.len() + checked_overhead(payload.len(), original_len));
    out.extend_from_slice(CHECK_MAGIC);
    varint(payload.len(), &mut out);
    varint(original_len, &mut out);
    let crc = crc32(&[&out, payload]);
    out.extend_from_slice(&crc.to_le_bytes());
    out.extend_from_slice(payload);
    out
}

/// Strict LEB128 for the DZ20K header: canonical, at most 10
/// bytes, value < 2^64 (as in dz20_checksum.py).
fn read_varint_strict(
    buf: &[u8],
    pos: &mut usize,
    what: &str,
) -> Result<usize, String> {
    let start = *pos;
    let (mut n, mut shift) = (0u64, 0u32);
    loop {
        if *pos >= buf.len() {
            return Err(format!(
                "truncated DZ20K header: {} length missing \
                 (blob is {} bytes)",
                what,
                buf.len()
            ));
        }
        if *pos - start >= 10 {
            return Err(format!(
                "corrupt DZ20K header: {} length varint longer \
                 than 10 bytes",
                what
            ));
        }
        let b = buf[*pos];
        *pos += 1;
        n |= ((b & 0x7F) as u64) << shift;
        if b & 0x80 == 0 {
            break;
        }
        shift += 7;
    }
    let mut canonical = Vec::new();
    varint(n as usize, &mut canonical);
    if n > usize::MAX as u64 || canonical != buf[start..*pos] {
        return Err(format!(
            "corrupt DZ20K header: non-canonical {} length",
            what
        ));
    }
    Ok(n as usize)
}

/// Verify a DZ20K blob; return (payload, original_len).  The
/// payload is handed back only after length and CRC check out.
fn unwrap_checked(blob: &[u8]) -> Result<(&[u8], usize), String> {
    if blob.len() < CHECK_MAGIC.len()
        || &blob[..CHECK_MAGIC.len()] != CHECK_MAGIC
    {
        return Err("not a DZ20K (checksummed) blob".to_string());
    }
    let mut pos = CHECK_MAGIC.len();
    let payload_len = read_varint_strict(blob, &mut pos, "payload")?;
    let original_len = read_varint_strict(blob, &mut pos, "original")?;
    let header = &blob[..pos];
    if blob.len() < pos + 4 {
        return Err(format!(
            "truncated DZ20K blob: header promises {} payload \
             bytes but the blob ends inside the checksum \
             ({} bytes total)",
            payload_len,
            blob.len()
        ));
    }
    let stored_crc = u32::from_le_bytes(
        blob[pos..pos + 4].try_into().unwrap());
    let payload = &blob[pos + 4..];
    if payload.len() != payload_len {
        let kind = if payload.len() < payload_len {
            "truncated"
        } else {
            "trailing garbage after"
        };
        return Err(format!(
            "{} DZ20K blob: header says {} payload bytes, \
             {} present",
            kind,
            payload_len,
            payload.len()
        ));
    }
    let actual_crc = crc32(&[header, payload]);
    if actual_crc != stored_crc {
        return Err(format!(
            "DZ20K checksum mismatch: stored CRC-32 {:08x}, \
             computed {:08x} -- the blob is corrupt, not \
             decoding it",
            stored_crc, actual_crc
        ));
    }
    Ok((payload, original_len))
}

// ---------------- hybrid DZHYB1 + brotli/zstd FFI ----------------
// Mirrors ../dz_hybrid.py exactly (format, candidate ids,
// encoder parameters), so hybrid blobs are byte-identical
// Python <-> Rust.  Wrapper: b"DZHYB1" + candidate-id byte +
// payload (7 B overhead).  Ids: 0=DZ21P blob, 1=DZ20D blob,
// 2=brotli stream (q11, lgwin 22, generic, one-shot),
// 3=zstd frame (level 19, one-shot ZSTD_compress, content
// size in header, no checksum).  The default encoder emits
// DZ wins unwrapped and only emits ids 2/3 (ids 0/1 decode
// for completeness); DZ20K is always outermost.
//
// No brotli/zstd crates exist offline, so these are direct
// FFI declarations against the system C libraries, linked
// by build.rs (static libbrotli{enc,dec,common}.a, shared
// libzstd.so.1 verbatim; Android must supply static archives
// via DZ_BROTLI_LIB_DIR / DZ_ZSTD_LIB_DIR -- see build.rs).

const HYBRID_MAGIC: &[u8] = b"DZHYB1";
const CAND_DZ21P: u8 = 0;
const CAND_DZ20D: u8 = 1;
const CAND_BROTLI: u8 = 2;
const CAND_ZSTD: u8 = 3;

fn hybrid_name(id: u8) -> Option<&'static str> {
    match id {
        CAND_DZ21P => Some("DZ21P"),
        CAND_DZ20D => Some("DZ20D"),
        CAND_BROTLI => Some("brotli"),
        CAND_ZSTD => Some("zstd"),
        _ => None,
    }
}

fn wrap_hybrid(candidate_id: u8, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(HYBRID_MAGIC.len() + 1 + payload.len());
    out.extend_from_slice(HYBRID_MAGIC);
    out.push(candidate_id);
    out.extend_from_slice(payload);
    out
}

fn unwrap_hybrid(blob: &[u8]) -> Result<(u8, &[u8]), String> {
    if blob.len() < HYBRID_MAGIC.len()
        || &blob[..HYBRID_MAGIC.len()] != HYBRID_MAGIC
    {
        return Err("not a DZHYB1 (hybrid) blob".to_string());
    }
    if blob.len() < HYBRID_MAGIC.len() + 1 {
        return Err(format!(
            "truncated DZHYB1 header: {} bytes, need {}",
            blob.len(),
            HYBRID_MAGIC.len() + 1
        ));
    }
    let candidate_id = blob[HYBRID_MAGIC.len()];
    if hybrid_name(candidate_id).is_none() {
        return Err(format!(
            "unknown DZHYB1 candidate id {} \
             (known: 0=DZ21P 1=DZ20D 2=brotli 3=zstd)",
            candidate_id
        ));
    }
    Ok((candidate_id, &blob[HYBRID_MAGIC.len() + 1..]))
}

mod ffi {
    use std::os::raw::{c_char, c_int, c_uchar, c_void};

    extern "C" {
        // libbrotlienc / libbrotlidec (brotli/encode.h,
        // brotli/decode.h).  BrotliEncoderMode: 0=generic.
        pub fn BrotliEncoderMaxCompressedSize(input_size: usize)
            -> usize;
        pub fn BrotliEncoderCompress(
            quality: c_int,
            lgwin: c_int,
            mode: c_int,
            input_size: usize,
            input_buffer: *const c_uchar,
            encoded_size: *mut usize,
            encoded_buffer: *mut c_uchar,
        ) -> c_int;
        // Streaming decoder (brotli/decode.h): the one-shot
        // BrotliDecoderDecompress needs the output size up
        // front, which a DZHYB1 brotli payload does not carry
        // and guessing caps legitimate expansion (20 MB of
        // 'a' is a 40-byte stream).  Result codes: 0=error,
        // 1=success, 2=needs more input, 3=needs more output.
        pub fn BrotliDecoderCreateInstance(
            alloc_func: *const c_void,
            free_func: *const c_void,
            opaque: *mut c_void,
        ) -> *mut c_void;
        pub fn BrotliDecoderDestroyInstance(state: *mut c_void);
        pub fn BrotliDecoderDecompressStream(
            state: *mut c_void,
            available_in: *mut usize,
            next_in: *mut *const c_uchar,
            available_out: *mut usize,
            next_out: *mut *mut c_uchar,
            total_out: *mut usize,
        ) -> c_int;
        // libzstd (zstd.h).
        pub fn ZSTD_compressBound(src_size: usize) -> usize;
        pub fn ZSTD_compress(
            dst: *mut c_void,
            dst_capacity: usize,
            src: *const c_void,
            src_size: usize,
            compression_level: c_int,
        ) -> usize;
        pub fn ZSTD_decompress(
            dst: *mut c_void,
            dst_capacity: usize,
            src: *const c_void,
            src_size: usize,
        ) -> usize;
        pub fn ZSTD_getFrameContentSize(
            src: *const c_void,
            src_size: usize,
        ) -> u64;
        pub fn ZSTD_isError(code: usize) -> u32;
        pub fn ZSTD_getErrorName(code: usize) -> *const c_char;
    }
}

fn brotli_compress(raw: &[u8]) -> Result<Vec<u8>, String> {
    // Quality 11, lgwin 22, generic: byte-identical to
    // python-brotli compress(quality=11) (verified).
    unsafe {
        let cap = ffi::BrotliEncoderMaxCompressedSize(raw.len());
        if cap == 0 && !raw.is_empty() {
            return Err("brotli: input too large".to_string());
        }
        let mut out = vec![0u8; cap.max(1)];
        let mut out_len = out.len();
        let ok = ffi::BrotliEncoderCompress(
            11,
            22,
            0,
            raw.len(),
            raw.as_ptr(),
            &mut out_len,
            out.as_mut_ptr(),
        );
        if ok != 1 {
            return Err("brotli compress failed".to_string());
        }
        out.truncate(out_len);
        Ok(out)
    }
}

fn brotli_decompress(payload: &[u8]) -> Result<Vec<u8>, String> {
    // Streaming decode in 64 KiB chunks: no output-size guess,
    // so expansion is unbounded exactly as python-brotli's
    // decompress (also used for the embedded tables, ~2.3x).
    // Trailing bytes after the stream are an error, matching
    // python-brotli; truncated input ends in needs-more-input
    // with nothing left to feed, also an error.
    let corrupt = || "corrupt brotli payload in DZHYB1".to_string();
    unsafe {
        let state = ffi::BrotliDecoderCreateInstance(
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null_mut(),
        );
        if state.is_null() {
            return Err("brotli decoder allocation failed".to_string());
        }
        let mut out: Vec<u8> = Vec::new();
        let mut chunk = vec![0u8; 65536];
        let mut available_in = payload.len();
        let mut next_in = payload.as_ptr();
        let result = loop {
            let mut available_out = chunk.len();
            let mut next_out = chunk.as_mut_ptr();
            let rc = ffi::BrotliDecoderDecompressStream(
                state,
                &mut available_in,
                &mut next_in,
                &mut available_out,
                &mut next_out,
                std::ptr::null_mut(),
            );
            let produced = chunk.len() - available_out;
            out.extend_from_slice(&chunk[..produced]);
            match rc {
                1 => {
                    // Success: whole payload must be consumed.
                    break if available_in == 0 {
                        Ok(out)
                    } else {
                        Err(corrupt())
                    };
                }
                3 => continue, // needs more output space
                // 0 = error; 2 = needs more input but the
                // payload is exhausted (truncated stream).
                _ => break Err(corrupt()),
            }
        };
        ffi::BrotliDecoderDestroyInstance(state);
        result
    }
}

fn zstd_error(code: usize, what: &str) -> String {
    let msg = unsafe {
        let p = ffi::ZSTD_getErrorName(code);
        if p.is_null() {
            "unknown error".to_string()
        } else {
            std::ffi::CStr::from_ptr(p)
                .to_string_lossy()
                .into_owned()
        }
    };
    format!("zstd {} failed: {}", what, msg)
}

fn zstd_compress(raw: &[u8]) -> Result<Vec<u8>, String> {
    // One-shot level 19: frame carries content size, no
    // checksum -- exactly dz_hybrid.zstd_compress (the zstd
    // CLI adds a 4-byte checksum and differs).
    unsafe {
        let cap = ffi::ZSTD_compressBound(raw.len());
        let mut out = vec![0u8; cap.max(1)];
        let n = ffi::ZSTD_compress(
            out.as_mut_ptr() as *mut std::os::raw::c_void,
            cap,
            raw.as_ptr() as *const std::os::raw::c_void,
            raw.len(),
            19,
        );
        if ffi::ZSTD_isError(n) != 0 {
            return Err(zstd_error(n, "compress"));
        }
        out.truncate(n);
        Ok(out)
    }
}

fn zstd_decompress(payload: &[u8]) -> Result<Vec<u8>, String> {
    // Sentinels from zstd.h.
    const CONTENTSIZE_UNKNOWN: u64 = u64::MAX;
    const CONTENTSIZE_ERROR: u64 = u64::MAX - 1;
    unsafe {
        let size = ffi::ZSTD_getFrameContentSize(
            payload.as_ptr() as *const std::os::raw::c_void,
            payload.len(),
        );
        if size == CONTENTSIZE_ERROR {
            return Err("corrupt zstd payload in DZHYB1: \
                        bad frame header"
                .to_string());
        }
        if size == CONTENTSIZE_UNKNOWN {
            return Err("zstd payload in DZHYB1 has no content \
                        size in its frame header (not a \
                        one-shot DZHYB1 zstd candidate)"
                .to_string());
        }
        let size = size as usize;
        let mut out = vec![0u8; size.max(1)];
        let n = ffi::ZSTD_decompress(
            out.as_mut_ptr() as *mut std::os::raw::c_void,
            size,
            payload.as_ptr() as *const std::os::raw::c_void,
            payload.len(),
        );
        if ffi::ZSTD_isError(n) != 0 {
            return Err(zstd_error(n, "decompress"));
        }
        if n != size {
            return Err(format!(
                "zstd payload in DZHYB1 decoded to {} bytes, \
                 frame header says {}",
                n, size
            ));
        }
        out.truncate(n);
        Ok(out)
    }
}

// ---------------- embedded English tables ----------------
// Brotli-stored standing pair (../dz_tablepack.py):
// payload = seed_runs (61 LEB128 (seed, run) pairs, 137 B,
// 8,192 ending seeds + ESCAPE seed) || names (8,192 core
// words + 8,192 ending names, each "\n"-terminated,
// 118,323 B); brotli q11 of the 118,460 B payload is the
// 51,506 B file below (names alone are 51,375 B; +131 B is
// the seed runs inside the stream).  Reconstructed core
// text is byte-identical to core8192-expandedpool-joint.txt
// and ending names/seeds identical to the endings file's
// names and derived seeds, so blobs are byte-identical.
// CRC-32s verified at load (sha256 in dz_tablepack.py).

const EN_TABLES_BR: &[u8] =
    include_bytes!(concat!(env!("OUT_DIR"), "/en-expandedpool.br"));
const EN_CORE_TEXT_CRC32: u32 = 0xe6b2_69a4; // 65,193 B
const EN_ENDING_NAMES_CRC32: u32 = 0xe854_0805; // 53,130 B
const EN_SEEDS_U16LE_CRC32: u32 = 0x5725_21e9; // 8,193 seeds

fn embedded_en_payload() -> Result<&'static [u8], String> {
    // Decompress once per process; parse per load_tables call.
    use std::sync::OnceLock;
    static PAYLOAD: OnceLock<Result<Vec<u8>, String>> =
        OnceLock::new();
    match PAYLOAD.get_or_init(|| brotli_decompress(EN_TABLES_BR)) {
        Ok(v) => Ok(v.as_slice()),
        Err(e) => Err(format!("embedded English tables: {}", e)),
    }
}

// FxHash-style hasher (fast integer/string keys; no DoS
// concern for a local codec).
#[derive(Default)]
struct FxHasher {
    hash: u64,
}
const FX_SEED: u64 = 0x51_7c_c1_b7_27_22_0a_95;
impl FxHasher {
    fn add(&mut self, v: u64) {
        self.hash = (self.hash.rotate_left(5) ^ v).wrapping_mul(FX_SEED);
    }
}
impl Hasher for FxHasher {
    fn finish(&self) -> u64 {
        self.hash
    }
    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.add(b as u64);
        }
    }
    fn write_u8(&mut self, v: u8) {
        self.add(v as u64);
    }
    fn write_u32(&mut self, v: u32) {
        self.add(v as u64);
    }
    fn write_u64(&mut self, v: u64) {
        self.add(v);
    }
    fn write_u128(&mut self, v: u128) {
        self.add(v as u64);
        self.add((v >> 64) as u64);
    }
    fn write_usize(&mut self, v: usize) {
        self.add(v as u64);
    }
}
type FxBuild = BuildHasherDefault<FxHasher>;
type FxMap<K, V> = HashMap<K, V, FxBuild>;

// ---------------- arithmetic coding (pipeline5/pipeline15) ----------------

const TOP: u64 = 1 << 32;
const HALF: u64 = 1 << 31;
const Q1: u64 = 1 << 30;
const Q3: u64 = 3 << 30;

struct Fenwick {
    n: usize,
    tree: Vec<i64>,
    total: i64,
}
impl Fenwick {
    fn new(n: usize) -> Fenwick {
        let mut tree = vec![0i64; n + 1];
        for i in 1..=n {
            tree[i] += 1;
            let j = i + (i & i.wrapping_neg());
            if j <= n {
                tree[j] += tree[i];
            }
        }
        Fenwick {
            n,
            tree,
            total: n as i64,
        }
    }
    fn add(&mut self, idx: usize, delta: i64) {
        let mut i = idx + 1;
        while i <= self.n {
            self.tree[i] += delta;
            i += i & i.wrapping_neg();
        }
        self.total += delta;
    }
    /// Sum of counts for symbols < idx.
    fn prefix(&self, idx: usize) -> i64 {
        let (mut s, mut i) = (0i64, idx);
        while i > 0 {
            s += self.tree[i];
            i -= i & i.wrapping_neg();
        }
        s
    }
    /// Smallest symbol whose cumulative count exceeds k.
    fn find(&self, mut k: i64) -> usize {
        let mut idx = 0usize;
        let mut bit = 1usize << (usize::BITS - self.n.leading_zeros());
        while bit != 0 {
            let nxt = idx + bit;
            if nxt <= self.n && self.tree[nxt] <= k {
                k -= self.tree[nxt];
                idx = nxt;
            }
            bit >>= 1;
        }
        idx
    }
}

struct SeededModel {
    counts: Vec<i64>,
    fenwick: Fenwick,
}
impl SeededModel {
    fn new(seed: &[i64]) -> SeededModel {
        let mut fenwick = Fenwick::new(seed.len());
        for (i, &c) in seed.iter().enumerate() {
            if c > 1 {
                fenwick.add(i, c - 1);
            }
        }
        SeededModel {
            counts: seed.to_vec(),
            fenwick,
        }
    }
    fn update(&mut self, sym: usize) {
        self.counts[sym] += 1;
        self.fenwick.add(sym, 1);
        if self.fenwick.total >= RESCALE_AT {
            for c in self.counts.iter_mut() {
                *c = (*c / 2).max(1);
            }
            self.fenwick = Fenwick::new(self.counts.len());
            for i in 0..self.counts.len() {
                if self.counts[i] > 1 {
                    self.fenwick.add(i, self.counts[i] - 1);
                }
            }
        }
    }
}

struct ArithEnc {
    out: Vec<u8>,
    bitbuf: u32,
    bitcnt: u32,
    low: u64,
    high: u64,
    pending: u64,
}
impl ArithEnc {
    fn new() -> ArithEnc {
        ArithEnc {
            out: Vec::new(),
            bitbuf: 0,
            bitcnt: 0,
            low: 0,
            high: TOP - 1,
            pending: 0,
        }
    }
    fn emit(&mut self, bit: u32) {
        for i in 0..=self.pending {
            let b = if i == 0 { bit } else { 1 - bit };
            self.bitbuf = (self.bitbuf << 1) | b;
            self.bitcnt += 1;
            if self.bitcnt == 8 {
                self.out.push(self.bitbuf as u8);
                self.bitbuf = 0;
                self.bitcnt = 0;
            }
        }
        self.pending = 0;
    }
    fn encode_range(&mut self, cum_lo: i64, cum_hi: i64, total: i64) {
        let rng = self.high - self.low + 1;
        self.high = self.low + rng * cum_hi as u64 / total as u64 - 1;
        self.low = self.low + rng * cum_lo as u64 / total as u64;
        loop {
            if self.high < HALF {
                self.emit(0);
            } else if self.low >= HALF {
                self.emit(1);
                self.low -= HALF;
                self.high -= HALF;
            } else if self.low >= Q1 && self.high < Q3 {
                self.pending += 1;
                self.low -= Q1;
                self.high -= Q1;
            } else {
                break;
            }
            self.low = (self.low << 1) & (TOP - 1);
            self.high = ((self.high << 1) | 1) & (TOP - 1);
        }
    }
    fn finish(mut self) -> Vec<u8> {
        self.pending += 1;
        let bit = if self.low < Q1 { 0 } else { 1 };
        self.emit(bit);
        if self.bitcnt > 0 {
            self.out.push((self.bitbuf << (8 - self.bitcnt)) as u8);
        }
        self.out
    }
}

struct ArithDec {
    data: Vec<u8>,
    pos: usize,
    value: u64,
    low: u64,
    high: u64,
}
impl ArithDec {
    fn new(data: Vec<u8>) -> ArithDec {
        let mut dec = ArithDec {
            data,
            pos: 0,
            value: 0,
            low: 0,
            high: TOP - 1,
        };
        for _ in 0..32 {
            dec.value = (dec.value << 1) | dec.next_bit();
        }
        dec
    }
    fn next_bit(&mut self) -> u64 {
        let byte = if (self.pos >> 3) < self.data.len() {
            self.data[self.pos >> 3]
        } else {
            0
        };
        let b = (byte >> (7 - (self.pos & 7))) & 1;
        self.pos += 1;
        b as u64
    }
    fn get_cum(&self, total: i64) -> i64 {
        let rng = self.high - self.low + 1;
        (((self.value - self.low + 1) * total as u64 - 1) / rng) as i64
    }
    fn narrow(&mut self, cum_lo: i64, cum_hi: i64, total: i64) {
        let rng = self.high - self.low + 1;
        self.high = self.low + rng * cum_hi as u64 / total as u64 - 1;
        self.low = self.low + rng * cum_lo as u64 / total as u64;
        loop {
            if self.high < HALF {
            } else if self.low >= HALF {
                self.low -= HALF;
                self.high -= HALF;
                self.value -= HALF;
            } else if self.low >= Q1 && self.high < Q3 {
                self.low -= Q1;
                self.high -= Q1;
                self.value -= Q1;
            } else {
                break;
            }
            self.low = (self.low << 1) & (TOP - 1);
            self.high = ((self.high << 1) | 1) & (TOP - 1);
            self.value = ((self.value << 1) & (TOP - 1)) | self.next_bit();
        }
    }
}

// Per-predecessor follower models (pipeline15.Contexts).
struct Follower {
    order: Vec<u32>,
    counts: Vec<i64>,
    pos: FxMap<u32, u32>,
    total: i64,
}
impl Follower {
    fn new() -> Follower {
        Follower {
            order: Vec::new(),
            counts: Vec::new(),
            pos: FxMap::default(),
            total: 0,
        }
    }
    fn learn(&mut self, sym: u32) {
        if let Some(&p) = self.pos.get(&sym) {
            self.counts[p as usize] += 1;
            self.total += 1;
        } else if self.order.len() < CTX_MAX_DISTINCT {
            self.pos.insert(sym, self.order.len() as u32);
            self.order.push(sym);
            self.counts.push(1);
            self.total += 1;
        }
        if self.total >= RESCALE_AT {
            for c in self.counts.iter_mut() {
                *c = (*c / 2).max(1);
            }
            self.total = self.counts.iter().sum();
        }
    }
    /// (cum_lo, count) if sym is a known follower.
    fn lookup(&self, sym: u32) -> Option<(i64, i64)> {
        let p = *self.pos.get(&sym)? as usize;
        let cum: i64 = self.counts[..p].iter().sum();
        Some((cum, self.counts[p]))
    }
}

struct Contexts<K: Eq + Hash + Copy> {
    used: FxMap<K, u64>,
    models: FxMap<K, Follower>,
}
impl<K: Eq + Hash + Copy> Contexts<K> {
    fn new() -> Contexts<K> {
        Contexts {
            used: FxMap::default(),
            models: FxMap::default(),
        }
    }
    fn used_count(&self, key: K) -> u64 {
        self.used.get(&key).copied().unwrap_or(0)
    }
    fn learn(&mut self, key: K, sym: u32) {
        self.models.entry(key).or_insert_with(Follower::new).learn(sym);
    }
    fn served(&mut self, key: K) {
        *self.used.entry(key).or_insert(0) += 1;
    }
}

// ---------------- core + endings tables ----------------

struct Tables {
    core: Vec<String>,
    core_index: FxMap<String, u32>,
    prefix_index: FxMap<String, (u32, usize)>, // prefix -> (index, L)
    endings: Vec<String>,
    ending_id: FxMap<String, u32>,
    ending_seed: Vec<i64>, // escape last
}

fn resolve_table(name: &str) -> PathBuf {
    let p = PathBuf::from(name);
    if p.exists() {
        return p;
    }
    let mut dirs: Vec<PathBuf> = Vec::new();
    if let Ok(d) = env::var("DZ20_TABLE_DIR") {
        dirs.push(PathBuf::from(d));
    }
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            dirs.push(dir.to_path_buf());
            if let Some(parent) = dir.parent() {
                dirs.push(parent.to_path_buf());
            }
        }
    }
    if let Ok(cwd) = env::current_dir() {
        dirs.push(cwd.clone());
        if let Some(parent) = cwd.parent() {
            dirs.push(parent.to_path_buf());
        }
    }
    for d in dirs {
        let cand = d.join(name);
        if cand.exists() {
            return cand;
        }
    }
    p
}

fn build_tables(
    core: Vec<String>,
    endings: Vec<String>,
    ending_seed: Vec<i64>,
) -> Result<Tables, String> {
    let mut core_index: FxMap<String, u32> = FxMap::default();
    for (i, w) in core.iter().enumerate() {
        if core_index.insert(w.clone(), i as u32).is_some() {
            return Err(format!("duplicate core entry {}", w));
        }
    }
    let mut prefix_index: FxMap<String, (u32, usize)> = FxMap::default();
    for (i, w) in core.iter().enumerate() {
        let wlen = char_len(w);
        for l_val in 1..=14.min(wlen) {
            let p = prefix_chars(w, l_val).to_string();
            if !prefix_index.contains_key(&p) || l_val == wlen {
                prefix_index.insert(p, (i as u32, l_val));
            }
        }
    }
    let mut ending_id: FxMap<String, u32> = FxMap::default();
    for (i, e) in endings.iter().enumerate() {
        if ending_id.insert(e.clone(), i as u32).is_some() {
            return Err(format!("duplicate ending {:?}", e));
        }
    }
    Ok(Tables {
        core,
        core_index,
        prefix_index,
        endings,
        ending_id,
        ending_seed,
    })
}

/// Load core/endings from the .txt data files (the original
/// path; every pair except the standing English one, and the
/// English pair under DZ21_EN_TABLES=disk).
fn load_tables_disk(
    core_file: &str,
    endings_file: &str,
    ending_seed_total: i64,
) -> Result<Tables, String> {
    let core_path = resolve_table(core_file);
    let core_text = fs::read_to_string(&core_path).map_err(|e| {
        format!("cannot read core {}: {}", core_path.display(), e)
    })?;
    let core: Vec<String> = core_text
        .lines()
        .map(|w| w.trim().to_string())
        .filter(|w| !w.is_empty())
        .collect();
    let endings_path = resolve_table(endings_file);
    let endings_text = fs::read_to_string(&endings_path).map_err(|e| {
        format!(
            "cannot read endings {}: {}",
            endings_path.display(),
            e
        )
    })?;
    let (mut endings, mut counts, mut escape) =
        (Vec::new(), Vec::new(), 0i64);
    for line in endings_text.lines() {
        if line.is_empty() {
            continue;
        }
        let (name, c) = match line.split_once('\t') {
            Some((n, c)) => (n, c),
            None => (line, "0"),
        };
        let c: i64 = c.trim().parse().map_err(|_| {
            format!("bad endings count in line {:?}", line)
        })?;
        if name == "ESCAPE" {
            escape = c;
        } else {
            endings.push(if name == "-" {
                String::new()
            } else {
                name.to_string()
            });
            counts.push(c);
        }
    }
    let total: i64 = counts.iter().sum::<i64>() + escape;
    let scale = ending_seed_total as f64 / total.max(1) as f64;
    let mut ending_seed: Vec<i64> = counts
        .iter()
        .map(|&c| py_round(c as f64 * scale).max(1))
        .collect();
    ending_seed.push(py_round(escape as f64 * scale).max(1));
    build_tables(core, endings, ending_seed)
}

/// Load the standing English pair from the embedded
/// brotli-stored package (tables/en-expandedpool.br).
/// Reconstructed core text / ending names / seeds are
/// CRC-verified against the .txt pair's values.
fn load_embedded_en_tables() -> Result<Tables, String> {
    let payload = embedded_en_payload()?;
    // Seed runs: LEB128 (seed, run) pairs, 8,193 seeds.
    let mut pos = 0usize;
    let mut seeds: Vec<i64> = Vec::with_capacity(8193);
    let read_leb = |pos: &mut usize| -> Result<i64, String> {
        let (mut n, mut shift) = (0i64, 0u32);
        loop {
            let b = *payload.get(*pos).ok_or(
                "embedded English tables: truncated seed runs",
            )?;
            *pos += 1;
            n |= ((b & 0x7F) as i64) << shift;
            if b & 0x80 == 0 {
                return Ok(n);
            }
            shift += 7;
            if shift > 63 {
                return Err(
                    "embedded English tables: seed varint too long"
                        .to_string(),
                );
            }
        }
    };
    while seeds.len() < 8193 {
        let seed = read_leb(&mut pos)?;
        let run = read_leb(&mut pos)?;
        if seed < 1 || run < 1 || seeds.len() + run as usize > 8193 {
            return Err(
                "embedded English tables: bad seed run".to_string());
        }
        seeds.extend(std::iter::repeat(seed).take(run as usize));
    }
    let names = std::str::from_utf8(&payload[pos..]).map_err(|_| {
        "embedded English tables: names not UTF-8".to_string()
    })?;
    let lines: Vec<&str> = names.split('\n').collect();
    if lines.len() != 8192 + 8192 + 1 || !lines[16384].is_empty() {
        return Err(format!(
            "embedded English tables: {} name lines, expected 16384",
            lines.len().saturating_sub(1)
        ));
    }
    let core: Vec<String> =
        lines[..8192].iter().map(|w| w.to_string()).collect();
    let ending_names: Vec<String> =
        lines[8192..16384].iter().map(|w| w.to_string()).collect();
    // Hash-verify reconstruction (CRC-32; sha256 values in
    // ../dz_tablepack.py / ../hybrid-results.md).
    let core_text = format!("{}\n", core.join("\n"));
    let ending_text = format!("{}\n", ending_names.join("\n"));
    let seed_bytes: Vec<u8> = seeds
        .iter()
        .flat_map(|s| (*s as u16).to_le_bytes())
        .collect();
    if crc32(&[core_text.as_bytes()]) != EN_CORE_TEXT_CRC32
        || crc32(&[ending_text.as_bytes()])
            != EN_ENDING_NAMES_CRC32
        || crc32(&[&seed_bytes]) != EN_SEEDS_U16LE_CRC32
    {
        return Err(
            "embedded English tables: reconstruction CRC mismatch"
                .to_string(),
        );
    }
    let endings: Vec<String> = ending_names
        .into_iter()
        .map(|n| if n == "-" { String::new() } else { n })
        .collect();
    build_tables(core, endings, seeds)
}

fn load_tables(
    core_file: &str,
    endings_file: &str,
    ending_seed_total: i64,
) -> Result<Tables, String> {
    // Standing English pair: embedded package by default
    // (identical tables, no data files needed -- the Android
    // path).  DZ21_EN_TABLES=disk forces the .txt files, e.g.
    // after retraining the pair under the same names.  Any
    // other pair (legacy, fr/de/tech, explicit paths) loads
    // from disk exactly as before.
    if core_file == LANGS[5].1
        && endings_file == LANGS[5].2
        && ending_seed_total == 16384
        && env::var("DZ21_EN_TABLES").as_deref() != Ok("disk")
    {
        return load_embedded_en_tables();
    }
    load_tables_disk(core_file, endings_file, ending_seed_total)
}

#[derive(Clone)]
struct Rep {
    mode: u8, // M_EXACT or M_PREFIX
    idx: usize,
    l_val: usize,
    case: u8, // 0 lower, 1 cap, 2 caps
    suffix: String,
}

/// Core representation of a word form, or None (Python
/// _core_repr; reconstruction verified).
fn core_repr(tables: &Tables, word: &str, lower: &str) -> Option<Rep> {
    if is_digit_word(word) {
        return None;
    }
    let kind = case_kind(word);
    if kind == 3 {
        return None;
    }
    if let Some(&idx) = tables.core_index.get(lower) {
        let idx = idx as usize;
        let entry = &tables.core[idx];
        if kind == 0 {
            return Some(Rep {
                mode: M_EXACT,
                idx,
                l_val: 0,
                case: 0,
                suffix: String::new(),
            });
        }
        if kind == 1 && cap_first(entry) == word {
            return Some(Rep {
                mode: M_EXACT,
                idx,
                l_val: 15,
                case: 1,
                suffix: String::new(),
            });
        }
        if kind == 2 && entry.to_uppercase() == word {
            return Some(Rep {
                mode: M_EXACT,
                idx,
                l_val: 0,
                case: 2,
                suffix: String::new(),
            });
        }
        return None;
    }
    let lower_len = char_len(lower);
    for length in (1..=14.min(lower_len)).rev() {
        let hit = tables.prefix_index.get(prefix_chars(lower, length));
        let (idx, l_val) = match hit {
            Some(&(i, l)) => (i as usize, l),
            None => continue,
        };
        let suffix = suffix_from(lower, l_val).to_string();
        let mut rebuilt_lower = prefix_chars(&tables.core[idx], l_val).to_string();
        rebuilt_lower.push_str(&suffix);
        if rebuilt_lower != lower {
            continue;
        }
        let rebuilt = match kind {
            0 => rebuilt_lower,
            1 => cap_first(&rebuilt_lower),
            _ => rebuilt_lower.to_uppercase(),
        };
        if rebuilt != word {
            return None;
        }
        return Some(Rep {
            mode: M_PREFIX,
            idx,
            l_val,
            case: kind,
            suffix,
        });
    }
    None
}

fn sep_class(sep: &[u8], first: bool) -> usize {
    if first {
        return SC_START;
    }
    if sep.iter().any(|&b| b == b'.' || b == b'!' || b == b'?') {
        return SC_SENTEND;
    }
    if sep.contains(&b'\n') {
        return SC_NEWLINE;
    }
    if sep == b" " {
        return SC_SPACE;
    }
    SC_OTHER
}

// ---------------- seeds ----------------

const LEXACT_SEED: [[i64; 3]; 5] = [
    [2, 40, 1],
    [2, 40, 1],
    [20, 10, 1],
    [40, 3, 1],
    [40, 4, 1],
];
const PCASE_SEED: [[i64; 3]; 5] = [[2, 20, 1], [2, 20, 1], [8, 6, 1], [8, 1, 1], [8, 2, 1]];
const MPCASE_SEED: [[i64; 4]; 5] = [
    [12, 1, 12, 1],
    [12, 1, 12, 1],
    [16, 2, 6, 1],
    [24, 3, 1, 1],
    [20, 3, 2, 1],
];
const LPRE_SEED: [i64; 14] = [1, 6, 20, 22, 12, 7, 4, 2, 1, 1, 1, 1, 1, 1];

fn mode_seed(legacy: bool) -> Vec<i64> {
    if legacy {
        vec![60, 12, 2, 1]
    } else {
        vec![60, 12, 2, 1, 1] // MAINPREFIX seed 1
    }
}

fn scaled(seed: &[i64], div: f64) -> Vec<i64> {
    if div == 1.0 {
        return seed.to_vec();
    }
    seed.iter()
        .map(|&c| py_round(c as f64 / div).max(1))
        .collect()
}

fn rank_seed(n: usize, scale: f64, base: f64) -> Vec<i64> {
    (0..n)
        .map(|i| 1 + (scale / (i as f64 + base)) as i64)
        .collect()
}

/// Rank prior for the MAINPREFIX base index: 100/(rank+12).
fn ref_seed_counts(n_main: usize) -> Vec<i64> {
    (0..n_main.max(1))
        .map(|i| py_round(100.0 / (i as f64 + 12.0)).max(1))
        .collect()
}

/// Separator seed: v20 shaped rank prior (top separator 75%
/// share, tail ~ i^-1.5, mass 1024, floor 1), or the legacy
/// rank seed (scale 200, base 2).
fn sep_seed_counts(n_seps: usize, legacy_ctx: bool) -> Vec<i64> {
    if legacy_ctx {
        return rank_seed(n_seps, 200.0, 2.0);
    }
    if n_seps == 0 {
        return Vec::new();
    }
    let (top, alpha, mass) = (0.75f64, 1.5f64, 1024.0f64);
    let tail: Vec<f64> = (1..n_seps).map(|i| (i as f64).powf(-alpha)).collect();
    let tail_total: f64 = tail.iter().sum();
    let tail_total = if tail_total == 0.0 { 1.0 } else { tail_total };
    let mut shares = vec![top];
    for t in tail {
        shares.push((1.0 - top) * t / tail_total);
    }
    shares
        .iter()
        .map(|&sh| 1 + py_round(mass * sh))
        .collect()
}

fn byte_prior() -> &'static [i64; 257] {
    static PRIOR: std::sync::OnceLock<[i64; 257]> = std::sync::OnceLock::new();
    PRIOR.get_or_init(|| {
        let mut prior = [1i64; 257];
        let weights: [(&str, i64); 23] = [
            ("e", 24),
            ("s", 20),
            ("t", 18),
            ("a", 16),
            ("r", 16),
            ("n", 15),
            ("i", 14),
            ("o", 14),
            ("l", 12),
            ("d", 10),
            ("u", 8),
            ("c", 8),
            ("m", 7),
            ("p", 6),
            ("g", 6),
            ("h", 6),
            ("y", 6),
            ("b", 5),
            ("f", 5),
            ("v", 4),
            ("k", 3),
            ("w", 3),
            ("'’", 3),
        ];
        for (ch, w) in weights {
            for c in ch.chars() {
                let mut buf = [0u8; 4];
                for &b in c.encode_utf8(&mut buf).as_bytes() {
                    prior[b as usize] += w;
                }
            }
        }
        prior[TERM] = 80;
        prior
    })
}

// Previous-word class (13) / coarse class (6): decoder-
// synchronous from previous mode + rank.
fn prev_class(prev_mode: Option<u8>, rank: Option<usize>) -> usize {
    let mode = match prev_mode {
        None => return 0,
        Some(m) => m,
    };
    let rank = rank.unwrap_or(usize::MAX);
    match mode {
        M_EXACT => {
            for (i, lim) in [8usize, 32, 128, 512, 2048].iter().enumerate() {
                if rank < *lim {
                    return 1 + i;
                }
            }
            6
        }
        M_PREFIX => {
            if rank < 512 {
                7
            } else {
                8
            }
        }
        M_MAIN | M_MAINPREFIX => {
            if rank < 16 {
                9
            } else if rank < 128 {
                10
            } else {
                11
            }
        }
        _ => 12, // literal
    }
}

fn prev_coarse(prev_mode: Option<u8>, rank: Option<usize>) -> usize {
    let mode = match prev_mode {
        None => return 0,
        Some(m) => m,
    };
    let rank = rank.unwrap_or(usize::MAX);
    match mode {
        M_EXACT => {
            if rank < 32 {
                1
            } else {
                2
            }
        }
        M_PREFIX => 3,
        M_MAIN | M_MAINPREFIX => 4,
        _ => 5, // literal
    }
}

/// Frequent-by-rank previous word (trigram / mode context):
/// exact core rank < 64 or MAIN rank < 32.
fn rank_frequent(mode: u8, rank: usize) -> bool {
    match mode {
        M_EXACT => rank < 64,
        M_MAIN | M_MAINPREFIX => rank < 32,
        _ => false,
    }
}

// ---------------- coder (one arithmetic stream) ----------------

// Model keys, packed: tag << 56 | a << 8 | b.
const fn mkey(tag: u64, a: u64, b: u64) -> u64 {
    (tag << 56) | (a << 8) | b
}
const K_SEP: u64 = 1; // a = prev class (v20) / 0 (legacy)
const K_MODE_CLASS: u64 = 2; // a = prev class
const K_MODE_LEGACY: u64 = 3; // a = scls, b = prev mode
const K_MODE_PREV: u64 = 4; // a = previous-word identity
const K_LEXACT: u64 = 5; // a = scls, b = prev coarse (0 legacy)
const K_LPRE: u64 = 6;
const K_PCASE: u64 = 7;
const K_MPCASE: u64 = 8;
const K_BYTE: u64 = 9; // a = previous byte / TERM
const K_ENDING: u64 = 10;
const K_TRIM: u64 = 11;
const K_MAINFORM: u64 = 12;
const K_MAINMODE: u64 = 13;

struct Stream {
    ctx: Contexts<u64>,
    model: SeededModel,
    tri: Contexts<u128>,
}

struct Coder {
    encoding: bool,
    enc: Option<ArithEnc>,
    dec: Option<ArithDec>,
    models: FxMap<u64, SeededModel>,
    streams: [Option<Stream>; 4],
    ctx_activate: u64, // 0 = v20, 1 = legacy
    tables: Rc<Tables>,
}

impl Coder {
    fn new_encoding(tables: Rc<Tables>) -> Coder {
        Coder {
            encoding: true,
            enc: Some(ArithEnc::new()),
            dec: None,
            models: FxMap::default(),
            streams: [None, None, None, None],
            ctx_activate: 0,
            tables,
        }
    }
    fn new_decoding(data: Vec<u8>, tables: Rc<Tables>, legacy_ctx: bool) -> Coder {
        Coder {
            encoding: false,
            enc: None,
            dec: Some(ArithDec::new(data)),
            models: FxMap::default(),
            streams: [None, None, None, None],
            ctx_activate: if legacy_ctx { 1 } else { 0 },
            tables,
        }
    }

    fn sym(&mut self, key: u64, seed: &[i64], value: Option<usize>) -> usize {
        let model = self
            .models
            .entry(key)
            .or_insert_with(|| SeededModel::new(seed));
        if self.encoding {
            let value = value.unwrap();
            let lo = model.fenwick.prefix(value);
            let hi = lo + model.counts[value];
            let total = model.fenwick.total;
            self.enc
                .as_mut()
                .unwrap()
                .encode_range(lo, hi, total);
            model.update(value);
            value
        } else {
            let total = model.fenwick.total;
            let cum = self.dec.as_ref().unwrap().get_cum(total);
            let value = model.fenwick.find(cum);
            let lo = model.fenwick.prefix(value);
            let hi = lo + model.counts[value];
            self.dec.as_mut().unwrap().narrow(lo, hi, total);
            model.update(value);
            value
        }
    }

    fn sym_cost(&self, key: u64, seed: &[i64], value: usize) -> f64 {
        match self.models.get(&key) {
            None => {
                let total: i64 = seed.iter().sum();
                -(seed[value] as f64 / total as f64).log2()
            }
            Some(model) => {
                -(model.counts[value] as f64 / model.fenwick.total as f64).log2()
            }
        }
    }

    fn stream_mut(&mut self, name: usize, seed: &[i64]) -> &mut Stream {
        if self.streams[name].is_none() {
            self.streams[name] = Some(Stream {
                ctx: Contexts::new(),
                model: SeededModel::new(seed),
                tri: Contexts::new(),
            });
        }
        self.streams[name].as_mut().unwrap()
    }

    /// Index symbol with bigram follower context (prev_id) and
    /// optional trigram context (pair_id).  Trigram escapes
    /// (3x distinct) to bigram, bigram escapes (2x distinct)
    /// to unigram; both levels learn every occurrence offered.
    fn index(
        &mut self,
        name: usize,
        seed: &[i64],
        prev_id: Option<u64>,
        pair_id: Option<u128>,
        value: Option<usize>,
    ) -> usize {
        // Decide activity from used counts before this symbol.
        let ctx_activate = self.ctx_activate;
        let (active, tri_active) = {
            let st = self.stream_mut(name, seed);
            let active = prev_id
                .map_or(false, |p| st.ctx.used_count(p) >= ctx_activate);
            let tri_active = pair_id.map_or(false, |pair| {
                st.tri.used_count(pair) >= 1
                    && st.tri.models.get(&pair).map_or(false, |m| m.total > 0)
            });
            (active, tri_active)
        };
        let value = if self.encoding {
            let value = value.unwrap();
            let mut done = false;
            if tri_active {
                let pair = pair_id.unwrap();
                let (hit, total, esc) = {
                    let m = &self.streams[name].as_ref().unwrap().tri.models[&pair];
                    (
                        m.lookup(value as u32),
                        m.total,
                        (3 * m.order.len() as i64).max(1),
                    )
                };
                match hit {
                    Some((cum, cnt)) => {
                        self.enc
                            .as_mut()
                            .unwrap()
                            .encode_range(cum, cum + cnt, total + esc);
                        done = true;
                    }
                    None => {
                        self.enc
                            .as_mut()
                            .unwrap()
                            .encode_range(total, total + esc, total + esc);
                    }
                }
            }
            if !done {
                if active {
                    let prev = prev_id.unwrap();
                    let (hit, total, esc) = {
                        let st = self.streams[name].as_ref().unwrap();
                        match st.ctx.models.get(&prev) {
                            Some(m) => (
                                m.lookup(value as u32),
                                m.total,
                                (2 * m.order.len() as i64).max(1),
                            ),
                            None => (None, 0, 1),
                        }
                    };
                    match hit {
                        Some((cum, cnt)) => {
                            self.enc
                                .as_mut()
                                .unwrap()
                                .encode_range(cum, cum + cnt, total + esc);
                        }
                        None => {
                            self.enc
                                .as_mut()
                                .unwrap()
                                .encode_range(total, total + esc, total + esc);
                            self.index_global(name, Some(value));
                        }
                    }
                } else {
                    self.index_global(name, Some(value));
                }
            }
            value
        } else {
            let mut value: Option<usize> = None;
            if tri_active {
                let pair = pair_id.unwrap();
                let (total, esc) = {
                    let m = &self.streams[name].as_ref().unwrap().tri.models[&pair];
                    (m.total, (3 * m.order.len() as i64).max(1))
                };
                let cum = self.dec.as_ref().unwrap().get_cum(total + esc);
                let found = {
                    let m = &self.streams[name].as_ref().unwrap().tri.models[&pair];
                    let mut acc = 0i64;
                    let mut found = None;
                    for (i, &t) in m.order.iter().enumerate() {
                        if cum < acc + m.counts[i] {
                            found = Some((t as usize, acc, acc + m.counts[i]));
                            break;
                        }
                        acc += m.counts[i];
                    }
                    found
                };
                match found {
                    Some((v, lo, hi)) => {
                        self.dec.as_mut().unwrap().narrow(lo, hi, total + esc);
                        value = Some(v);
                    }
                    None => {
                        self.dec
                            .as_mut()
                            .unwrap()
                            .narrow(total, total + esc, total + esc);
                    }
                }
            }
            if value.is_none() {
                if active {
                    let prev = prev_id.unwrap();
                    let (total, esc, has_model) = {
                        let st = self.streams[name].as_ref().unwrap();
                        match st.ctx.models.get(&prev) {
                            Some(m) => (m.total, (2 * m.order.len() as i64).max(1), true),
                            None => (0, 1, false),
                        }
                    };
                    // Python ctx.get() creates an empty model;
                    // total 0, esc max(1, 2*0)=1: the escape
                    // range is the whole range.
                    let _ = has_model;
                    let cum = self.dec.as_ref().unwrap().get_cum(total + esc);
                    let found = {
                        let st = self.streams[name].as_ref().unwrap();
                        let mut found = None;
                        if let Some(m) = st.ctx.models.get(&prev) {
                            let mut acc = 0i64;
                            for (i, &t) in m.order.iter().enumerate() {
                                if cum < acc + m.counts[i] {
                                    found = Some((t as usize, acc, acc + m.counts[i]));
                                    break;
                                }
                                acc += m.counts[i];
                            }
                        }
                        found
                    };
                    match found {
                        Some((v, lo, hi)) => {
                            self.dec.as_mut().unwrap().narrow(lo, hi, total + esc);
                            value = Some(v);
                        }
                        None => {
                            self.dec
                                .as_mut()
                                .unwrap()
                                .narrow(total, total + esc, total + esc);
                            value = Some(self.index_global(name, None));
                        }
                    }
                } else {
                    value = Some(self.index_global(name, None));
                }
            }
            value.unwrap()
        };
        let st = self.streams[name].as_mut().unwrap();
        if active {
            st.ctx.learn(prev_id.unwrap(), value as u32);
        }
        if let Some(prev) = prev_id {
            st.ctx.served(prev);
        }
        if let Some(pair) = pair_id {
            st.tri.learn(pair, value as u32);
            st.tri.served(pair);
        }
        value
    }

    fn index_global(&mut self, name: usize, value: Option<usize>) -> usize {
        let st = self.streams[name].as_mut().unwrap();
        let model = &mut st.model;
        if self.encoding {
            let value = value.unwrap();
            let lo = model.fenwick.prefix(value);
            let hi = lo + model.counts[value];
            let total = model.fenwick.total;
            self.enc.as_mut().unwrap().encode_range(lo, hi, total);
            model.update(value);
            value
        } else {
            let total = model.fenwick.total;
            let cum = self.dec.as_ref().unwrap().get_cum(total);
            let value = model.fenwick.find(cum);
            let lo = model.fenwick.prefix(value);
            let hi = lo + model.counts[value];
            self.dec.as_mut().unwrap().narrow(lo, hi, total);
            model.update(value);
            value
        }
    }

    fn index_cost(
        &self,
        name: usize,
        seed: &[i64],
        prev_id: Option<u64>,
        pair_id: Option<u128>,
        value: usize,
    ) -> f64 {
        let st = match &self.streams[name] {
            None => {
                let total: i64 = seed.iter().sum();
                return -(seed[value] as f64 / total as f64).log2();
            }
            Some(st) => st,
        };
        let unigram =
            -(st.model.counts[value] as f64 / st.model.fenwick.total as f64).log2();
        let bigram = match prev_id {
            None => unigram,
            Some(prev) if st.ctx.used_count(prev) < self.ctx_activate => unigram,
            Some(prev) => match st.ctx.models.get(&prev) {
                None => {
                    // ctx.get() would create an empty model:
                    // escape is certain, then unigram.
                    unigram
                }
                Some(m) => {
                    let esc = (2 * m.order.len() as i64).max(1);
                    match m.pos.get(&(value as u32)) {
                        Some(&p) => {
                            -(m.counts[p as usize] as f64
                                / (m.total + esc) as f64)
                                .log2()
                        }
                        None => {
                            -(esc as f64 / (m.total + esc) as f64).log2() + unigram
                        }
                    }
                }
            },
        };
        let pair = match pair_id {
            None => return bigram,
            Some(pair) => pair,
        };
        if st.tri.used_count(pair) < 1 {
            return bigram;
        }
        match st.tri.models.get(&pair) {
            None => bigram,
            Some(m) => {
                if m.total == 0 {
                    return bigram;
                }
                let esc = (3 * m.order.len() as i64).max(1);
                match m.pos.get(&(value as u32)) {
                    Some(&p) => {
                        -(m.counts[p as usize] as f64 / (m.total + esc) as f64).log2()
                    }
                    None => -(esc as f64 / (m.total + esc) as f64).log2() + bigram,
                }
            }
        }
    }

    fn bytes_seq_encode(&mut self, data: &[u8]) {
        let mut ctx = TERM;
        for i in 0..=data.len() {
            let b = if i < data.len() {
                data[i] as usize
            } else {
                TERM
            };
            self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), Some(b));
            ctx = b;
        }
    }

    fn bytes_seq_decode(&mut self) -> Result<Vec<u8>, String> {
        let mut out = Vec::new();
        let mut ctx = TERM;
        loop {
            let b = self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), None);
            if b == TERM {
                return Ok(out);
            }
            out.push(b as u8);
            ctx = b;
            if out.len() > (1 << 28) {
                return Err("literal byte sequence too long".to_string());
            }
        }
    }

    fn bytes_cost(&self, data: &[u8], start_ctx: usize) -> f64 {
        let mut cost = 0.0;
        let mut ctx = start_ctx;
        for i in 0..=data.len() {
            let b = if i < data.len() {
                data[i] as usize
            } else {
                TERM
            };
            cost += self.sym_cost(mkey(K_BYTE, ctx as u64, 0), byte_prior(), b);
            ctx = b;
        }
        cost
    }

    fn suffix_cost(&self, suffix: &str, start_ctx: usize) -> f64 {
        let escape_id = self.tables.endings.len();
        let literal = self.sym_cost(
            mkey(K_ENDING, 0, 0),
            &self.tables.ending_seed,
            escape_id,
        ) + self.bytes_cost(&word_to_bytes(suffix), start_ctx);
        match self.tables.ending_id.get(suffix) {
            None => literal,
            Some(&eid) => {
                let table = self.sym_cost(
                    mkey(K_ENDING, 0, 0),
                    &self.tables.ending_seed,
                    eid as usize,
                );
                table.min(literal)
            }
        }
    }

    fn suffix_encode(&mut self, suffix: &str, start_ctx: usize) {
        let escape_id = self.tables.endings.len();
        let data = word_to_bytes(suffix);
        let tables = self.tables.clone();
        let seed = &tables.ending_seed;
        let literal_cost =
            self.sym_cost(mkey(K_ENDING, 0, 0), &seed, escape_id)
                + self.bytes_cost(&data, start_ctx);
        let eid = self.tables.ending_id.get(suffix).copied();
        let use_ending = match eid {
            Some(eid) => {
                self.sym_cost(mkey(K_ENDING, 0, 0), &seed, eid as usize)
                    <= literal_cost
            }
            None => false,
        };
        if use_ending {
            self.sym(mkey(K_ENDING, 0, 0), &seed, Some(eid.unwrap() as usize));
        } else {
            self.sym(mkey(K_ENDING, 0, 0), &seed, Some(escape_id));
            // bytes_seq with start_ctx (not TERM).
            let mut ctx = start_ctx;
            for i in 0..=data.len() {
                let b = if i < data.len() {
                    data[i] as usize
                } else {
                    TERM
                };
                self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), Some(b));
                ctx = b;
            }
        }
    }

    fn suffix_decode(&mut self, start_ctx: usize) -> Result<String, String> {
        let escape_id = self.tables.endings.len();
        let tables = self.tables.clone();
        let seed = &tables.ending_seed;
        let eid = self.sym(mkey(K_ENDING, 0, 0), &seed, None);
        if eid == escape_id {
            // bytes_seq with start_ctx.
            let mut out = Vec::new();
            let mut ctx = start_ctx;
            loop {
                let b = self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), None);
                if b == TERM {
                    break;
                }
                out.push(b as u8);
                ctx = b;
                if out.len() > (1 << 28) {
                    return Err("suffix byte sequence too long".to_string());
                }
            }
            Ok(bytes_to_word(&out))
        } else {
            Ok(self.tables.endings[eid].clone())
        }
    }
}

// ---------------- v19 MAIN-carrier planning (encoder only) ----------------

type WordId = u32;

#[derive(Clone)]
struct Cand {
    base: WordId,
    trim: usize,
    case: usize,
    suffix: String,
    l_val: usize,
}

struct Env<'a> {
    tables: &'a Tables,
    words: &'a [String],
    lower_chars: &'a [Vec<char>],
    counts: &'a [u64],
    reps: &'a [Option<Rep>],
}

fn is_exact(rep: &Option<Rep>) -> bool {
    matches!(rep, Some(r) if r.mode == M_EXACT)
}

/// Estimated per-occurrence bits of core/literal form.
fn repr_cost_bits(env: &Env, word: WordId, rep: &Option<Rep>) -> f64 {
    match rep {
        None => 4.0 + 3.2 * surrogate_byte_len(&env.words[word as usize]) as f64,
        Some(r) => {
            if r.mode == M_EXACT {
                4.0
            } else if env.tables.ending_id.contains_key(&r.suffix) {
                7.0 + 6.0
            } else {
                7.0 + 2.2 * (surrogate_byte_len(&r.suffix) + 1) as f64
            }
        }
    }
}

/// v18 MAIN selection, unchanged.
fn initial_main(env: &Env) -> Vec<WordId> {
    let mut order: Vec<WordId> = (0..env.words.len() as WordId).collect();
    // Counter.most_common: count descending, ties by first
    // occurrence (word id order).
    order.sort_by(|&a, &b| {
        env.counts[b as usize]
            .cmp(&env.counts[a as usize])
            .then(a.cmp(&b))
    });
    let mut main_words = Vec::new();
    for word in order {
        let c = env.counts[word as usize];
        if c < 2 {
            continue;
        }
        let rep = &env.reps[word as usize];
        if is_exact(rep) {
            continue;
        }
        let alt = repr_cost_bits(env, word, rep);
        let store = match rep {
            Some(r) => {
                if env.tables.ending_id.contains_key(&r.suffix) {
                    12.0 + 6.0
                } else {
                    12.0 + 2.2 * (surrogate_byte_len(&r.suffix) + 1) as f64
                }
            }
            None => 4.0 + 3.2 * surrogate_byte_len(&env.words[word as usize]) as f64,
        };
        if c as f64 * (alt - 5.0) - store > 0.0 {
            main_words.push(word);
        }
    }
    main_words
}

fn default_mode(env: &Env, word: WordId, main_set: &[bool]) -> u8 {
    if main_set[word as usize] {
        return M_MAIN;
    }
    match &env.reps[word as usize] {
        Some(r) if r.mode == M_EXACT => M_EXACT,
        Some(_) => M_PREFIX,
        None => M_LITERAL,
    }
}

// Calibrated bit-cost estimates (see pipeline22_v20.py
// _make_costs): p ~= (seed + usage/2) / (seed_total + total/2).
struct Costs {
    main_rank: Vec<i64>, // per word id, -1 if not MAIN
    n_main: usize,
    total_tokens: u64,
    mode_usage: [f64; 5],
    carrier_usage: Vec<f64>,
    total_carrier: f64,
    suffix_usage: FxMap<String, f64>,
    total_suffix: f64,
    escape_usage: f64,
    l_usage: [f64; 15],
    total_l: f64,
    trim_usage: [f64; 9],
    total_trim: f64,
    main_stream_usage: Vec<f64>,
    total_main_stream: f64,
    mp_stream_usage: Vec<f64>,
    total_mp_stream: f64,
    ref_usage: Vec<f64>,
    total_refs: f64,
    form_usage: [f64; 3],
    main_seed: Vec<i64>,
    main_seed_total: i64,
    ref_seed: Vec<i64>,
    ref_seed_total: i64,
    mode_seed: Vec<i64>,
    ending_seed_total: i64,
    byte_prior_total: i64,
    cache_mode: [Option<f64>; 5],
    cache_main_idx: Vec<Option<f64>>,
    cache_mp_idx: Vec<Option<f64>>,
    cache_ref_idx: Vec<Option<f64>>,
    cache_prefix_idx: Vec<Option<f64>>,
    cache_suffix: FxMap<String, f64>,
    cache_l: [Option<f64>; 15],
    cache_trim: [Option<f64>; 9],
    cache_form: [Option<f64>; 3],
}

fn make_costs(
    env: &Env,
    main_words: &[WordId],
    assignment: &[(u8, Option<Cand>)],
    entry_form: &[Option<(u8, Option<Cand>)>],
) -> Costs {
    let n_words = env.words.len();
    let mut main_rank = vec![-1i64; n_words];
    for (i, &w) in main_words.iter().enumerate() {
        main_rank[w as usize] = i as i64;
    }
    let mut mode_usage = [0f64; 5];
    let mut carrier_usage = vec![0f64; env.tables.core.len()];
    let mut suffix_usage: FxMap<String, f64> = FxMap::default();
    let mut l_usage = [0f64; 15];
    let mut trim_usage = [0f64; 9];
    let mut main_stream_usage = vec![0f64; n_words];
    let mut mp_stream_usage = vec![0f64; n_words];
    let mut ref_usage = vec![0f64; n_words];
    let mut form_usage = [0f64; 3];
    for word in 0..n_words {
        let c = env.counts[word] as f64;
        let (mode, cand) = &assignment[word];
        mode_usage[*mode as usize] += c;
        match *mode {
            M_PREFIX => {
                let rep = env.reps[word].as_ref().unwrap();
                carrier_usage[rep.idx] += c;
                *suffix_usage.entry(rep.suffix.clone()).or_insert(0.0) += c;
                l_usage[rep.l_val] += c;
            }
            M_MAIN => {
                main_stream_usage[word] += c;
            }
            M_MAINPREFIX => {
                let cand = cand.as_ref().unwrap();
                mp_stream_usage[cand.base as usize] += c;
                *suffix_usage.entry(cand.suffix.clone()).or_insert(0.0) += c;
                trim_usage[cand.trim] += c;
            }
            _ => {}
        }
    }
    for &word in main_words {
        let (form, cand) = entry_form[word as usize].as_ref().unwrap();
        form_usage[*form as usize] += 1.0;
        match *form {
            0 => {
                if let Some(rep) = &env.reps[word as usize] {
                    carrier_usage[rep.idx] += 1.0;
                    *suffix_usage.entry(rep.suffix.clone()).or_insert(0.0) += 1.0;
                    l_usage[rep.l_val] += 1.0;
                }
            }
            2 => {
                let cand = cand.as_ref().unwrap();
                ref_usage[cand.base as usize] += 1.0;
                *suffix_usage.entry(cand.suffix.clone()).or_insert(0.0) += 1.0;
                trim_usage[cand.trim] += 1.0;
                main_stream_usage[cand.base as usize] += 1.0;
            }
            _ => {}
        }
    }
    let total_tokens: u64 = env.counts.iter().sum();
    let total_carrier: f64 = carrier_usage.iter().sum();
    let total_suffix: f64 = suffix_usage.values().sum();
    let total_l: f64 = l_usage.iter().sum();
    let mut total_trim: f64 = trim_usage.iter().sum();
    let total_main_stream: f64 = main_stream_usage.iter().sum();
    let total_mp_stream: f64 = mp_stream_usage.iter().sum();
    let total_refs: f64 = ref_usage.iter().sum();
    let escape_usage: f64 = suffix_usage
        .iter()
        .filter(|(s, _)| !env.tables.ending_id.contains_key(*s))
        .map(|(_, &c)| c)
        .sum();
    // Prior pseudo-usage for symbols absent from the initial
    // plan (see Python comment in _make_costs).
    mode_usage[M_MAINPREFIX as usize] =
        mode_usage[M_MAINPREFIX as usize].max(0.004 * total_tokens as f64);
    form_usage[2] = form_usage[2].max(0.15 * main_words.len() as f64);
    let trim_prior_total = 0.005 * total_tokens as f64;
    for (t, share) in [0.49, 0.15, 0.25, 0.07, 0.02, 0.01, 0.005, 0.003, 0.002]
        .iter()
        .enumerate()
    {
        trim_usage[t] = trim_usage[t].max(share * trim_prior_total);
    }
    total_trim = total_trim.max(trim_prior_total);
    let main_seed = rank_seed(main_words.len().max(1), 30.0, 4.0);
    let ref_seed = ref_seed_counts(main_words.len());
    Costs {
        main_rank,
        n_main: main_words.len(),
        total_tokens,
        mode_usage,
        carrier_usage,
        total_carrier,
        suffix_usage,
        total_suffix,
        escape_usage,
        l_usage,
        total_l,
        trim_usage,
        total_trim,
        main_stream_usage,
        total_main_stream,
        mp_stream_usage,
        total_mp_stream,
        ref_usage,
        total_refs,
        form_usage,
        main_seed_total: main_seed.iter().sum(),
        main_seed,
        ref_seed_total: ref_seed.iter().sum(),
        ref_seed,
        mode_seed: mode_seed(false),
        ending_seed_total: env.tables.ending_seed.iter().sum(),
        byte_prior_total: byte_prior().iter().sum(),
        cache_mode: [None; 5],
        cache_main_idx: vec![None; n_words],
        cache_mp_idx: vec![None; n_words],
        cache_ref_idx: vec![None; n_words],
        cache_prefix_idx: vec![None; env.tables.core.len()],
        cache_suffix: FxMap::default(),
        cache_l: [None; 15],
        cache_trim: [None; 9],
        cache_form: [None; 3],
    }
}

impl Costs {
    fn bits(seed: i64, seed_total: i64, usage: f64, total: f64) -> f64 {
        -((seed as f64 + 0.5 * usage) / (seed_total as f64 + 0.5 * total)).log2()
    }

    fn mode_bits(&mut self, mode: u8) -> f64 {
        if let Some(v) = self.cache_mode[mode as usize] {
            return v;
        }
        let v = Self::bits(
            self.mode_seed[mode as usize],
            self.mode_seed.iter().sum(),
            self.mode_usage[mode as usize],
            self.total_tokens as f64,
        );
        self.cache_mode[mode as usize] = Some(v);
        v
    }

    fn rank_of(&self, base: WordId) -> usize {
        let r = self.main_rank[base as usize];
        if r < 0 {
            self.n_main
        } else {
            r as usize
        }
    }

    fn main_index_bits(&mut self, base: WordId) -> f64 {
        if let Some(v) = self.cache_main_idx[base as usize] {
            return v;
        }
        let rank = self.rank_of(base);
        let seed = if rank < self.main_seed.len() {
            self.main_seed[rank]
        } else {
            1
        };
        let v = Self::bits(
            seed,
            self.main_seed_total,
            self.main_stream_usage[base as usize],
            self.total_main_stream,
        );
        self.cache_main_idx[base as usize] = Some(v);
        v
    }

    fn mp_index_bits(&mut self, base: WordId) -> f64 {
        if let Some(v) = self.cache_mp_idx[base as usize] {
            return v;
        }
        let rank = self.rank_of(base);
        let seed = if rank < self.ref_seed.len() {
            self.ref_seed[rank]
        } else {
            1
        };
        let v = Self::bits(
            seed,
            self.ref_seed_total,
            self.mp_stream_usage[base as usize],
            self.total_mp_stream,
        );
        self.cache_mp_idx[base as usize] = Some(v);
        v
    }

    fn ref_index_bits(&mut self, base: WordId) -> f64 {
        if let Some(v) = self.cache_ref_idx[base as usize] {
            return v;
        }
        // Dictionary block comes first: only the seed and
        // earlier dictionary references have trained the model.
        let rank = self.rank_of(base);
        let seed = if rank < self.main_seed.len() {
            self.main_seed[rank]
        } else {
            1
        };
        let v = Self::bits(
            seed,
            self.main_seed_total,
            self.ref_usage[base as usize],
            self.total_refs,
        );
        self.cache_ref_idx[base as usize] = Some(v);
        v
    }

    fn prefix_index_bits(&mut self, env: &Env, idx: usize) -> f64 {
        if let Some(v) = self.cache_prefix_idx[idx] {
            return v;
        }
        let v = Self::bits(
            1,
            env.tables.core.len() as i64,
            self.carrier_usage[idx],
            self.total_carrier,
        );
        self.cache_prefix_idx[idx] = Some(v);
        v
    }

    fn byte_seq_bits(&self, data: &[u8]) -> f64 {
        let prior = byte_prior();
        let mut sum = 0.0;
        for i in 0..=data.len() {
            let b = if i < data.len() {
                data[i] as usize
            } else {
                TERM
            };
            sum += -(prior[b] as f64 / self.byte_prior_total as f64).log2();
        }
        0.82 * sum
    }

    fn suffix_bits(&mut self, env: &Env, suffix: &str) -> f64 {
        if let Some(&v) = self.cache_suffix.get(suffix) {
            return v;
        }
        let escape = Self::bits(
            *env.tables.ending_seed.last().unwrap(),
            self.ending_seed_total,
            self.escape_usage,
            self.total_suffix,
        ) + self.byte_seq_bits(&word_to_bytes(suffix));
        let v = match env.tables.ending_id.get(suffix) {
            None => escape,
            Some(&eid) => {
                let usage = self.suffix_usage.get(suffix).copied().unwrap_or(0.0);
                let table = Self::bits(
                    env.tables.ending_seed[eid as usize],
                    self.ending_seed_total,
                    usage,
                    self.total_suffix,
                );
                table.min(escape)
            }
        };
        self.cache_suffix.insert(suffix.to_string(), v);
        v
    }

    fn l_bits(&mut self, l_val: usize) -> f64 {
        if let Some(v) = self.cache_l[l_val] {
            return v;
        }
        let v = Self::bits(
            LPRE_SEED[l_val - 1],
            LPRE_SEED.iter().sum(),
            self.l_usage[l_val],
            self.total_l,
        );
        self.cache_l[l_val] = Some(v);
        v
    }

    fn trim_bits(&mut self, trim: usize) -> f64 {
        if let Some(v) = self.cache_trim[trim] {
            return v;
        }
        let v = Self::bits(
            TRIM_SEED[trim],
            TRIM_SEED.iter().sum(),
            self.trim_usage[trim],
            self.total_trim,
        );
        self.cache_trim[trim] = Some(v);
        v
    }

    fn mainform_bits(&mut self, form: u8) -> f64 {
        if let Some(v) = self.cache_form[form as usize] {
            return v;
        }
        let v = Self::bits(
            MAINFORM_SEED[form as usize],
            MAINFORM_SEED.iter().sum(),
            self.form_usage[form as usize],
            self.n_main as f64,
        );
        self.cache_form[form as usize] = Some(v);
        v
    }

    fn token_bits(
        &mut self,
        env: &Env,
        word: WordId,
        mode: u8,
        cand: Option<&Cand>,
    ) -> f64 {
        // pcase: lower / cap / caps; mpcase: stored/lower/cap/caps
        const PCASE: [f64; 3] = [0.35, 1.3, 3.5];
        const MPCASE: [f64; 4] = [0.3, 4.0, 2.1, 4.5];
        match mode {
            M_EXACT => self.mode_bits(mode) + 8.0,
            M_PREFIX => {
                let rep = env.reps[word as usize].as_ref().unwrap().clone();
                self.mode_bits(mode)
                    + self.prefix_index_bits(env, rep.idx)
                    + self.l_bits(rep.l_val)
                    + PCASE[rep.case as usize]
                    + self.suffix_bits(env, &rep.suffix)
            }
            M_LITERAL => {
                self.mode_bits(mode)
                    + self.byte_seq_bits(&word_to_bytes(&env.words[word as usize]))
            }
            M_MAIN => self.mode_bits(mode) + self.main_index_bits(word),
            _ => {
                let cand = cand.unwrap().clone();
                self.mode_bits(mode)
                    + self.mp_index_bits(cand.base)
                    + self.trim_bits(cand.trim)
                    + MPCASE[cand.case]
                    + self.suffix_bits(env, &cand.suffix)
            }
        }
    }

    fn store_bits(
        &mut self,
        env: &Env,
        word: WordId,
        form: u8,
        cand: Option<&Cand>,
    ) -> f64 {
        const PCASE: [f64; 3] = [0.35, 1.3, 3.5];
        const MPCASE: [f64; 4] = [0.3, 4.0, 2.1, 4.5];
        match form {
            0 => {
                let rep = env.reps[word as usize].as_ref().unwrap().clone();
                self.mainform_bits(0)
                    + 0.05
                    + self.prefix_index_bits(env, rep.idx)
                    + self.l_bits(rep.l_val)
                    + PCASE[rep.case as usize]
                    + self.suffix_bits(env, &rep.suffix)
            }
            1 => {
                self.mainform_bits(1)
                    + self.byte_seq_bits(&word_to_bytes(&env.words[word as usize]))
            }
            _ => {
                let cand = cand.unwrap().clone();
                self.mainform_bits(2)
                    + self.ref_index_bits(cand.base)
                    + self.trim_bits(cand.trim)
                    + MPCASE[cand.case]
                    + self.suffix_bits(env, &cand.suffix)
            }
        }
    }
}

fn bases_by3(env: &Env, base_words: &[WordId]) -> FxMap<String, Vec<WordId>> {
    let mut by3: FxMap<String, Vec<WordId>> = FxMap::default();
    for &base in base_words {
        let word = &env.words[base as usize];
        if is_digit_word(word) || char_len(word) < 3 {
            continue;
        }
        let key: String = env.lower_chars[base as usize][..3].iter().collect();
        by3.entry(key).or_default().push(base);
    }
    by3
}

/// Best carrier candidates for a form, cheapest first.
/// kind 0 prices a MAINPREFIX token, kind 1 dictionary
/// storage as a main-reference (base must precede the entry
/// when earlier_than is given).
fn candidates(
    env: &Env,
    costs: &mut Costs,
    word: WordId,
    by3: &FxMap<String, Vec<WordId>>,
    kind: u8,
    earlier_than: Option<usize>,
    topk: usize,
) -> Vec<(f64, Cand)> {
    if is_digit_word(&env.words[word as usize]) {
        return Vec::new();
    }
    let wl = &env.lower_chars[word as usize];
    if wl.len() < 3 {
        return Vec::new();
    }
    let key: String = wl[..3].iter().collect();
    let bases = match by3.get(&key) {
        Some(b) => b,
        None => return Vec::new(),
    };
    let mut out: Vec<(f64, Cand)> = Vec::new();
    for &base in bases {
        if base == word {
            continue;
        }
        if let Some(limit) = earlier_than {
            let rank = costs.main_rank[base as usize];
            let rank = if rank < 0 { 1usize << 30 } else { rank as usize };
            if rank >= limit {
                continue;
            }
        }
        let bl = &env.lower_chars[base as usize];
        let maxl = bl.len().min(wl.len());
        let mut lcp = 0;
        while lcp < maxl && bl[lcp] == wl[lcp] {
            lcp += 1;
        }
        if lcp < 3 {
            continue;
        }
        let lo = 2usize.max(lcp.saturating_sub(3));
        let mut l_val = lcp;
        while l_val > lo {
            let trim = bl.len() - l_val;
            if trim <= 8 {
                let suffix: String = wl[l_val..].iter().collect();
                let mut case = None;
                for cand_case in [MPC_STORED, MPC_LOWER, MPC_CAP, MPC_CAPS] {
                    if apply_mp_case(
                        &env.words[base as usize],
                        l_val,
                        &suffix,
                        cand_case,
                    ) == env.words[word as usize]
                    {
                        case = Some(cand_case);
                        break;
                    }
                }
                if let Some(case) = case {
                    let cand = Cand {
                        base,
                        trim,
                        case,
                        suffix,
                        l_val,
                    };
                    let cost = if kind == 0 {
                        costs.token_bits(env, word, M_MAINPREFIX, Some(&cand))
                    } else {
                        costs.store_bits(env, word, 2, Some(&cand))
                    };
                    out.push((cost, cand));
                }
            }
            l_val -= 1;
        }
    }
    // Python sort is stable: ties keep generation order.
    out.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    let mut deduped: Vec<(f64, Cand)> = Vec::new();
    for item in out {
        if deduped.iter().any(|(_, c)| c.base == item.1.base) {
            continue;
        }
        deduped.push(item);
        if deduped.len() >= topk {
            break;
        }
    }
    deduped
}

#[derive(Default, Clone)]
struct PlanStats {
    reorder_moves: usize,
    mp_forms: usize,
    mp_tokens: u64,
    main_dropped: usize,
    ref_entries: usize,
    main_entries: usize,
    main_initial: usize,
    per_token_switches: usize,
    copies: usize,        // DZ21P only
    copied_tokens: usize, // DZ21P only
    copied_bytes: usize,  // DZ21P only
}

struct Planner<'a> {
    env: &'a Env<'a>,
    costs: Costs,
    by3: FxMap<String, Vec<WordId>>,
    cand_cache: FxMap<(WordId, u8, i64), Vec<(f64, Cand)>>,
    main_set: Vec<bool>,
}

impl<'a> Planner<'a> {
    fn cands(
        &mut self,
        word: WordId,
        kind: u8,
        earlier_than: Option<usize>,
    ) -> Vec<(f64, Cand)> {
        let key = (
            word,
            kind,
            earlier_than.map(|v| v as i64).unwrap_or(-1),
        );
        if let Some(v) = self.cand_cache.get(&key) {
            return v.clone();
        }
        let v = candidates(
            self.env,
            &mut self.costs,
            word,
            &self.by3,
            kind,
            earlier_than,
            3,
        );
        self.cand_cache.insert(key, v.clone());
        v
    }

    fn default_total(&mut self, word: WordId) -> (f64, u8) {
        let mut mode = default_mode(self.env, word, &self.main_set);
        if mode == M_MAIN {
            mode = if self.env.reps[word as usize].is_some() {
                M_PREFIX
            } else {
                M_LITERAL
            };
        }
        (
            self.env.counts[word as usize] as f64
                * self.costs.token_bits(self.env, word, mode, None),
            mode,
        )
    }

    fn fallback_action(
        &mut self,
        word: WordId,
        banned: &[bool],
        extra_banned: Option<WordId>,
    ) -> (f64, (u8, Option<Cand>)) {
        let c = self.env.counts[word as usize] as f64;
        let (fb_total, fb_mode) = self.default_total(word);
        let mut best = (fb_total, (fb_mode, None));
        for (cost, cand) in self.cands(word, 0, None) {
            if !banned[cand.base as usize] && Some(cand.base) != extra_banned {
                if c * cost < best.0 {
                    best = (c * cost, (M_MAINPREFIX, Some(cand)));
                }
                break;
            }
        }
        best
    }
}

fn plan_once(
    env: &Env,
    main0: &[WordId],
    costs: Costs,
) -> (
    Vec<WordId>,
    Vec<(u8, Option<Cand>)>,
    Vec<Option<(u8, Option<Cand>)>>,
    PlanStats,
) {
    let n_words = env.words.len();
    let mut main_set = vec![false; n_words];
    let mut main_rank0 = vec![-1i64; n_words];
    for (i, &w) in main0.iter().enumerate() {
        main_set[w as usize] = true;
        main_rank0[w as usize] = i as i64;
    }
    let mut planner = Planner {
        env,
        costs,
        by3: bases_by3(env, main0),
        cand_cache: FxMap::default(),
        main_set: main_set.clone(),
    };
    let mut assignment: Vec<(u8, Option<Cand>)> = (0..n_words)
        .map(|w| (default_mode(env, w as WordId, &main_set), None))
        .collect();
    let mut entry_form: Vec<Option<(u8, Option<Cand>)>> = vec![None; n_words];
    for &w in main0 {
        entry_form[w as usize] = Some((
            if env.reps[w as usize].is_some() { 0 } else { 1 },
            None,
        ));
    }

    // 1. Non-MAIN forms -> MAINPREFIX.
    for word in 0..n_words as WordId {
        if main_set[word as usize] || is_exact(&env.reps[word as usize]) {
            continue;
        }
        let cs = planner.cands(word, 0, None);
        if cs.is_empty() {
            continue;
        }
        let (cur_total, _) = planner.default_total(word);
        let c = env.counts[word as usize] as f64;
        if cur_total - c * cs[0].0 > 0.0 {
            assignment[word as usize] = (M_MAINPREFIX, Some(cs[0].1.clone()));
        }
    }

    // 2. MAIN forms: best storage and best alternative to
    //    staying in the dictionary (drop only to MAINPREFIX).
    let mut stay = vec![0f64; n_words];
    let mut alt: Vec<(f64, (u8, Option<Cand>))> =
        vec![(f64::INFINITY, (M_MAIN, None)); n_words];
    for &word in main0 {
        let c = env.counts[word as usize] as f64;
        let default_form = entry_form[word as usize].as_ref().unwrap().0;
        let mut best_store = planner.costs.store_bits(env, word, default_form, None);
        let cs = planner.cands(
            word,
            1,
            Some(main_rank0[word as usize] as usize),
        );
        if !cs.is_empty() && cs[0].0 < best_store {
            best_store = cs[0].0;
            entry_form[word as usize] = Some((2, Some(cs[0].1.clone())));
        }
        stay[word as usize] = best_store
            + c * planner.costs.token_bits(env, word, M_MAIN, None);
        let cs = planner.cands(word, 0, None);
        if !cs.is_empty() {
            alt[word as usize] = (c * cs[0].0, (M_MAINPREFIX, Some(cs[0].1.clone())));
        }
    }

    // Dependents of each base: forms whose current plan uses
    // it.  (kind 0 = mp token, 1 = ref storage)
    let mut dependents: Vec<Vec<(WordId, f64, u8)>> = vec![Vec::new(); n_words];
    for word in 0..n_words as WordId {
        let (mode, cand) = &assignment[word as usize];
        if *mode == M_MAINPREFIX && !main_set[word as usize] {
            let cand = cand.clone().unwrap();
            let c = env.counts[word as usize] as f64;
            let (mut fb_total, _) = planner.default_total(word);
            let cs = planner.cands(word, 0, None);
            for (cost, cand2) in &cs {
                if cand2.base != cand.base {
                    fb_total = fb_total.min(c * cost);
                    break;
                }
            }
            let loss = fb_total - c * cs[0].0;
            if loss > 0.0 {
                dependents[cand.base as usize].push((word, loss, 0));
            }
        }
    }
    for &word in main0 {
        let (form, cand) = entry_form[word as usize].clone().unwrap();
        if form == 2 {
            let cand = cand.unwrap();
            let default_form = if env.reps[word as usize].is_some() {
                0
            } else {
                1
            };
            let loss = planner.costs.store_bits(env, word, default_form, None)
                - planner.costs.store_bits(env, word, 2, Some(&cand));
            if loss > 0.0 {
                dependents[cand.base as usize].push((word, loss, 1));
            }
        }
    }

    // 3. Greedy drops, charging dependent fallback loss.
    let mut dropped = vec![false; n_words];
    let mut dropped_order: Vec<WordId> = Vec::new();
    let mut drop_order: Vec<WordId> = main0
        .iter()
        .copied()
        .filter(|&w| stay[w as usize] - alt[w as usize].0 > 0.0)
        .collect();
    // Stable sort by saving descending (Python sorted with
    // key=-(stay-alt) over main0 order).
    drop_order.sort_by(|&a, &b| {
        let sa = stay[a as usize] - alt[a as usize].0;
        let sb = stay[b as usize] - alt[b as usize].0;
        sb.partial_cmp(&sa).unwrap()
    });
    for word in drop_order {
        let (mut alt_total, mut alt_action) = alt[word as usize].clone();
        if alt_action.0 == M_MAINPREFIX
            && dropped[alt_action.1.as_ref().unwrap().base as usize]
        {
            let (t, a) = planner.fallback_action(word, &dropped, Some(word));
            alt_total = t;
            alt_action = a;
        }
        let mut stay_total = stay[word as usize];
        let (form, cand) = entry_form[word as usize].clone().unwrap();
        if form == 2 && dropped[cand.as_ref().unwrap().base as usize] {
            let cand = cand.unwrap();
            let default_form = if env.reps[word as usize].is_some() {
                0
            } else {
                1
            };
            stay_total += planner.costs.store_bits(env, word, default_form, None)
                - planner.costs.store_bits(env, word, 2, Some(&cand));
        }
        let mut deps: Vec<(WordId, f64, u8)> = Vec::new();
        let mut dep_loss = 0.0;
        for &(dep_word, loss, kind) in &dependents[word as usize] {
            if dep_word == word {
                continue;
            }
            if kind == 1 && dropped[dep_word as usize] {
                continue;
            }
            deps.push((dep_word, loss, kind));
            dep_loss += loss;
        }
        // Dropped forms now riding on this base as MAINPREFIX.
        for &dep_word in &dropped_order {
            let (mode, cand) = assignment[dep_word as usize].clone();
            if mode == M_MAINPREFIX && cand.as_ref().unwrap().base == word {
                let cand = cand.unwrap();
                let (fb_total, _) =
                    planner.fallback_action(dep_word, &dropped, Some(word));
                let loss = fb_total
                    - env.counts[dep_word as usize] as f64
                        * planner.costs.token_bits(
                            env,
                            dep_word,
                            mode,
                            Some(&cand),
                        );
                if loss > 0.0 {
                    deps.push((dep_word, loss, 0));
                    dep_loss += loss;
                }
            }
        }
        if stay_total - alt_total - dep_loss > 0.0 {
            dropped[word as usize] = true;
            dropped_order.push(word);
            assignment[word as usize] = alt_action;
            for (dep_word, _, kind) in deps {
                if kind == 1 {
                    entry_form[dep_word as usize] = Some((
                        if env.reps[dep_word as usize].is_some() {
                            0
                        } else {
                            1
                        },
                        None,
                    ));
                } else {
                    let (_, action) =
                        planner.fallback_action(dep_word, &dropped, None);
                    assignment[dep_word as usize] = action;
                }
            }
        }
    }
    let mut main_words: Vec<WordId> = main0
        .iter()
        .copied()
        .filter(|w| !dropped[*w as usize])
        .collect();
    // Repair: no assignment/entry may reference a dropped base.
    let mut main_final = vec![false; n_words];
    let mut final_rank = vec![-1i64; n_words];
    for (i, &w) in main_words.iter().enumerate() {
        main_final[w as usize] = true;
        final_rank[w as usize] = i as i64;
    }
    for word in 0..n_words as WordId {
        let (mode, cand) = assignment[word as usize].clone();
        if mode == M_MAINPREFIX && !main_final[cand.as_ref().unwrap().base as usize] {
            let (_, action) = planner.fallback_action(word, &dropped, None);
            assignment[word as usize] = action;
        }
    }
    for &word in &main_words {
        let (form, cand) = entry_form[word as usize].clone().unwrap();
        if form == 2 {
            let base = cand.as_ref().unwrap().base;
            if !main_final[base as usize]
                || final_rank[base as usize] >= final_rank[word as usize]
            {
                entry_form[word as usize] = Some((
                    if env.reps[word as usize].is_some() {
                        0
                    } else {
                        1
                    },
                    None,
                ));
            }
        }
    }

    // Move a later base to just before a variant entry when
    // main-reference storage then nets a saving > 4 bits.
    let mut reorder_moves = 0usize;
    loop {
        let mut rank = vec![-1i64; n_words];
        for (i, &w) in main_words.iter().enumerate() {
            rank[w as usize] = i as i64;
        }
        let mut best: Option<(f64, WordId, Cand, f64)> = None;
        for &word in &main_words {
            let (form, cand) = entry_form[word as usize].clone().unwrap();
            let cur_store =
                planner.costs.store_bits(env, word, form, cand.as_ref());
            for (cost, cand2) in planner.cands(word, 1, None) {
                let base = cand2.base;
                if rank[base as usize] < 0
                    || rank[base as usize] < rank[word as usize]
                {
                    continue;
                }
                let saving = cur_store - cost;
                if saving <= 4.0 {
                    continue;
                }
                let mut loss = 0.0;
                let (bform, bcand) = entry_form[base as usize].clone().unwrap();
                if bform == 2
                    && rank[bcand.as_ref().unwrap().base as usize]
                        >= rank[word as usize]
                {
                    let bcand = bcand.unwrap();
                    let default_form = if env.reps[base as usize].is_some() {
                        0
                    } else {
                        1
                    };
                    loss = planner.costs.store_bits(env, base, default_form, None)
                        - planner.costs.store_bits(env, base, 2, Some(&bcand));
                }
                let net = saving - loss;
                if best.as_ref().map_or(true, |(b, _, _, _)| net > *b) {
                    best = Some((net, word, cand2, loss));
                }
                break;
            }
        }
        let (net, word, cand2, _loss) = match best {
            Some(b) if b.0 > 4.0 => b,
            _ => break,
        };
        let _ = net;
        let base = cand2.base;
        let mut rank = vec![-1i64; n_words];
        for (i, &w) in main_words.iter().enumerate() {
            rank[w as usize] = i as i64;
        }
        let (bform, bcand) = entry_form[base as usize].clone().unwrap();
        if bform == 2
            && rank[bcand.as_ref().unwrap().base as usize] >= rank[word as usize]
        {
            entry_form[base as usize] = Some((
                if env.reps[base as usize].is_some() {
                    0
                } else {
                    1
                },
                None,
            ));
        }
        main_words.retain(|&w| w != base);
        let pos = main_words.iter().position(|&w| w == word).unwrap();
        main_words.insert(pos, base);
        entry_form[word as usize] = Some((2, Some(cand2)));
        reorder_moves += 1;
        if reorder_moves > 2000 {
            break;
        }
    }

    let stats = PlanStats {
        reorder_moves,
        mp_forms: assignment.iter().filter(|(m, _)| *m == M_MAINPREFIX).count(),
        mp_tokens: assignment
            .iter()
            .enumerate()
            .filter(|(_, (m, _))| *m == M_MAINPREFIX)
            .map(|(w, _)| env.counts[w])
            .sum(),
        main_dropped: dropped_order.len(),
        ref_entries: main_words
            .iter()
            .filter(|&&w| entry_form[w as usize].as_ref().unwrap().0 == 2)
            .count(),
        ..Default::default()
    };
    // Entry forms only for surviving MAIN words matter.
    let mut entry_out: Vec<Option<(u8, Option<Cand>)>> = vec![None; n_words];
    for &w in &main_words {
        entry_out[w as usize] = entry_form[w as usize].clone();
    }
    (main_words, assignment, entry_out, stats)
}

fn plan(
    env: &Env,
) -> (
    Vec<WordId>,
    Vec<(u8, Option<Cand>)>,
    Vec<Option<(u8, Option<Cand>)>>,
    PlanStats,
    Vec<Option<Cand>>,
) {
    let main0 = initial_main(env);
    let n_words = env.words.len();
    let mut main_set = vec![false; n_words];
    for &w in &main0 {
        main_set[w as usize] = true;
    }
    let assignment0: Vec<(u8, Option<Cand>)> = (0..n_words)
        .map(|w| (default_mode(env, w as WordId, &main_set), None))
        .collect();
    let mut entry0: Vec<Option<(u8, Option<Cand>)>> = vec![None; n_words];
    for &w in &main0 {
        entry0[w as usize] = Some((
            if env.reps[w as usize].is_some() { 0 } else { 1 },
            None,
        ));
    }
    let mut costs = make_costs(env, &main0, &assignment0, &entry0);
    let mut main_words = main0.clone();
    let mut assignment = assignment0;
    let mut entry_form = entry0;
    let mut stats = PlanStats::default();
    for _ in 0..3 {
        let (mw, asg, ef, st) = plan_once(env, &main0, costs);
        main_words = mw;
        assignment = asg;
        entry_form = ef;
        stats = st;
        costs = make_costs(env, &main_words, &assignment, &entry_form);
    }
    stats.main_entries = main_words.len();
    stats.main_initial = main0.len();
    // Per-token MAINPREFIX candidates against the final
    // dictionary, priced with the final costs.
    let by3 = bases_by3(env, &main_words);
    let mut cand_map: Vec<Option<Cand>> = vec![None; n_words];
    for word in 0..n_words as WordId {
        if is_exact(&env.reps[word as usize]) {
            continue;
        }
        let cs = candidates(env, &mut costs, word, &by3, 0, None, 3);
        if !cs.is_empty() {
            cand_map[word as usize] = Some(cs[0].1.clone());
        }
    }
    (main_words, assignment, entry_form, stats, cand_map)
}

// ---------------- encode ----------------

struct Tokenized {
    items: Vec<(u32, WordId)>, // (separator id, word id)
    trailing_sep: u32,
    words: Vec<String>,
    counts: Vec<u64>,
    seps: Vec<Vec<u8>>, // distinct, first-occurrence order
    sep_counts: Vec<u64>,
}

/// Tokenize as WORD_RE = [^\W\d_]+|\d+ over the
/// surrogateescape-decoded text.  Invalid UTF-8 bytes and
/// non-word characters accumulate into separator byte strings
/// (separator identity is its raw bytes, as in Python).
fn tokenize(raw: &[u8]) -> Tokenized {
    let mut words: Vec<String> = Vec::new();
    let mut word_id: FxMap<String, WordId> = FxMap::default();
    let mut counts: Vec<u64> = Vec::new();
    let mut seps: Vec<Vec<u8>> = Vec::new();
    let mut sep_id: FxMap<Vec<u8>, u32> = FxMap::default();
    let mut sep_counts: Vec<u64> = Vec::new();
    let mut items: Vec<(u32, WordId)> = Vec::new();
    let mut pending: Vec<u8> = Vec::new();

    fn intern_sep(
        sep: &[u8],
        seps: &mut Vec<Vec<u8>>,
        sep_id: &mut FxMap<Vec<u8>, u32>,
        sep_counts: &mut Vec<u64>,
    ) -> u32 {
        if let Some(&id) = sep_id.get(sep) {
            sep_counts[id as usize] += 1;
            return id;
        }
        let id = seps.len() as u32;
        seps.push(sep.to_vec());
        sep_id.insert(sep.to_vec(), id);
        sep_counts.push(1);
        id
    }

    let mut i = 0usize;
    while i < raw.len() {
        match decode_utf8_char(&raw[i..]) {
            Some((c, len)) => {
                let class = if is_word_letter(c) {
                    1
                } else if is_decimal(c) {
                    2
                } else {
                    0
                };
                if class == 0 {
                    pending.extend_from_slice(&raw[i..i + len]);
                    i += len;
                } else {
                    let start = i;
                    i += len;
                    while i < raw.len() {
                        match decode_utf8_char(&raw[i..]) {
                            Some((c2, len2)) => {
                                let class2 = if is_word_letter(c2) {
                                    1
                                } else if is_decimal(c2) {
                                    2
                                } else {
                                    0
                                };
                                if class2 != class {
                                    break;
                                }
                                i += len2;
                            }
                            None => break,
                        }
                    }
                    let word = std::str::from_utf8(&raw[start..i])
                        .unwrap()
                        .to_string();
                    let wid = match word_id.get(&word) {
                        Some(&id) => {
                            counts[id as usize] += 1;
                            id
                        }
                        None => {
                            let id = words.len() as WordId;
                            word_id.insert(word.clone(), id);
                            words.push(word);
                            counts.push(1);
                            id
                        }
                    };
                    let sid = intern_sep(
                        &pending,
                        &mut seps,
                        &mut sep_id,
                        &mut sep_counts,
                    );
                    pending.clear();
                    items.push((sid, wid));
                }
            }
            None => {
                pending.push(raw[i]);
                i += 1;
            }
        }
    }
    let trailing_sep = intern_sep(&pending, &mut seps, &mut sep_id, &mut sep_counts);
    Tokenized {
        items,
        trailing_sep,
        words,
        counts,
        seps,
        sep_counts,
    }
}

struct Seeds {
    exact: Vec<i64>,
    prefix: Vec<i64>,
    main: Vec<i64>,
    ref_: Vec<i64>,
    sep: Vec<i64>,
    mode: Vec<i64>,
}

fn make_seeds(
    tables: &Tables,
    n_main: usize,
    n_seps: usize,
    legacy: bool,
    legacy_ctx: bool,
) -> Seeds {
    Seeds {
        exact: vec![1; tables.core.len()],
        prefix: vec![1; tables.core.len()],
        main: rank_seed(n_main.max(1), 30.0, 4.0),
        ref_: ref_seed_counts(n_main),
        sep: sep_seed_counts(n_seps, legacy_ctx),
        mode: if legacy_ctx {
            mode_seed(legacy)
        } else {
            scaled(&mode_seed(false), 4.0) // mode_seed_div
        },
    }
}

/// (bigram key, trigram pair key) for an index stream.
fn index_keys(
    prev_id: Option<u64>,
    prevprev_id: Option<u64>,
    scls: usize,
    prev_frequent: bool,
    legacy_ctx: bool,
) -> (Option<u64>, Option<u128>) {
    let prev = match prev_id {
        None => return (None, None),
        Some(p) => p,
    };
    if legacy_ctx {
        return (Some(prev), None);
    }
    // v20: bigram keyed by (previous word, separator class);
    // trigram pair when the previous word is frequent by rank.
    let bigram = (prev << 3) | scls as u64;
    let pair = match prevprev_id {
        Some(pp) if prev_frequent => {
            Some(((pp as u128) << 64) | ((prev as u128) << 3) | scls as u128)
        }
        _ => None,
    };
    (Some(bigram), pair)
}

fn small_key(tag: u64, scls: usize, prev_coarse: usize, legacy_ctx: bool) -> u64 {
    if legacy_ctx {
        mkey(tag, scls as u64, 0)
    } else {
        mkey(tag, scls as u64, prev_coarse as u64)
    }
}

fn encode_with_tables(raw: &[u8], tables: Rc<Tables>) -> (Vec<u8>, PlanStats) {
    let tok = tokenize(raw);
    let n = tok.items.len();
    let lower: Vec<String> = tok.words.iter().map(|w| w.to_lowercase()).collect();
    let lower_chars: Vec<Vec<char>> =
        lower.iter().map(|w| w.chars().collect()).collect();
    let reps: Vec<Option<Rep>> = tok
        .words
        .iter()
        .zip(lower.iter())
        .map(|(w, l)| core_repr(&tables, w, l))
        .collect();
    // Previous-word identity = lowercase form, interned.
    let mut lower_intern: FxMap<String, u64> = FxMap::default();
    let lower_id: Vec<u64> = lower
        .iter()
        .map(|l| {
            let next = lower_intern.len() as u64;
            *lower_intern.entry(l.clone()).or_insert(next)
        })
        .collect();

    let env = Env {
        tables: &tables,
        words: &tok.words,
        lower_chars: &lower_chars,
        counts: &tok.counts,
        reps: &reps,
    };
    let (main_words, assignment, entry_form, mut stats, cand_map) = plan(&env);
    let mut main_index = vec![-1i64; tok.words.len()];
    for (i, &w) in main_words.iter().enumerate() {
        main_index[w as usize] = i as i64;
    }

    // Separator list, frequency order (ties: first occurrence,
    // trailing separator inserted last as in Python).
    let mut sep_order: Vec<u32> = (0..tok.seps.len() as u32).collect();
    sep_order.sort_by(|&a, &b| {
        tok.sep_counts[b as usize]
            .cmp(&tok.sep_counts[a as usize])
            .then(a.cmp(&b))
    });
    let mut sep_rank = vec![0usize; tok.seps.len()];
    for (rank, &sid) in sep_order.iter().enumerate() {
        sep_rank[sid as usize] = rank;
    }

    let mut header = b"DZ20D".to_vec();
    varint(n, &mut header);
    varint(main_words.len(), &mut header);
    varint(sep_order.len(), &mut header);
    for &sid in &sep_order {
        let s = &tok.seps[sid as usize];
        varint(s.len(), &mut header);
        header.extend_from_slice(s);
    }

    let seeds = make_seeds(&tables, main_words.len(), sep_order.len(), false, false);
    let mut coder = Coder::new_encoding(tables.clone());

    // MAIN dictionary block at head of stream.
    for &word in &main_words {
        let (form, cand) = entry_form[word as usize].clone().unwrap();
        match form {
            2 => {
                let cand = cand.unwrap();
                let base = &tok.words[cand.base as usize];
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(2));
                coder.index(
                    ST_MAIN,
                    &seeds.main,
                    None,
                    None,
                    Some(main_index[cand.base as usize] as usize),
                );
                coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, Some(cand.trim));
                coder.sym(
                    small_key(K_MPCASE, SC_OTHER, 0, false),
                    &MPCASE_SEED[SC_OTHER],
                    Some(cand.case),
                );
                let start_ctx = first_byte_of_char_at(base, cand.l_val - 1);
                coder.suffix_encode(&cand.suffix, start_ctx);
            }
            0 => {
                let rep = reps[word as usize].as_ref().unwrap().clone();
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(0));
                coder.sym(
                    mkey(K_MAINMODE, 0, 0),
                    &[2, 2],
                    Some(rep.mode as usize),
                );
                coder.index(ST_PREFIX, &seeds.prefix, None, None, Some(rep.idx));
                coder.sym(
                    small_key(K_LPRE, SC_OTHER, 0, false),
                    &LPRE_SEED,
                    Some(rep.l_val - 1),
                );
                coder.sym(
                    small_key(K_PCASE, SC_OTHER, 0, false),
                    &PCASE_SEED[SC_OTHER],
                    Some(rep.case as usize),
                );
                let start_ctx = if rep.l_val > 0 {
                    first_byte_of_char_at(&tables.core[rep.idx], rep.l_val - 1)
                } else {
                    TERM
                };
                coder.suffix_encode(&rep.suffix, start_ctx);
            }
            _ => {
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(1));
                coder.bytes_seq_encode(&word_to_bytes(&tok.words[word as usize]));
            }
        }
    }

    let mut prev_id: Option<u64> = None;
    let mut prevprev_id: Option<u64> = None;
    let mut prev_class = 0usize;
    let mut prev_coarse = 0usize;
    let mut prev_rank_frequent = false;
    let mut prev_top_frequent = false;

    for (i, &(sep_sid, word)) in tok.items.iter().enumerate() {
        coder.sym(
            mkey(K_SEP, prev_class as u64, 0),
            &seeds.sep,
            Some(sep_rank[sep_sid as usize]),
        );
        let sep_bytes = &tok.seps[sep_sid as usize];
        let scls = sep_class(sep_bytes, i == 0);
        let old_prev_id = prev_id;
        let pfreq = prev_rank_frequent;
        let mode_key = if prev_top_frequent {
            mkey(K_MODE_PREV, prev_id.unwrap_or(0), 0)
        } else {
            mkey(K_MODE_CLASS, prev_class as u64, 0)
        };
        let rep = &reps[word as usize];
        let (mut mode, mut cand) = assignment[word as usize].clone();

        // Per-occurrence MAINPREFIX switch by exact model cost
        // (margin 1 bit).
        if let Some(mp_cand) = &cand_map[word as usize] {
            if [M_PREFIX, M_LITERAL, M_MAIN, M_MAINPREFIX].contains(&mode) {
                let token_cost = |coder: &Coder,
                                  m: u8,
                                  cnd: Option<&Cand>|
                 -> f64 {
                    let mut cost = coder.sym_cost(mode_key, &seeds.mode, m as usize);
                    match m {
                        M_PREFIX => {
                            let rep = rep.as_ref().unwrap();
                            let (bk, pk) = index_keys(
                                prev_id, prevprev_id, scls, pfreq, false,
                            );
                            cost += coder.index_cost(
                                ST_PREFIX,
                                &seeds.prefix,
                                bk,
                                pk,
                                rep.idx,
                            );
                            cost += coder.sym_cost(
                                small_key(K_LPRE, scls, prev_coarse, false),
                                &LPRE_SEED,
                                rep.l_val - 1,
                            );
                            cost += coder.sym_cost(
                                small_key(K_PCASE, scls, prev_coarse, false),
                                &PCASE_SEED[scls],
                                rep.case as usize,
                            );
                            cost += coder.suffix_cost(
                                &rep.suffix,
                                first_byte_of_char_at(
                                    &tables.core[rep.idx],
                                    rep.l_val - 1,
                                ),
                            );
                        }
                        M_LITERAL => {
                            cost += coder.bytes_cost(
                                &word_to_bytes(&tok.words[word as usize]),
                                TERM,
                            );
                        }
                        M_MAIN => {
                            let (bk, pk) = index_keys(
                                prev_id, prevprev_id, scls, pfreq, false,
                            );
                            cost += coder.index_cost(
                                ST_MAIN,
                                &seeds.main,
                                bk,
                                pk,
                                main_index[word as usize] as usize,
                            );
                        }
                        _ => {
                            let cnd = cnd.unwrap();
                            let (bk, pk) = index_keys(
                                prev_id, prevprev_id, scls, pfreq, false,
                            );
                            cost += coder.index_cost(
                                ST_MAINPREFIX,
                                &seeds.ref_,
                                bk,
                                pk,
                                main_index[cnd.base as usize] as usize,
                            );
                            cost += coder.sym_cost(
                                mkey(K_TRIM, 0, 0),
                                &TRIM_SEED,
                                cnd.trim,
                            );
                            cost += coder.sym_cost(
                                small_key(K_MPCASE, scls, prev_coarse, false),
                                &MPCASE_SEED[scls],
                                cnd.case,
                            );
                            cost += coder.suffix_cost(
                                &cnd.suffix,
                                first_byte_of_char_at(
                                    &tok.words[cnd.base as usize],
                                    cnd.l_val - 1,
                                ),
                            );
                        }
                    }
                    cost
                };
                let alt: (u8, Option<Cand>) = if mode == M_MAINPREFIX {
                    (
                        if rep.is_some() { M_PREFIX } else { M_LITERAL },
                        None,
                    )
                } else {
                    (M_MAINPREFIX, Some(mp_cand.clone()))
                };
                if token_cost(&coder, alt.0, alt.1.as_ref()) + 1.0
                    < token_cost(&coder, mode, cand.as_ref())
                {
                    mode = alt.0;
                    cand = alt.1;
                    stats.per_token_switches += 1;
                }
            }
        }

        coder.sym(mode_key, &seeds.mode, Some(mode as usize));
        let rank: Option<usize> = match mode {
            M_EXACT => {
                let rep = rep.as_ref().unwrap().clone();
                let (bk, pk) =
                    index_keys(prev_id, prevprev_id, scls, pfreq, false);
                coder.index(ST_EXACT, &seeds.exact, bk, pk, Some(rep.idx));
                let lsym = if rep.l_val == 0 && rep.case == 0 {
                    0
                } else if rep.l_val == 15 {
                    1
                } else {
                    2
                };
                coder.sym(
                    small_key(K_LEXACT, scls, prev_coarse, false),
                    &LEXACT_SEED[scls],
                    Some(lsym),
                );
                Some(rep.idx)
            }
            M_PREFIX => {
                let rep = rep.as_ref().unwrap().clone();
                let (bk, pk) =
                    index_keys(prev_id, prevprev_id, scls, pfreq, false);
                coder.index(ST_PREFIX, &seeds.prefix, bk, pk, Some(rep.idx));
                coder.sym(
                    small_key(K_LPRE, scls, prev_coarse, false),
                    &LPRE_SEED,
                    Some(rep.l_val - 1),
                );
                coder.sym(
                    small_key(K_PCASE, scls, prev_coarse, false),
                    &PCASE_SEED[scls],
                    Some(rep.case as usize),
                );
                let start_ctx =
                    first_byte_of_char_at(&tables.core[rep.idx], rep.l_val - 1);
                coder.suffix_encode(&rep.suffix, start_ctx);
                Some(rep.idx)
            }
            M_MAIN => {
                let midx = main_index[word as usize] as usize;
                let (bk, pk) =
                    index_keys(prev_id, prevprev_id, scls, pfreq, false);
                coder.index(ST_MAIN, &seeds.main, bk, pk, Some(midx));
                Some(midx)
            }
            M_MAINPREFIX => {
                let cand = cand.clone().unwrap();
                let midx = main_index[cand.base as usize] as usize;
                let (bk, pk) =
                    index_keys(prev_id, prevprev_id, scls, pfreq, false);
                coder.index(ST_MAINPREFIX, &seeds.ref_, bk, pk, Some(midx));
                coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, Some(cand.trim));
                coder.sym(
                    small_key(K_MPCASE, scls, prev_coarse, false),
                    &MPCASE_SEED[scls],
                    Some(cand.case),
                );
                let start_ctx = first_byte_of_char_at(
                    &tok.words[cand.base as usize],
                    cand.l_val - 1,
                );
                coder.suffix_encode(&cand.suffix, start_ctx);
                Some(midx)
            }
            _ => {
                coder.bytes_seq_encode(&word_to_bytes(&tok.words[word as usize]));
                None
            }
        };
        prev_id = Some(lower_id[word as usize]);
        prevprev_id = old_prev_id;
        prev_class = prev_class_fn(Some(mode), rank);
        prev_coarse = prev_coarse_fn(Some(mode), rank);
        prev_rank_frequent = rank.map_or(false, |r| rank_frequent(mode, r));
        prev_top_frequent = prev_rank_frequent;
    }
    coder.sym(
        mkey(K_SEP, prev_class as u64, 0),
        &seeds.sep,
        Some(sep_rank[tok.trailing_sep as usize]),
    );
    let stream = coder.enc.take().unwrap().finish();
    let mut blob = header;
    blob.extend_from_slice(&stream);
    (blob, stats)
}

// Renamed to avoid shadowing the local variables above.
fn prev_class_fn(mode: Option<u8>, rank: Option<usize>) -> usize {
    prev_class(mode, rank)
}
fn prev_coarse_fn(mode: Option<u8>, rank: Option<usize>) -> usize {
    prev_coarse(mode, rank)
}

// ---------------- decode ----------------

struct BlobKind {
    legacy: bool,     // DZ18* alphabets (mode 4, mainform 2, no MP)
    legacy_ctx: bool, // v19 context rules
    core_file: String,
    endings_file: String,
    ending_seed_total: i64,
    header_len: usize, // bytes before the varint header
}

fn classify_blob(
    blob: &[u8],
    explicit_core: Option<&str>,
    explicit_endings: Option<&str>,
) -> Result<BlobKind, String> {
    let magic = |m: &[u8]| blob.len() >= m.len() && &blob[..m.len()] == m;
    let (legacy, legacy_ctx, core, endings, seed_total, header_len) =
        if magic(b"DZ18A") {
            (
                true,
                true,
                PREV_CORE_FILE,
                LEGACY_ENDINGS_FILE,
                8192,
                5,
            )
        } else if magic(b"DZ18B") {
            (true, true, PREV_CORE_FILE, PREV_ENDINGS_FILE, 16384, 5)
        } else if magic(b"DZ18C") {
            (true, true, LANGS[0].1, LANGS[0].2, 16384, 5)
        } else if magic(b"DZ19M") {
            (false, true, LANGS[0].1, LANGS[0].2, 16384, 5)
        } else if magic(b"DZ20C") {
            (false, false, LANGS[0].1, LANGS[0].2, 16384, 5)
        } else if magic(b"DZ20D") {
            (false, false, LANGS[5].1, LANGS[5].2, 16384, 5)
        } else if magic(b"DZ20L") {
            let lang = *blob.get(5).ok_or("truncated DZ20L header")? as usize;
            let (_, core, endings) = LANGS
                .get(lang)
                .ok_or_else(|| format!("unknown language id {}", lang))?;
            (false, false, *core, *endings, 16384, 6)
        } else if magic(b"DZFDE1") {
            let lang = *blob.get(6).ok_or("truncated DZFDE1 header")? as usize;
            // DZFDE1 (v18 stream) only ever carried ids 0-3;
            // the retrained German pair (4) is DZ20L-only.
            let (_, core, endings) = LANGS
                .get(lang)
                .filter(|_| lang <= 3)
                .ok_or_else(|| format!("unknown language id {}", lang))?;
            (true, true, *core, *endings, 16384, 7)
        } else {
            return Err(
                "not a DZHYB1/DZ21P/DZ20K/DZ20D/DZ20C/DZ20L/DZ19M/\
                 DZ18C/DZ18B/\
                 DZ18A/DZFDE1 blob (corrupt or truncated?)"
                    .to_string(),
            );
        };
    Ok(BlobKind {
        legacy,
        legacy_ctx,
        core_file: explicit_core.unwrap_or(core).to_string(),
        endings_file: explicit_endings.unwrap_or(endings).to_string(),
        ending_seed_total: seed_total,
        header_len,
    })
}

fn decode_blob(
    blob: &[u8],
    explicit_core: Option<&str>,
    explicit_endings: Option<&str>,
) -> Result<Vec<u8>, String> {
    if blob.len() >= CHECK_MAGIC.len()
        && &blob[..CHECK_MAGIC.len()] == CHECK_MAGIC
    {
        // DZ20K: verify exact length + CRC before decoding,
        // original length after; any failure is an error and
        // no text is returned.
        let (payload, original_len) = unwrap_checked(blob)?;
        let raw = decode_blob(payload, explicit_core, explicit_endings)?;
        if raw.len() != original_len {
            return Err(format!(
                "DZ20K length mismatch: header says the text is \
                 {} bytes, decoding produced {} -- wrong \
                 core/endings tables?",
                original_len,
                raw.len()
            ));
        }
        return Ok(raw);
    }
    if blob.len() >= HYBRID_MAGIC.len()
        && &blob[..HYBRID_MAGIC.len()] == HYBRID_MAGIC
    {
        // DZHYB1 hybrid: brotli/zstd payloads decode directly;
        // ids 0/1 carry a complete DZ blob (decoded
        // recursively).  DZ20K, when present, was outermost
        // and already verified above.
        let (candidate_id, payload) = unwrap_hybrid(blob)?;
        return match candidate_id {
            CAND_BROTLI => brotli_decompress(payload),
            CAND_ZSTD => zstd_decompress(payload),
            _ => decode_blob(payload, explicit_core, explicit_endings),
        };
    }
    if blob.len() >= 5 && &blob[..5] == b"DZ21P" {
        return decode_phrase(blob, explicit_core, explicit_endings);
    }
    let kind = classify_blob(blob, explicit_core, explicit_endings)?;
    let tables = Rc::new(load_tables(
        &kind.core_file,
        &kind.endings_file,
        kind.ending_seed_total,
    )?);
    let mut pos = kind.header_len;
    let n = read_varint(blob, &mut pos)?;
    let n_main = read_varint(blob, &mut pos)?;
    let n_seps = read_varint(blob, &mut pos)?;
    let mut sep_list: Vec<Vec<u8>> = Vec::with_capacity(n_seps.min(1 << 20));
    for _ in 0..n_seps {
        let ln = read_varint(blob, &mut pos)?;
        if pos + ln > blob.len() {
            return Err("truncated separator list".to_string());
        }
        sep_list.push(blob[pos..pos + ln].to_vec());
        pos += ln;
    }
    let seeds = make_seeds(&tables, n_main, n_seps, kind.legacy, kind.legacy_ctx);
    let mut coder =
        Coder::new_decoding(blob[pos..].to_vec(), tables.clone(), kind.legacy_ctx);
    let mainform_seed: &[i64] = if kind.legacy {
        &LEGACY_MAINFORM_SEED
    } else {
        &MAINFORM_SEED
    };

    let mut main_words: Vec<String> = Vec::with_capacity(n_main.min(1 << 20));
    for _ in 0..n_main {
        let form = coder.sym(mkey(K_MAINFORM, 0, 0), mainform_seed, None);
        if form == 2 && !kind.legacy {
            let midx = coder.index(ST_MAIN, &seeds.main, None, None, None);
            let base = main_words
                .get(midx)
                .ok_or("main-reference index out of range")?
                .clone();
            let trim = coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, None);
            let case = coder.sym(
                small_key(K_MPCASE, SC_OTHER, 0, kind.legacy_ctx),
                &MPCASE_SEED[SC_OTHER],
                None,
            );
            let l_val = char_len(&base)
                .checked_sub(trim)
                .filter(|&l| l >= 1)
                .ok_or("main-reference trim out of range")?;
            let suffix =
                coder.suffix_decode(first_byte_of_char_at(&base, l_val - 1))?;
            main_words.push(apply_mp_case(&base, l_val, &suffix, case));
        } else if form == 0 {
            let _mode = coder.sym(mkey(K_MAINMODE, 0, 0), &[2, 2], None);
            let idx = coder.index(ST_PREFIX, &seeds.prefix, None, None, None);
            let entry = tables
                .core
                .get(idx)
                .ok_or("core index out of range")?
                .clone();
            let l_val = coder.sym(
                small_key(K_LPRE, SC_OTHER, 0, kind.legacy_ctx),
                &LPRE_SEED,
                None,
            ) + 1;
            if l_val > char_len(&entry) {
                return Err("prefix length out of range".to_string());
            }
            let case = coder.sym(
                small_key(K_PCASE, SC_OTHER, 0, kind.legacy_ctx),
                &PCASE_SEED[SC_OTHER],
                None,
            );
            let suffix = coder
                .suffix_decode(first_byte_of_char_at(&entry, l_val - 1))?;
            let mut word = prefix_chars(&entry, l_val).to_string();
            word.push_str(&suffix);
            main_words.push(apply_pcase(word, case));
        } else {
            let data = coder.bytes_seq_decode()?;
            main_words.push(bytes_to_word(&data));
        }
    }

    let mut out: Vec<u8> = Vec::new();
    let mut prev_id: Option<u64> = None;
    let mut prevprev_id: Option<u64> = None;
    let mut prev_mode = M_EXACT;
    let mut prev_class = 0usize;
    let mut prev_coarse = 0usize;
    let mut prev_rank_frequent = false;
    let mut prev_top_frequent = false;
    // Interning for previous-word identity (equality only):
    // v20 lowercase form; legacy literal word.
    let mut intern: FxMap<String, u64> = FxMap::default();
    let mut intern_next = 0u64;

    for i in 0..n {
        let sep_key = if kind.legacy_ctx {
            mkey(K_SEP, 0, 0)
        } else {
            mkey(K_SEP, prev_class as u64, 0)
        };
        let sep_idx = coder.sym(sep_key, &seeds.sep, None);
        let sep = sep_list
            .get(sep_idx)
            .ok_or("separator index out of range")?
            .clone();
        out.extend_from_slice(&sep);
        let scls = sep_class(&sep, i == 0);
        let old_prev_id = prev_id;
        let pfreq = prev_rank_frequent;
        let mode_key = if kind.legacy_ctx {
            mkey(K_MODE_LEGACY, scls as u64, prev_mode as u64)
        } else if prev_top_frequent {
            mkey(K_MODE_PREV, prev_id.unwrap_or(0), 0)
        } else {
            mkey(K_MODE_CLASS, prev_class as u64, 0)
        };
        let mode = coder.sym(mode_key, &seeds.mode, None) as u8;
        let (word, rank, pooled_id): (String, Option<usize>, u64) = match mode {
            M_EXACT => {
                let (bk, pk) = index_keys(
                    prev_id,
                    prevprev_id,
                    scls,
                    pfreq,
                    kind.legacy_ctx,
                );
                let idx = coder.index(ST_EXACT, &seeds.exact, bk, pk, None);
                let lsym = coder.sym(
                    small_key(K_LEXACT, scls, prev_coarse, kind.legacy_ctx),
                    &LEXACT_SEED[scls],
                    None,
                );
                let entry = tables
                    .core
                    .get(idx)
                    .ok_or("core index out of range")?
                    .clone();
                let word = match lsym {
                    0 => entry,
                    1 => cap_first(&entry),
                    _ => entry.to_uppercase(),
                };
                (word, Some(idx), (1u64 << 56) | idx as u64)
            }
            M_PREFIX => {
                let (bk, pk) = index_keys(
                    prev_id,
                    prevprev_id,
                    scls,
                    pfreq,
                    kind.legacy_ctx,
                );
                let idx = coder.index(ST_PREFIX, &seeds.prefix, bk, pk, None);
                let entry = tables
                    .core
                    .get(idx)
                    .ok_or("core index out of range")?
                    .clone();
                let l_val = coder.sym(
                    small_key(K_LPRE, scls, prev_coarse, kind.legacy_ctx),
                    &LPRE_SEED,
                    None,
                ) + 1;
                if l_val > char_len(&entry) {
                    return Err("prefix length out of range".to_string());
                }
                let case = coder.sym(
                    small_key(K_PCASE, scls, prev_coarse, kind.legacy_ctx),
                    &PCASE_SEED[scls],
                    None,
                );
                let suffix = coder
                    .suffix_decode(first_byte_of_char_at(&entry, l_val - 1))?;
                let mut word = prefix_chars(&entry, l_val).to_string();
                word.push_str(&suffix);
                (
                    apply_pcase(word, case),
                    Some(idx),
                    (2u64 << 56) | ((idx as u64) << 8) | l_val as u64,
                )
            }
            M_MAIN => {
                let (bk, pk) = index_keys(
                    prev_id,
                    prevprev_id,
                    scls,
                    pfreq,
                    kind.legacy_ctx,
                );
                let midx = coder.index(ST_MAIN, &seeds.main, bk, pk, None);
                let word = main_words
                    .get(midx)
                    .ok_or("MAIN index out of range")?
                    .clone();
                (word, Some(midx), (3u64 << 56) | midx as u64)
            }
            M_MAINPREFIX if !kind.legacy => {
                let (bk, pk) = index_keys(
                    prev_id,
                    prevprev_id,
                    scls,
                    pfreq,
                    kind.legacy_ctx,
                );
                let midx =
                    coder.index(ST_MAINPREFIX, &seeds.ref_, bk, pk, None);
                let base = main_words
                    .get(midx)
                    .ok_or("MAINPREFIX index out of range")?
                    .clone();
                let trim = coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, None);
                let case = coder.sym(
                    small_key(K_MPCASE, scls, prev_coarse, kind.legacy_ctx),
                    &MPCASE_SEED[scls],
                    None,
                );
                let l_val = char_len(&base)
                    .checked_sub(trim)
                    .filter(|&l| l >= 1)
                    .ok_or("MAINPREFIX trim out of range")?;
                let suffix =
                    coder.suffix_decode(first_byte_of_char_at(&base, l_val - 1))?;
                (
                    apply_mp_case(&base, l_val, &suffix, case),
                    Some(midx),
                    (3u64 << 56) | midx as u64,
                )
            }
            _ => {
                let data = coder.bytes_seq_decode()?;
                let word = bytes_to_word(&data);
                let id = {
                    let next = intern_next;
                    let id = *intern.entry(word.clone()).or_insert(next);
                    if id == next {
                        intern_next += 1;
                    }
                    id
                };
                (word, None, (4u64 << 56) | id)
            }
        };
        out.extend_from_slice(&word_to_bytes(&word));
        prev_id = Some(if kind.legacy_ctx {
            pooled_id
        } else {
            let lower = word.to_lowercase();
            let next = intern_next;
            let id = *intern.entry(lower).or_insert(next);
            if id == next {
                intern_next += 1;
            }
            id
        });
        prevprev_id = old_prev_id;
        prev_class = prev_class_fn(Some(mode), rank);
        prev_coarse = prev_coarse_fn(Some(mode), rank);
        prev_rank_frequent = rank.map_or(false, |r| rank_frequent(mode, r));
        prev_top_frequent = prev_rank_frequent;
        prev_mode = mode;
    }
    let sep_key = if kind.legacy_ctx {
        mkey(K_SEP, 0, 0)
    } else {
        mkey(K_SEP, prev_class as u64, 0)
    };
    let sep_idx = coder.sym(sep_key, &seeds.sep, None);
    let sep = sep_list
        .get(sep_idx)
        .ok_or("separator index out of range")?;
    out.extend_from_slice(sep);
    Ok(out)
}

// ---------------- DZ21P phrase-copy channel ----------------
// Port of ../pipeline23_v21.py (2026-12-16, compression list
// item 2; see ../phrase-copy-results.md).  COPY is a sixth
// token mode in the ordinary v20 arithmetic stream: separator
// coded as in DZ20D, mode seed [60,12,2,1,1,8] scaled by
// mode_seed_div 4, payload = repeat-previous-distance flag +
// byte-distance-1 and byte-length-8 as adaptive slot
// (bit-length) + binary mantissa symbols.  The span runs from
// the current word start to a word end, source at an earlier
// token-boundary position, overlap allowed; the decoder
// appends byte-by-byte and tokenizes the span to recover the
// covered tokens.  Copied tokens silently replay into the
// follower/trigram, index-unigram and mode models (replay
// level 2) and leave the context state the last copied token
// would have left, computed from the word alone (MAIN index
// first, else core representation, else literal), so both
// sides stay synchronous.  Two bundled format changes: the
// separator list is coded in-stream at the head of the
// arithmetic stream (each separator a prefix reference to an
// earlier separator + bytes_seq suffix; header is magic +
// n_tokens + n_main + n_seps varints only) and the
// exact/prefix index unigrams use rank seeds (exact
// 1+int(16000/(rank+4)**1.2), prefix 1+int(200/(rank+50)**0.5))
// instead of DZ20D's flat seeds.  MAIN planning and the
// separator list cover literally coded tokens only, in
// first-literally-coded-occurrence order (Python Counter
// insertion order, which the planner's tie-breaks depend on).
// English expanded-pool tables (DZ20D's pair) only; fr/de/tech
// stay DZ20L.  Encoder matcher, cost estimates and lazy rule
// mirror find_copies() exactly so blobs are byte-identical to
// the Python build.

const M_COPY: u8 = 5;
const COPY_MIN_BYTES: usize = 8; // format floor: len coded as len-8
// Slot (bit-length) seed, shared by every slot-coded value.
const SLOT_SEED: [i64; 32] = {
    let mut seed = [1i64; 32];
    let mut s = 0;
    while s < 32 {
        let v = 64i64 >> (s / 2);
        seed[s] = if v > 1 { v } else { 1 };
        s += 1;
    }
    seed
};
// Model keys for the DZ21P-only symbol families (tags 14+;
// mkey packs tag << 56 | a << 8 | b, a = mantissa position).
const K_SEPPREFIX_SLOT: u64 = 14;
const K_SEPPREFIX_MANT: u64 = 15;
const K_SEPREF_SLOT: u64 = 16;
const K_SEPREF_MANT: u64 = 17;
const K_COPYDIST_SLOT: u64 = 18;
const K_COPYDIST_MANT: u64 = 19;
const K_COPYLEN_SLOT: u64 = 20;
const K_COPYLEN_MANT: u64 = 21;
const K_COPYREP: u64 = 22;

/// DZ21P seeds: rank-seeded exact/prefix unigrams, six-symbol
/// mode model; main/ref/sep seeds as in DZ20D.
fn make_seeds_phrase(tables: &Tables, n_main: usize, n_seps: usize) -> Seeds {
    Seeds {
        exact: (0..tables.core.len())
            .map(|i| 1 + (16000.0 / ((i + 4) as f64).powf(1.2)) as i64)
            .collect(),
        prefix: (0..tables.core.len())
            .map(|i| 1 + (200.0 / ((i + 50) as f64).sqrt()) as i64)
            .collect(),
        main: rank_seed(n_main.max(1), 30.0, 4.0),
        ref_: ref_seed_counts(n_main),
        sep: sep_seed_counts(n_seps, false),
        mode: scaled(&[60, 12, 2, 1, 1, 8], 4.0), // mode_seed_div
    }
}

/// Prev-token context state, mirroring pipeline23_v21._State
/// (id_counts omitted: tri_mode="rank" never reads it).
struct PhraseState {
    prev_id: Option<u64>,
    prevprev_id: Option<u64>,
    prev_mode: u8,
    prev_class: usize,
    prev_coarse: usize,
    prev_rank_frequent: bool,
    prev_top_frequent: bool,
}

impl PhraseState {
    fn new() -> PhraseState {
        PhraseState {
            prev_id: None,
            prevprev_id: None,
            prev_mode: M_EXACT,
            prev_class: 0,
            prev_coarse: 0,
            prev_rank_frequent: false,
            prev_top_frequent: false,
        }
    }
    fn sep_key(&self) -> u64 {
        mkey(K_SEP, self.prev_class as u64, 0)
    }
    fn mode_key(&self) -> u64 {
        if self.prev_top_frequent {
            mkey(K_MODE_PREV, self.prev_id.unwrap_or(0), 0)
        } else {
            mkey(K_MODE_CLASS, self.prev_class as u64, 0)
        }
    }
    fn advance(&mut self, lower_id: u64, mode: u8, rank: Option<usize>) {
        self.prevprev_id = self.prev_id;
        self.prev_id = Some(lower_id);
        self.prev_class = prev_class_fn(Some(mode), rank);
        self.prev_coarse = prev_coarse_fn(Some(mode), rank);
        self.prev_rank_frequent =
            rank.map_or(false, |r| rank_frequent(mode, r));
        // top thresholds (64/32/0) equal the trigram thresholds.
        self.prev_top_frequent = self.prev_rank_frequent;
        self.prev_mode = mode;
    }
}

impl Coder {
    /// bytes_seq with a non-TERM start context (separator-list
    /// suffixes): bytes + TERM under the order-1 byte model.
    fn bytes_seq_encode_ctx(&mut self, data: &[u8], start_ctx: usize) {
        let mut ctx = start_ctx;
        for i in 0..=data.len() {
            let b = if i < data.len() {
                data[i] as usize
            } else {
                TERM
            };
            self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), Some(b));
            ctx = b;
        }
    }
    fn bytes_seq_decode_ctx(
        &mut self,
        start_ctx: usize,
    ) -> Result<Vec<u8>, String> {
        let mut out = Vec::new();
        let mut ctx = start_ctx;
        loop {
            let b = self.sym(mkey(K_BYTE, ctx as u64, 0), byte_prior(), None);
            if b == TERM {
                return Ok(out);
            }
            out.push(b as u8);
            ctx = b;
            if out.len() > (1 << 28) {
                return Err("byte sequence too long".to_string());
            }
        }
    }

    /// Adaptive slot (bit-length) + adaptive binary mantissa
    /// (pipeline23_v21._slot_value).
    fn slot_encode(&mut self, slot_tag: u64, mant_tag: u64, value: usize) {
        let slot = (usize::BITS - value.leading_zeros()) as usize;
        self.sym(mkey(slot_tag, 0, 0), &SLOT_SEED, Some(slot));
        if slot > 0 {
            let mant = value - (1usize << (slot - 1));
            for pos in (0..slot.saturating_sub(1)).rev() {
                self.sym(
                    mkey(mant_tag, pos as u64, 0),
                    &[4, 4],
                    Some((mant >> pos) & 1),
                );
            }
        }
    }
    fn slot_decode(&mut self, slot_tag: u64, mant_tag: u64) -> usize {
        let slot = self.sym(mkey(slot_tag, 0, 0), &SLOT_SEED, None);
        if slot == 0 {
            return 0;
        }
        let mut mant = 0usize;
        for pos in (0..slot.saturating_sub(1)).rev() {
            mant |= self.sym(mkey(mant_tag, pos as u64, 0), &[4, 4], None)
                << pos;
        }
        (1usize << (slot - 1)) + mant
    }

    fn copy_payload_encode(
        &mut self,
        prev_dist: Option<usize>,
        dist: usize,
        count: usize,
    ) {
        if let Some(pd) = prev_dist {
            let rep = if dist == pd { 1 } else { 0 };
            self.sym(mkey(K_COPYREP, 0, 0), &[2, 8], Some(rep));
            if rep == 1 {
                self.slot_encode(
                    K_COPYLEN_SLOT,
                    K_COPYLEN_MANT,
                    count - COPY_MIN_BYTES,
                );
                return;
            }
        }
        self.slot_encode(K_COPYDIST_SLOT, K_COPYDIST_MANT, dist - 1);
        self.slot_encode(K_COPYLEN_SLOT, K_COPYLEN_MANT, count - COPY_MIN_BYTES);
    }
    fn copy_payload_decode(
        &mut self,
        prev_dist: Option<usize>,
    ) -> (usize, usize) {
        if let Some(pd) = prev_dist {
            if self.sym(mkey(K_COPYREP, 0, 0), &[2, 8], None) == 1 {
                let count =
                    self.slot_decode(K_COPYLEN_SLOT, K_COPYLEN_MANT)
                        + COPY_MIN_BYTES;
                return (pd, count);
            }
        }
        let dist = self.slot_decode(K_COPYDIST_SLOT, K_COPYDIST_MANT) + 1;
        let count =
            self.slot_decode(K_COPYLEN_SLOT, K_COPYLEN_MANT) + COPY_MIN_BYTES;
        (dist, count)
    }

    /// Silent model replay of one copied token (replay level 2):
    /// train follower/trigram contexts, the index unigram and
    /// the mode model exactly as both sides compute from the
    /// word, without emitting bits.  Separator models are not
    /// replayed (internal copied separators need not be listed).
    fn replay(
        &mut self,
        st: &PhraseState,
        mode: u8,
        rank: Option<usize>,
        scls: usize,
        seeds: &Seeds,
    ) {
        let stream = match mode {
            M_EXACT => Some((ST_EXACT, &seeds.exact)),
            M_PREFIX => Some((ST_PREFIX, &seeds.prefix)),
            M_MAIN => Some((ST_MAIN, &seeds.main)),
            _ => None,
        };
        if let (Some((name, seed)), Some(rank)) = (stream, rank) {
            let (bk, pk) = index_keys(
                st.prev_id,
                st.prevprev_id,
                scls,
                st.prev_rank_frequent,
                false,
            );
            let stream = self.stream_mut(name, seed);
            if let Some(bk) = bk {
                stream.ctx.learn(bk, rank as u32);
                stream.ctx.served(bk);
            }
            if let Some(pk) = pk {
                stream.tri.learn(pk, rank as u32);
                stream.tri.served(pk);
            }
            stream.model.update(rank);
        }
        let key = st.mode_key();
        let model = self
            .models
            .entry(key)
            .or_insert_with(|| SeededModel::new(&seeds.mode));
        model.update(mode as usize);
    }
}

/// (mode, rank) a word leaves as prev state, a pure function
/// of the word and the transmitted MAIN list
/// (pipeline23_v21._word_mode_rank).
fn word_mode_rank(
    main_rank: Option<usize>,
    rep: &Option<Rep>,
) -> (u8, Option<usize>) {
    if let Some(midx) = main_rank {
        return (M_MAIN, Some(midx));
    }
    match rep {
        Some(r) => (r.mode, Some(r.idx)),
        None => (M_LITERAL, None),
    }
}

// ---------------- byte-span matcher (encoder only) ----------------
// Greedy/lazy, 12-byte anchor hash chains over token-boundary
// source positions, newest first, max 128 examined, min span
// 16 bytes, copy only when the estimated literal cost of the
// covered tokens beats the estimated copy cost by 20 bits.
// Mirrors find_copies() call-for-call (including when chains
// are extended by lazy searches) so copy choices, and hence
// blobs, are byte-identical to Python.

struct Matcher<'a> {
    raw: &'a [u8],
    word_start: &'a [usize],
    word_end: &'a [usize],
    prefix_cost: Vec<f64>,
    bounds: Vec<usize>,
    head: Vec<i32>,
    prev: Vec<i32>,
    inserted: usize, // bounds[..inserted] are in the chains
}

impl<'a> Matcher<'a> {
    fn h12(&self, p: usize) -> usize {
        // Python hashes the 12-byte little-endian integer times
        // the constant, masked to 64 bits; only the low 8 bytes
        // survive the mask, so this is the same value.
        let u = u64::from_le_bytes(self.raw[p..p + 8].try_into().unwrap());
        (u.wrapping_mul(0x9E37_79B9_7F4A_7C15) >> (64 - 20)) as usize
    }
    fn insert_upto(&mut self, p: usize) {
        while self.inserted < self.bounds.len()
            && self.bounds[self.inserted] < p
        {
            let bp = self.bounds[self.inserted];
            if bp + 12 <= self.raw.len() {
                let h = self.h12(bp);
                self.prev[self.inserted] = self.head[h];
                self.head[h] = self.inserted as i32;
            }
            self.inserted += 1;
        }
    }
    /// Longest common prefix of raw[cand..] and raw[p..],
    /// capped at maxlen (Python _match_len).
    fn match_len(&self, cand: usize, p: usize, maxlen: usize) -> usize {
        let mut len = 0usize;
        while len < maxlen {
            if len + 8 <= maxlen && cand + len + 8 <= self.raw.len() {
                let a = u64::from_le_bytes(
                    self.raw[cand + len..cand + len + 8]
                        .try_into()
                        .unwrap(),
                );
                let b = u64::from_le_bytes(
                    self.raw[p + len..p + len + 8].try_into().unwrap(),
                );
                let xor = a ^ b;
                if xor != 0 {
                    len += (xor.trailing_zeros() / 8) as usize;
                    break;
                }
                len += 8;
            } else if self.raw[cand + len] == self.raw[p + len] {
                len += 1;
            } else {
                break;
            }
        }
        len
    }
    /// Best (byte_len, dist, token_count, est_saving) for a
    /// copy starting at token i, or (0, 0, 0, -inf).
    fn search(&mut self, i: usize) -> (usize, usize, usize, f64) {
        let p = self.word_start[i];
        if p + 12 > self.raw.len() {
            return (0, 0, 0, f64::NEG_INFINITY);
        }
        self.insert_upto(p);
        let maxlen = self.raw.len() - p;
        let mut best = (0usize, 0usize, 0usize, f64::NEG_INFINITY);
        let mut best_raw = 0usize;
        let mut cand_idx = self.head[self.h12(p)];
        let mut examined = 0usize;
        while cand_idx >= 0 && examined < 128 {
            let cand = self.bounds[cand_idx as usize];
            let dist = p - cand;
            if dist > (1 << 22) {
                break;
            }
            examined += 1;
            if self.raw[cand..cand + 12] == self.raw[p..p + 12]
                && (best_raw < 12
                    || p + best_raw >= self.raw.len()
                    || self.raw[cand + best_raw] == self.raw[p + best_raw])
            {
                let raw_len = self.match_len(cand, p, maxlen);
                if raw_len >= 16 {
                    let pp = self
                        .word_end
                        .partition_point(|&e| e <= p + raw_len);
                    if pp > 0 {
                        let end_tok = pp - 1;
                        if end_tok >= i {
                            let byte_len = self.word_end[end_tok] - p;
                            if byte_len >= 16 {
                                let k = end_tok - i + 1;
                                let est_copy = 7.0
                                    + (usize::BITS
                                        - dist.leading_zeros())
                                        as f64
                                    + (usize::BITS
                                        - byte_len.leading_zeros())
                                        as f64;
                                let saving = (self.prefix_cost[i + k]
                                    - self.prefix_cost[i])
                                    - est_copy;
                                if saving > best.3 {
                                    best = (byte_len, dist, k, saving);
                                    best_raw = raw_len;
                                }
                            }
                        }
                    }
                }
            }
            cand_idx = self.prev[cand_idx as usize];
        }
        best
    }
}

/// Returns per-token copy choices: copies[i] = (dist, byte_len,
/// token_count) for a copy starting at token i.
fn find_copies(
    raw: &[u8],
    word_start: &[usize],
    word_end: &[usize],
    bounds: Vec<usize>,
    token_cost: &[f64],
) -> Vec<Option<(usize, usize, usize)>> {
    let n = word_start.len();
    let mut copies: Vec<Option<(usize, usize, usize)>> = vec![None; n];
    if n == 0 || raw.len() < 16 + 12 {
        return copies;
    }
    let mut prefix_cost = vec![0.0f64; n + 1];
    for (i, &c) in token_cost.iter().enumerate() {
        prefix_cost[i + 1] = prefix_cost[i] + c;
    }
    let nb = bounds.len();
    let mut matcher = Matcher {
        raw,
        word_start,
        word_end,
        prefix_cost,
        bounds,
        head: vec![-1; 1 << 20],
        prev: vec![-1; nb],
        inserted: 0,
    };
    let mut i = 0usize;
    let mut cached: Option<(usize, usize, usize, f64)> = None;
    while i < n {
        let (byte_len, dist, k, saving) = match cached.take() {
            Some(c) => c,
            None => matcher.search(i),
        };
        if k > 0 && saving > 20.0 {
            if i + 1 < n {
                let (bl2, dist2, k2, saving2) = matcher.search(i + 1);
                if k2 > 0 && saving2 > saving + token_cost[i] {
                    i += 1;
                    cached = Some((bl2, dist2, k2, saving2));
                    continue;
                }
            }
            copies[i] = Some((dist, byte_len, k));
            i += k;
        } else {
            i += 1;
        }
    }
    copies
}

// ---------------- DZ21P encode ----------------

fn encode_phrase_with_tables(
    raw: &[u8],
    tables: Rc<Tables>,
) -> (Vec<u8>, PlanStats) {
    let tok = tokenize(raw);
    let n = tok.items.len();
    let lower: Vec<String> =
        tok.words.iter().map(|w| w.to_lowercase()).collect();
    let lower_chars: Vec<Vec<char>> =
        lower.iter().map(|w| w.chars().collect()).collect();
    let reps: Vec<Option<Rep>> = tok
        .words
        .iter()
        .zip(lower.iter())
        .map(|(w, l)| core_repr(&tables, w, l))
        .collect();
    let mut lower_intern: FxMap<String, u64> = FxMap::default();
    let lower_id: Vec<u64> = lower
        .iter()
        .map(|l| {
            let next = lower_intern.len() as u64;
            *lower_intern.entry(l.clone()).or_insert(next)
        })
        .collect();

    // Token byte positions and the matcher.
    let env_all = Env {
        tables: &tables,
        words: &tok.words,
        lower_chars: &lower_chars,
        counts: &tok.counts,
        reps: &reps,
    };
    let token_cost: Vec<f64> = tok
        .items
        .iter()
        .map(|&(sep_sid, word)| {
            let _ = sep_sid;
            repr_cost_bits(&env_all, word, &reps[word as usize])
                + 1.0 // min(14, sep_bits 1.0 + sep_byte_bits 0)
        })
        .collect();
    let mut token_start = Vec::with_capacity(n);
    let mut word_start = Vec::with_capacity(n);
    let mut word_end = Vec::with_capacity(n);
    let mut byte_pos = 0usize;
    for &(sep_sid, word) in &tok.items {
        token_start.push(byte_pos);
        byte_pos += tok.seps[sep_sid as usize].len();
        word_start.push(byte_pos);
        byte_pos += tok.words[word as usize].len();
        word_end.push(byte_pos);
    }
    let mut bounds: Vec<usize> = Vec::with_capacity(3 * n + 1);
    bounds.push(0);
    bounds.extend_from_slice(&token_start);
    bounds.extend_from_slice(&word_start);
    bounds.extend_from_slice(&word_end);
    bounds.sort_unstable();
    bounds.dedup();
    let copies = find_copies(raw, &word_start, &word_end, bounds, &token_cost);
    let mut copied = vec![false; n];
    for (start, copy) in copies.iter().enumerate() {
        if let Some(&(_, _, k)) = copy.as_ref() {
            for t in start..start + k {
                copied[t] = true;
            }
        }
    }

    // Planner over literally coded tokens only, words in
    // first-literally-coded-occurrence order (Python Counter
    // insertion order).
    let mut lit_index = vec![-1i64; tok.words.len()];
    let mut lit_order: Vec<WordId> = Vec::new();
    let mut lit_counts: Vec<u64> = Vec::new();
    for (i, &(_, word)) in tok.items.iter().enumerate() {
        if copied[i] {
            continue;
        }
        if lit_index[word as usize] < 0 {
            lit_index[word as usize] = lit_order.len() as i64;
            lit_order.push(word);
            lit_counts.push(0);
        }
        lit_counts[lit_index[word as usize] as usize] += 1;
    }
    let lit_words: Vec<String> = lit_order
        .iter()
        .map(|&w| tok.words[w as usize].clone())
        .collect();
    let lit_lower_chars: Vec<Vec<char>> = lit_order
        .iter()
        .map(|&w| lower_chars[w as usize].clone())
        .collect();
    let lit_reps: Vec<Option<Rep>> = lit_order
        .iter()
        .map(|&w| reps[w as usize].clone())
        .collect();
    let lit_env = Env {
        tables: &tables,
        words: &lit_words,
        lower_chars: &lit_lower_chars,
        counts: &lit_counts,
        reps: &lit_reps,
    };
    let (lit_main, lit_assignment, lit_entry, mut stats, lit_cand_map) =
        plan(&lit_env);
    let remap_cand = |cand: &Cand| Cand {
        base: lit_order[cand.base as usize],
        trim: cand.trim,
        case: cand.case,
        suffix: cand.suffix.clone(),
        l_val: cand.l_val,
    };
    let main_words: Vec<WordId> =
        lit_main.iter().map(|&w| lit_order[w as usize]).collect();
    let mut assignment: Vec<(u8, Option<Cand>)> =
        vec![(M_LITERAL, None); tok.words.len()];
    let mut entry_form: Vec<Option<(u8, Option<Cand>)>> =
        vec![None; tok.words.len()];
    let mut cand_map: Vec<Option<Cand>> = vec![None; tok.words.len()];
    for (sub, &word) in lit_order.iter().enumerate() {
        let (mode, cand) = &lit_assignment[sub];
        assignment[word as usize] =
            (*mode, cand.as_ref().map(|c| remap_cand(c)));
        entry_form[word as usize] = lit_entry[sub]
            .as_ref()
            .map(|(form, cand)| (*form, cand.as_ref().map(|c| remap_cand(c))));
        cand_map[word as usize] =
            lit_cand_map[sub].as_ref().map(|c| remap_cand(c));
    }
    let mut main_index = vec![-1i64; tok.words.len()];
    for (i, &w) in main_words.iter().enumerate() {
        main_index[w as usize] = i as i64;
    }
    stats.copies = copies.iter().filter(|c| c.is_some()).count();
    stats.copied_tokens = copies
        .iter()
        .filter_map(|c| c.as_ref().map(|&(_, _, k)| k))
        .sum();
    stats.copied_bytes = copies
        .iter()
        .filter_map(|c| c.as_ref().map(|&(_, bl, _)| bl))
        .sum();

    // Separator list over literally coded tokens (plus the
    // separator before each copy and the trailing separator),
    // frequency order, ties by first counted occurrence.
    let mut sep_counts = vec![0u64; tok.seps.len()];
    let mut sep_first = vec![usize::MAX; tok.seps.len()];
    for (i, &(sep_sid, _)) in tok.items.iter().enumerate() {
        if !copied[i] || copies[i].is_some() {
            if sep_counts[sep_sid as usize] == 0 {
                sep_first[sep_sid as usize] = i;
            }
            sep_counts[sep_sid as usize] += 1;
        }
    }
    if sep_counts[tok.trailing_sep as usize] == 0 {
        sep_first[tok.trailing_sep as usize] = n;
    }
    sep_counts[tok.trailing_sep as usize] += 1;
    let mut sep_order: Vec<u32> = (0..tok.seps.len() as u32)
        .filter(|&sid| sep_counts[sid as usize] > 0)
        .collect();
    sep_order.sort_by(|&a, &b| {
        sep_counts[b as usize]
            .cmp(&sep_counts[a as usize])
            .then(sep_first[a as usize].cmp(&sep_first[b as usize]))
    });
    let mut sep_rank = vec![0usize; tok.seps.len()];
    for (rank, &sid) in sep_order.iter().enumerate() {
        sep_rank[sid as usize] = rank;
    }

    let mut header = b"DZ21P".to_vec();
    varint(n, &mut header);
    varint(main_words.len(), &mut header);
    varint(sep_order.len(), &mut header);

    let seeds = make_seeds_phrase(&tables, main_words.len(), sep_order.len());
    let mut coder = Coder::new_encoding(tables.clone());

    // Separator list in-stream: prefix reference to an earlier
    // separator + bytes_seq suffix.
    let mut prefix_ref: FxMap<Vec<u8>, usize> = FxMap::default();
    for (idx, &sid) in sep_order.iter().enumerate() {
        let b = &tok.seps[sid as usize];
        let mut plen = 0usize;
        for ln in 1..=b.len() {
            if prefix_ref.contains_key(&b[..ln]) {
                plen = ln;
            } else {
                break;
            }
        }
        coder.slot_encode(K_SEPPREFIX_SLOT, K_SEPPREFIX_MANT, plen);
        if plen > 0 {
            let r = prefix_ref[&b[..plen]];
            coder.slot_encode(K_SEPREF_SLOT, K_SEPREF_MANT, r);
        }
        coder.bytes_seq_encode_ctx(
            &b[plen..],
            if plen > 0 { b[plen - 1] as usize } else { TERM },
        );
        for ln in 1..=b.len() {
            prefix_ref.entry(b[..ln].to_vec()).or_insert(idx);
        }
    }

    // MAIN dictionary block, as in DZ20D but with the rank
    // prefix seed for core-form entries.
    for &word in &main_words {
        let (form, cand) = entry_form[word as usize].clone().unwrap();
        match form {
            2 => {
                let cand = cand.unwrap();
                let base = &tok.words[cand.base as usize];
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(2));
                coder.index(
                    ST_MAIN,
                    &seeds.main,
                    None,
                    None,
                    Some(main_index[cand.base as usize] as usize),
                );
                coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, Some(cand.trim));
                coder.sym(
                    small_key(K_MPCASE, SC_OTHER, 0, false),
                    &MPCASE_SEED[SC_OTHER],
                    Some(cand.case),
                );
                let start_ctx = first_byte_of_char_at(base, cand.l_val - 1);
                coder.suffix_encode(&cand.suffix, start_ctx);
            }
            0 => {
                let rep = reps[word as usize].as_ref().unwrap().clone();
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(0));
                coder.sym(
                    mkey(K_MAINMODE, 0, 0),
                    &[2, 2],
                    Some(rep.mode as usize),
                );
                coder.index(ST_PREFIX, &seeds.prefix, None, None, Some(rep.idx));
                coder.sym(
                    small_key(K_LPRE, SC_OTHER, 0, false),
                    &LPRE_SEED,
                    Some(rep.l_val - 1),
                );
                coder.sym(
                    small_key(K_PCASE, SC_OTHER, 0, false),
                    &PCASE_SEED[SC_OTHER],
                    Some(rep.case as usize),
                );
                let start_ctx = if rep.l_val > 0 {
                    first_byte_of_char_at(&tables.core[rep.idx], rep.l_val - 1)
                } else {
                    TERM
                };
                coder.suffix_encode(&rep.suffix, start_ctx);
            }
            _ => {
                coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, Some(1));
                coder.bytes_seq_encode(&word_to_bytes(&tok.words[word as usize]));
            }
        }
    }

    let mut st = PhraseState::new();
    let mut prev_dist: Option<usize> = None;
    let mut i = 0usize;
    while i < n {
        let (sep_sid, word) = tok.items[i];
        coder.sym(st.sep_key(), &seeds.sep, Some(sep_rank[sep_sid as usize]));
        let sep_bytes = &tok.seps[sep_sid as usize];
        let scls = sep_class(sep_bytes, i == 0);
        let mode_key = st.mode_key();

        if let Some((dist, byte_len, k)) = copies[i] {
            coder.sym(mode_key, &seeds.mode, Some(M_COPY as usize));
            coder.copy_payload_encode(prev_dist, dist, byte_len);
            prev_dist = Some(dist);
            for t in i..i + k {
                let (t_sep_sid, t_word) = tok.items[t];
                let main_rank = if main_index[t_word as usize] >= 0 {
                    Some(main_index[t_word as usize] as usize)
                } else {
                    None
                };
                let (mode, rank) =
                    word_mode_rank(main_rank, &reps[t_word as usize]);
                let s = if t == i {
                    scls
                } else {
                    sep_class(&tok.seps[t_sep_sid as usize], false)
                };
                coder.replay(&st, mode, rank, s, &seeds);
                st.advance(lower_id[t_word as usize], mode, rank);
            }
            i += k;
            continue;
        }

        let rep = &reps[word as usize];
        let (mut mode, mut cand) = assignment[word as usize].clone();
        // Per-occurrence MAINPREFIX switch by exact model cost
        // (margin 1 bit), as in DZ20D.
        if let Some(mp_cand) = &cand_map[word as usize] {
            if [M_PREFIX, M_LITERAL, M_MAIN, M_MAINPREFIX].contains(&mode) {
                let token_cost = |coder: &Coder,
                                  m: u8,
                                  cnd: Option<&Cand>|
                 -> f64 {
                    let mut cost =
                        coder.sym_cost(mode_key, &seeds.mode, m as usize);
                    match m {
                        M_PREFIX => {
                            let rep = rep.as_ref().unwrap();
                            let (bk, pk) = index_keys(
                                st.prev_id,
                                st.prevprev_id,
                                scls,
                                st.prev_rank_frequent,
                                false,
                            );
                            cost += coder.index_cost(
                                ST_PREFIX,
                                &seeds.prefix,
                                bk,
                                pk,
                                rep.idx,
                            );
                            cost += coder.sym_cost(
                                small_key(K_LPRE, scls, st.prev_coarse, false),
                                &LPRE_SEED,
                                rep.l_val - 1,
                            );
                            cost += coder.sym_cost(
                                small_key(K_PCASE, scls, st.prev_coarse, false),
                                &PCASE_SEED[scls],
                                rep.case as usize,
                            );
                            cost += coder.suffix_cost(
                                &rep.suffix,
                                first_byte_of_char_at(
                                    &tables.core[rep.idx],
                                    rep.l_val - 1,
                                ),
                            );
                        }
                        M_LITERAL => {
                            cost += coder.bytes_cost(
                                &word_to_bytes(&tok.words[word as usize]),
                                TERM,
                            );
                        }
                        M_MAIN => {
                            let (bk, pk) = index_keys(
                                st.prev_id,
                                st.prevprev_id,
                                scls,
                                st.prev_rank_frequent,
                                false,
                            );
                            cost += coder.index_cost(
                                ST_MAIN,
                                &seeds.main,
                                bk,
                                pk,
                                main_index[word as usize] as usize,
                            );
                        }
                        _ => {
                            let cnd = cnd.unwrap();
                            let (bk, pk) = index_keys(
                                st.prev_id,
                                st.prevprev_id,
                                scls,
                                st.prev_rank_frequent,
                                false,
                            );
                            cost += coder.index_cost(
                                ST_MAINPREFIX,
                                &seeds.ref_,
                                bk,
                                pk,
                                main_index[cnd.base as usize] as usize,
                            );
                            cost += coder.sym_cost(
                                mkey(K_TRIM, 0, 0),
                                &TRIM_SEED,
                                cnd.trim,
                            );
                            cost += coder.sym_cost(
                                small_key(K_MPCASE, scls, st.prev_coarse, false),
                                &MPCASE_SEED[scls],
                                cnd.case,
                            );
                            cost += coder.suffix_cost(
                                &cnd.suffix,
                                first_byte_of_char_at(
                                    &tok.words[cnd.base as usize],
                                    cnd.l_val - 1,
                                ),
                            );
                        }
                    }
                    cost
                };
                let alt: (u8, Option<Cand>) = if mode == M_MAINPREFIX {
                    (
                        if rep.is_some() { M_PREFIX } else { M_LITERAL },
                        None,
                    )
                } else {
                    (M_MAINPREFIX, Some(mp_cand.clone()))
                };
                if token_cost(&coder, alt.0, alt.1.as_ref()) + 1.0
                    < token_cost(&coder, mode, cand.as_ref())
                {
                    mode = alt.0;
                    cand = alt.1;
                    stats.per_token_switches += 1;
                }
            }
        }

        coder.sym(mode_key, &seeds.mode, Some(mode as usize));
        let rank: Option<usize> = match mode {
            M_EXACT => {
                let rep = rep.as_ref().unwrap().clone();
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                coder.index(ST_EXACT, &seeds.exact, bk, pk, Some(rep.idx));
                let lsym = if rep.l_val == 0 && rep.case == 0 {
                    0
                } else if rep.l_val == 15 {
                    1
                } else {
                    2
                };
                coder.sym(
                    small_key(K_LEXACT, scls, st.prev_coarse, false),
                    &LEXACT_SEED[scls],
                    Some(lsym),
                );
                Some(rep.idx)
            }
            M_PREFIX => {
                let rep = rep.as_ref().unwrap().clone();
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                coder.index(ST_PREFIX, &seeds.prefix, bk, pk, Some(rep.idx));
                coder.sym(
                    small_key(K_LPRE, scls, st.prev_coarse, false),
                    &LPRE_SEED,
                    Some(rep.l_val - 1),
                );
                coder.sym(
                    small_key(K_PCASE, scls, st.prev_coarse, false),
                    &PCASE_SEED[scls],
                    Some(rep.case as usize),
                );
                let start_ctx =
                    first_byte_of_char_at(&tables.core[rep.idx], rep.l_val - 1);
                coder.suffix_encode(&rep.suffix, start_ctx);
                Some(rep.idx)
            }
            M_MAIN => {
                let midx = main_index[word as usize] as usize;
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                coder.index(ST_MAIN, &seeds.main, bk, pk, Some(midx));
                Some(midx)
            }
            M_MAINPREFIX => {
                let cand = cand.clone().unwrap();
                let midx = main_index[cand.base as usize] as usize;
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                coder.index(ST_MAINPREFIX, &seeds.ref_, bk, pk, Some(midx));
                coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, Some(cand.trim));
                coder.sym(
                    small_key(K_MPCASE, scls, st.prev_coarse, false),
                    &MPCASE_SEED[scls],
                    Some(cand.case),
                );
                let start_ctx = first_byte_of_char_at(
                    &tok.words[cand.base as usize],
                    cand.l_val - 1,
                );
                coder.suffix_encode(&cand.suffix, start_ctx);
                Some(midx)
            }
            _ => {
                coder.bytes_seq_encode(&word_to_bytes(&tok.words[word as usize]));
                None
            }
        };
        st.advance(lower_id[word as usize], mode, rank);
        i += 1;
    }
    coder.sym(
        st.sep_key(),
        &seeds.sep,
        Some(sep_rank[tok.trailing_sep as usize]),
    );
    let stream = coder.enc.take().unwrap().finish();
    let mut blob = header;
    blob.extend_from_slice(&stream);
    (blob, stats)
}

// ---------------- DZ21P decode ----------------

fn decode_phrase(
    blob: &[u8],
    explicit_core: Option<&str>,
    explicit_endings: Option<&str>,
) -> Result<Vec<u8>, String> {
    let core_file = explicit_core.unwrap_or(LANGS[5].1);
    let endings_file = explicit_endings.unwrap_or(LANGS[5].2);
    let tables = Rc::new(load_tables(core_file, endings_file, 16384)?);
    let mut pos = 5usize;
    let n = read_varint(blob, &mut pos)?;
    let n_main = read_varint(blob, &mut pos)?;
    let n_seps = read_varint(blob, &mut pos)?;
    let mut coder =
        Coder::new_decoding(blob[pos..].to_vec(), tables.clone(), false);

    // Separator list in-stream, mirroring the encoder.
    let mut sep_list: Vec<Vec<u8>> = Vec::with_capacity(n_seps.min(1 << 20));
    for _ in 0..n_seps {
        let plen = coder.slot_decode(K_SEPPREFIX_SLOT, K_SEPPREFIX_MANT);
        let prefix: Vec<u8> = if plen > 0 {
            let r = coder.slot_decode(K_SEPREF_SLOT, K_SEPREF_MANT);
            let base = sep_list
                .get(r)
                .ok_or("DZ21P: separator prefix reference out of range")?;
            if plen > base.len() {
                return Err(
                    "DZ21P: separator prefix reference out of range"
                        .to_string(),
                );
            }
            base[..plen].to_vec()
        } else {
            Vec::new()
        };
        let suffix = coder.bytes_seq_decode_ctx(
            if let Some(&last) = prefix.last() {
                last as usize
            } else {
                TERM
            },
        )?;
        let mut sep = prefix;
        sep.extend_from_slice(&suffix);
        sep_list.push(sep);
    }
    let seeds = make_seeds_phrase(&tables, n_main, n_seps);

    let mut main_words: Vec<String> = Vec::with_capacity(n_main.min(1 << 20));
    for _ in 0..n_main {
        let form = coder.sym(mkey(K_MAINFORM, 0, 0), &MAINFORM_SEED, None);
        if form == 2 {
            let midx = coder.index(ST_MAIN, &seeds.main, None, None, None);
            let base = main_words
                .get(midx)
                .ok_or("main-reference index out of range")?
                .clone();
            let trim = coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, None);
            let case = coder.sym(
                small_key(K_MPCASE, SC_OTHER, 0, false),
                &MPCASE_SEED[SC_OTHER],
                None,
            );
            let l_val = char_len(&base)
                .checked_sub(trim)
                .filter(|&l| l >= 1)
                .ok_or("main-reference trim out of range")?;
            let suffix =
                coder.suffix_decode(first_byte_of_char_at(&base, l_val - 1))?;
            main_words.push(apply_mp_case(&base, l_val, &suffix, case));
        } else if form == 0 {
            let _mode = coder.sym(mkey(K_MAINMODE, 0, 0), &[2, 2], None);
            let idx = coder.index(ST_PREFIX, &seeds.prefix, None, None, None);
            let entry = tables
                .core
                .get(idx)
                .ok_or("core index out of range")?
                .clone();
            let l_val = coder.sym(
                small_key(K_LPRE, SC_OTHER, 0, false),
                &LPRE_SEED,
                None,
            ) + 1;
            if l_val > char_len(&entry) {
                return Err("prefix length out of range".to_string());
            }
            let case = coder.sym(
                small_key(K_PCASE, SC_OTHER, 0, false),
                &PCASE_SEED[SC_OTHER],
                None,
            );
            let suffix = coder
                .suffix_decode(first_byte_of_char_at(&entry, l_val - 1))?;
            let mut word = prefix_chars(&entry, l_val).to_string();
            word.push_str(&suffix);
            main_words.push(apply_pcase(word, case));
        } else {
            let data = coder.bytes_seq_decode()?;
            main_words.push(bytes_to_word(&data));
        }
    }
    // Python dict construction: a duplicate MAIN word keeps
    // its last index.
    let mut main_index: FxMap<String, usize> = FxMap::default();
    for (i, w) in main_words.iter().enumerate() {
        main_index.insert(w.clone(), i);
    }

    let mut out: Vec<u8> = Vec::new();
    let mut st = PhraseState::new();
    let mut prev_dist: Option<usize> = None;
    let mut intern: FxMap<String, u64> = FxMap::default();
    let mut intern_next = 0u64;
    let intern_lower = |word: &str,
                            intern: &mut FxMap<String, u64>,
                            next: &mut u64|
     -> u64 {
        let lower = word.to_lowercase();
        let n0 = *next;
        let id = *intern.entry(lower).or_insert(n0);
        if id == n0 {
            *next += 1;
        }
        id
    };

    let mut i = 0usize;
    while i < n {
        let sep_idx = coder.sym(st.sep_key(), &seeds.sep, None);
        let sep = sep_list
            .get(sep_idx)
            .ok_or("separator index out of range")?
            .clone();
        let scls = sep_class(&sep, i == 0);
        let mode = coder.sym(st.mode_key(), &seeds.mode, None) as u8;
        if mode == M_COPY {
            let (dist, byte_len) = coder.copy_payload_decode(prev_dist);
            prev_dist = Some(dist);
            if dist < 1 || byte_len < COPY_MIN_BYTES {
                return Err("DZ21P: copy out of range".to_string());
            }
            if byte_len > (1 << 28) {
                return Err("DZ21P: copy span too long".to_string());
            }
            out.extend_from_slice(&sep);
            if dist > out.len() {
                return Err("DZ21P: copy out of range".to_string());
            }
            let start = out.len() - dist;
            let span_start = out.len();
            for j in 0..byte_len {
                let b = out[start + j];
                out.push(b);
            }
            let span = out[span_start..].to_vec();
            let span_tok = tokenize(&span);
            if span_tok.items.is_empty()
                || !span_tok.seps[span_tok.items[0].0 as usize].is_empty()
                || !span_tok.seps[span_tok.trailing_sep as usize].is_empty()
            {
                return Err(
                    "DZ21P: copy span not on token boundaries".to_string()
                );
            }
            if i + span_tok.items.len() > n {
                return Err("DZ21P: copy overruns token count".to_string());
            }
            for (t, &(t_sep_sid, t_word)) in span_tok.items.iter().enumerate() {
                let word = &span_tok.words[t_word as usize];
                let s = if t == 0 {
                    scls
                } else {
                    sep_class(&span_tok.seps[t_sep_sid as usize], false)
                };
                let lower = word.to_lowercase();
                let rep = core_repr(&tables, word, &lower);
                let (wmode, rank) =
                    word_mode_rank(main_index.get(word).copied(), &rep);
                coder.replay(&st, wmode, rank, s, &seeds);
                let lid = intern_lower(word, &mut intern, &mut intern_next);
                st.advance(lid, wmode, rank);
            }
            i += span_tok.items.len();
            continue;
        }
        let (word, rank): (String, Option<usize>) = match mode {
            M_EXACT => {
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                let idx = coder.index(ST_EXACT, &seeds.exact, bk, pk, None);
                let lsym = coder.sym(
                    small_key(K_LEXACT, scls, st.prev_coarse, false),
                    &LEXACT_SEED[scls],
                    None,
                );
                let entry = tables
                    .core
                    .get(idx)
                    .ok_or("core index out of range")?
                    .clone();
                let word = match lsym {
                    0 => entry,
                    1 => cap_first(&entry),
                    _ => entry.to_uppercase(),
                };
                (word, Some(idx))
            }
            M_PREFIX => {
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                let idx = coder.index(ST_PREFIX, &seeds.prefix, bk, pk, None);
                let entry = tables
                    .core
                    .get(idx)
                    .ok_or("core index out of range")?
                    .clone();
                let l_val = coder.sym(
                    small_key(K_LPRE, scls, st.prev_coarse, false),
                    &LPRE_SEED,
                    None,
                ) + 1;
                if l_val > char_len(&entry) {
                    return Err("prefix length out of range".to_string());
                }
                let case = coder.sym(
                    small_key(K_PCASE, scls, st.prev_coarse, false),
                    &PCASE_SEED[scls],
                    None,
                );
                let suffix = coder.suffix_decode(first_byte_of_char_at(
                    &entry,
                    l_val - 1,
                ))?;
                let mut word = prefix_chars(&entry, l_val).to_string();
                word.push_str(&suffix);
                (apply_pcase(word, case), Some(idx))
            }
            M_MAIN => {
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                let midx = coder.index(ST_MAIN, &seeds.main, bk, pk, None);
                let word = main_words
                    .get(midx)
                    .ok_or("MAIN index out of range")?
                    .clone();
                (word, Some(midx))
            }
            M_MAINPREFIX => {
                let (bk, pk) = index_keys(
                    st.prev_id,
                    st.prevprev_id,
                    scls,
                    st.prev_rank_frequent,
                    false,
                );
                let midx =
                    coder.index(ST_MAINPREFIX, &seeds.ref_, bk, pk, None);
                let base = main_words
                    .get(midx)
                    .ok_or("MAINPREFIX index out of range")?
                    .clone();
                let trim = coder.sym(mkey(K_TRIM, 0, 0), &TRIM_SEED, None);
                let case = coder.sym(
                    small_key(K_MPCASE, scls, st.prev_coarse, false),
                    &MPCASE_SEED[scls],
                    None,
                );
                let l_val = char_len(&base)
                    .checked_sub(trim)
                    .filter(|&l| l >= 1)
                    .ok_or("MAINPREFIX trim out of range")?;
                let suffix = coder.suffix_decode(first_byte_of_char_at(
                    &base,
                    l_val - 1,
                ))?;
                (apply_mp_case(&base, l_val, &suffix, case), Some(midx))
            }
            _ => {
                let data = coder.bytes_seq_decode()?;
                (bytes_to_word(&data), None)
            }
        };
        out.extend_from_slice(&sep);
        out.extend_from_slice(&word_to_bytes(&word));
        let lid = intern_lower(&word, &mut intern, &mut intern_next);
        st.advance(lid, mode, rank);
        i += 1;
    }
    let sep_idx = coder.sym(st.sep_key(), &seeds.sep, None);
    let sep = sep_list
        .get(sep_idx)
        .ok_or("separator index out of range")?;
    out.extend_from_slice(sep);
    Ok(out)
}

/// Default chooser (pipeline23_v21.encode_bytes, 2026-12-17):
/// smallest of plain DZ20D, DZ21P (256+ bytes, the standing
/// English default candidate) and -- unless hybrid=false
/// (--no-hybrid) -- DZHYB1-wrapped brotli and zstd.  DZ wins
/// are emitted unwrapped (exactly the old chooser blob);
/// external wins carry the 7-byte DZHYB1 header and only win
/// including it, so the result is never worse than the
/// DZ-only chooser and never worse than brotli/zstd + 7.
/// With checksum, each candidate is DZ20K-wrapped first and
/// the smaller wrapped blob wins (DZ20K outermost), as in
/// Python.  Returns (blob, stats, chosen label, already
/// DZ20K-wrapped).  Tie-break: DZ20D, DZ21P, brotli, zstd.
fn encode_chooser(
    raw: &[u8],
    checksum: bool,
    hybrid: bool,
) -> Result<(Vec<u8>, PlanStats, &'static str, bool), String> {
    let tables = Rc::new(load_tables(LANGS[5].1, LANGS[5].2, 16384)?);
    let (plain, plain_stats) = encode_with_tables(raw, tables.clone());
    let mut candidates: Vec<(Vec<u8>, PlanStats, &'static str)> =
        vec![(plain, plain_stats, "DZ20D")];
    if raw.len() >= 256 {
        let (phrase, phrase_stats) =
            encode_phrase_with_tables(raw, tables.clone());
        candidates.push((phrase, phrase_stats, "DZ21P"));
    }
    if hybrid {
        candidates.push((
            wrap_hybrid(CAND_BROTLI, &brotli_compress(raw)?),
            PlanStats::default(),
            "DZHYB1/brotli",
        ));
        candidates.push((
            wrap_hybrid(CAND_ZSTD, &zstd_compress(raw)?),
            PlanStats::default(),
            "DZHYB1/zstd",
        ));
    }
    if checksum {
        candidates = candidates
            .into_iter()
            .map(|(blob, stats, magic)| {
                (wrap_checked(&blob, raw.len()), stats, magic)
            })
            .collect();
    }
    // Python min() keeps the first candidate on a tie.
    let mut best = candidates.into_iter();
    let mut chosen = best.next().unwrap();
    for cand in best {
        if cand.0.len() < chosen.0.len() {
            chosen = cand;
        }
    }
    Ok((chosen.0, chosen.1, chosen.2, checksum))
}

// ---------------- CLI ----------------

fn encode_lang(raw: &[u8], lang: usize) -> Result<(Vec<u8>, PlanStats), String> {
    let (_, core, endings) = LANGS[lang];
    let tables = Rc::new(load_tables(core, endings, 16384)?);
    let (blob, stats) = encode_with_tables(raw, tables);
    if lang == 5 {
        Ok((blob, stats))
    } else if lang == 0 {
        // en-old: plain DZ20C under the old joint pair.
        let mut out = b"DZ20C".to_vec();
        out.extend_from_slice(&blob[5..]);
        Ok((out, stats))
    } else {
        // DZ20L + language byte + v20 stream body.
        let mut out = b"DZ20L".to_vec();
        out.push(lang as u8);
        out.extend_from_slice(&blob[5..]);
        Ok((out, stats))
    }
}

fn main() {
    let mut args: Vec<String> = env::args().collect();
    let has_flag = |args: &[String], flag: &str| {
        args[2.min(args.len())..].iter().any(|a| a == flag)
    };
    let checksum = has_flag(&args, "--checksum");
    let phrase = has_flag(&args, "--phrase");
    let dz20d = has_flag(&args, "--dz20d");
    // Hybrid chooser is the default (2026-12-17);
    // --no-hybrid restores the DZ-only chooser, --hybrid is
    // the explicit spelling of the default, --brotli/--zstd
    // force one wrapped external candidate.
    let hybrid = !has_flag(&args, "--no-hybrid");
    let force_brotli = has_flag(&args, "--brotli");
    let force_zstd = has_flag(&args, "--zstd");
    args.retain(|a| {
        a != "--checksum"
            && a != "--phrase"
            && a != "--dz20d"
            && a != "--no-hybrid"
            && a != "--hybrid"
            && a != "--brotli"
            && a != "--zstd"
    });
    if args.len() < 4 || args.len() > 6 || (args[1] != "c" && args[1] != "d") {
        eprintln!(
            "usage: dz21 c [--checksum] [--no-hybrid] \
             [--phrase|--dz20d|--brotli|--zstd] <in> <out> \
             [core-file] [endings-file]\n       \
             dz21 c [--checksum] [--no-hybrid] \
             [--phrase|--dz20d|--brotli|--zstd] <in> <out> \
             [en|en-old|fr|de|de-old|tech|auto]\n       \
             dz21 d <in> <out> [core-file] [endings-file]"
        );
        exit(2);
    }
    if (checksum || phrase || dz20d || !hybrid || force_brotli
        || force_zstd)
        && args[1] != "c"
    {
        eprintln!(
            "--checksum/--phrase/--dz20d/--no-hybrid/--brotli/\
             --zstd are encode-only; decode auto-detects the \
             magic (DZHYB1/DZ21P/DZ20K/DZ20D/DZ20L/legacy)"
        );
        exit(2);
    }
    let forced = [phrase, dz20d, force_brotli, force_zstd]
        .iter()
        .filter(|f| **f)
        .count();
    if forced > 1 {
        eprintln!(
            "--phrase/--dz20d/--brotli/--zstd are mutually exclusive"
        );
        exit(2);
    }
    let (src, dst) = (PathBuf::from(&args[2]), PathBuf::from(&args[3]));
    let t0 = Instant::now();
    let result: Result<String, String> = (|| {
        if args[1] == "c" {
            let raw = fs::read(&src)
                .map_err(|e| format!("cannot read {}: {}", src.display(), e))?;
            let lang_arg = args.get(4).map(|s| s.as_str());
            // (blob, note, already DZ20K-wrapped by the chooser)
            let (blob, note, already_wrapped) = match lang_arg {
                Some("auto") => {
                    if phrase || dz20d || force_brotli || force_zstd {
                        return Err(
                            "--phrase/--dz20d/--brotli/--zstd do not \
                             combine with auto (the en auto \
                             candidate is already the hybrid \
                             chooser; --no-hybrid makes it DZ-only)"
                                .to_string(),
                        );
                    }
                    let mut best: Option<(
                        usize,
                        Vec<u8>,
                        PlanStats,
                        &'static str,
                    )> = None;
                    let mut sizes = Vec::new();
                    for lang in AUTO_LANGS {
                        // The English candidate is the hybrid
                        // chooser min(DZ20D, DZ21P, brotli+7,
                        // zstd+7) (--no-hybrid: DZ-only);
                        // fr/de/tech stay DZ20L.
                        let (blob, stats, magic) = if lang == 5 {
                            let (blob, stats, magic, _) =
                                encode_chooser(&raw, false, hybrid)?;
                            (blob, stats, magic)
                        } else {
                            let (blob, stats) = encode_lang(&raw, lang)?;
                            (blob, stats, "DZ20L")
                        };
                        // With --checksum the comparison (and
                        // the sizes note) is on wrapped sizes,
                        // as in pipeline22_v20.py.
                        let eff_len = blob.len()
                            + if checksum {
                                checked_overhead(blob.len(), raw.len())
                            } else {
                                0
                            };
                        sizes.push(format!("{}={}", LANGS[lang].0, eff_len));
                        if best.as_ref().map_or(true, |(_, b, _, _)| {
                            eff_len
                                < b.len()
                                    + if checksum {
                                        checked_overhead(b.len(), raw.len())
                                    } else {
                                        0
                                    }
                        }) {
                            best = Some((lang, blob, stats, magic));
                        }
                    }
                    let (lang, blob, stats, magic) = best.unwrap();
                    (
                        blob,
                        format!(
                            " [auto->{} ({}): {}; main {}/{} entries, \
                             {} mp forms/{} tokens, {} dropped, {} ref, \
                             {} reorder, {} switches, {} copies/{} \
                             copied tokens/{} copied bytes]",
                            LANGS[lang].0,
                            magic,
                            sizes.join(" "),
                            stats.main_entries,
                            stats.main_initial,
                            stats.mp_forms,
                            stats.mp_tokens,
                            stats.main_dropped,
                            stats.ref_entries,
                            stats.reorder_moves,
                            stats.per_token_switches,
                            stats.copies,
                            stats.copied_tokens,
                            stats.copied_bytes
                        ),
                        false,
                    )
                }
                Some(
                    name @ ("en" | "en-old" | "fr" | "de" | "de-old"
                    | "tech"),
                ) => {
                    if args.len() == 6 {
                        return Err(
                            "language argument takes no endings file"
                                .to_string(),
                        );
                    }
                    if name == "en" {
                        // Default English: hybrid chooser, as
                        // in pipeline23_v21.py; --phrase forces
                        // DZ21P, --dz20d plain DZ20D,
                        // --brotli/--zstd a wrapped external
                        // candidate, --no-hybrid DZ-only.
                        let (blob, stats, magic, wrapped) =
                        if force_brotli || force_zstd {
                            let (id, payload, label) = if force_brotli {
                                (CAND_BROTLI, brotli_compress(&raw)?,
                                 "DZHYB1/brotli")
                            } else {
                                (CAND_ZSTD, zstd_compress(&raw)?,
                                 "DZHYB1/zstd")
                            };
                            (wrap_hybrid(id, &payload),
                             PlanStats::default(), label, false)
                        } else if phrase {
                            let tables = Rc::new(load_tables(
                                LANGS[5].1,
                                LANGS[5].2,
                                16384,
                            )?);
                            let (blob, stats) =
                                encode_phrase_with_tables(&raw, tables);
                            (blob, stats, "DZ21P", false)
                        } else if dz20d {
                            let (blob, stats) = encode_lang(&raw, 5)?;
                            (blob, stats, "DZ20D", false)
                        } else {
                            encode_chooser(&raw, checksum, hybrid)?
                        };
                        (
                            blob,
                            format!(
                                " [en ({}): main {}/{} entries, {} mp \
                                 forms/{} tokens, {} dropped, {} ref, \
                                 {} reorder, {} switches, {} copies/{} \
                                 copied tokens/{} copied bytes]",
                                magic,
                                stats.main_entries,
                                stats.main_initial,
                                stats.mp_forms,
                                stats.mp_tokens,
                                stats.main_dropped,
                                stats.ref_entries,
                                stats.reorder_moves,
                                stats.per_token_switches,
                                stats.copies,
                                stats.copied_tokens,
                                stats.copied_bytes
                            ),
                            wrapped,
                        )
                    } else {
                        if phrase || dz20d || force_brotli
                            || force_zstd
                        {
                            return Err(
                                "--phrase/--dz20d/--brotli/--zstd \
                                 are English-only (fr/de/tech stay \
                                 DZ20L, en-old is DZ20C)"
                                    .to_string(),
                            );
                        }
                        let lang = LANGS
                            .iter()
                            .position(|(n, _, _)| n == &name)
                            .unwrap();
                        let (blob, stats) = encode_lang(&raw, lang)?;
                        (
                            blob,
                            format!(
                                " [{}: main {}/{} entries, {} mp \
                                 forms/{} tokens, {} dropped, {} ref, \
                                 {} reorder, {} switches]",
                                name,
                                stats.main_entries,
                                stats.main_initial,
                                stats.mp_forms,
                                stats.mp_tokens,
                                stats.main_dropped,
                                stats.ref_entries,
                                stats.reorder_moves,
                                stats.per_token_switches
                            ),
                            false,
                        )
                    }
                }
                None => {
                    // No language/table argument: English
                    // hybrid chooser (or forced candidate), as
                    // in pipeline23_v21.py.
                    let (blob, stats, magic, wrapped) =
                    if force_brotli || force_zstd {
                        let (id, payload, label) = if force_brotli {
                            (CAND_BROTLI, brotli_compress(&raw)?,
                             "DZHYB1/brotli")
                        } else {
                            (CAND_ZSTD, zstd_compress(&raw)?,
                             "DZHYB1/zstd")
                        };
                        (wrap_hybrid(id, &payload),
                         PlanStats::default(), label, false)
                    } else if phrase {
                        let tables = Rc::new(load_tables(
                            LANGS[5].1,
                            LANGS[5].2,
                            16384,
                        )?);
                        let (blob, stats) =
                            encode_phrase_with_tables(&raw, tables);
                        (blob, stats, "DZ21P", false)
                    } else if dz20d {
                        let (blob, stats) = encode_lang(&raw, 5)?;
                        (blob, stats, "DZ20D", false)
                    } else {
                        encode_chooser(&raw, checksum, hybrid)?
                    };
                    (
                        blob,
                        format!(
                            " [{}: main {}/{} entries, {} mp forms/{} \
                             tokens, {} dropped, {} ref, {} reorder, \
                             {} switches, {} copies/{} copied \
                             tokens/{} copied bytes]",
                            magic,
                            stats.main_entries,
                            stats.main_initial,
                            stats.mp_forms,
                            stats.mp_tokens,
                            stats.main_dropped,
                            stats.ref_entries,
                            stats.reorder_moves,
                            stats.per_token_switches,
                            stats.copies,
                            stats.copied_tokens,
                            stats.copied_bytes
                        ),
                        wrapped,
                    )
                }
                _ => {
                    if force_brotli || force_zstd {
                        return Err(
                            "--brotli/--zstd do not combine with \
                             explicit tables (forced external \
                             candidate needs no tables)"
                                .to_string(),
                        );
                    }
                    // Explicit core/endings tables: DZ20D stream
                    // under those tables, or DZ21P with --phrase
                    // (decode then needs the same tables named).
                    // Hybrid candidates are not tried here:
                    // explicit tables force the DZ stream.
                    let core = lang_arg.unwrap();
                    let endings =
                        args.get(5).map(|s| s.as_str()).unwrap_or(LANGS[5].2);
                    let tables = Rc::new(load_tables(core, endings, 16384)?);
                    let (blob, stats) = if phrase {
                        encode_phrase_with_tables(&raw, tables)
                    } else {
                        encode_with_tables(&raw, tables)
                    };
                    (
                        blob,
                        format!(
                            " [{}: main {}/{} entries, {} mp forms/{} \
                             tokens, {} dropped, {} ref, {} reorder, \
                             {} switches, {} copies/{} copied \
                             tokens/{} copied bytes]",
                            if phrase { "DZ21P" } else { "DZ20D" },
                            stats.main_entries,
                            stats.main_initial,
                            stats.mp_forms,
                            stats.mp_tokens,
                            stats.main_dropped,
                            stats.ref_entries,
                            stats.reorder_moves,
                            stats.per_token_switches,
                            stats.copies,
                            stats.copied_tokens,
                            stats.copied_bytes
                        ),
                        false,
                    )
                }
            };
            // --checksum wraps the finished blob, whatever its
            // inner magic (the chooser already wrapped each
            // candidate before picking, as in Python).
            let blob = if checksum && !already_wrapped {
                wrap_checked(&blob, raw.len())
            } else {
                blob
            };
            fs::write(&dst, &blob)
                .map_err(|e| format!("cannot write {}: {}", dst.display(), e))?;
            Ok(format!(
                "{} -> {}: {} -> {} bytes ({:.1}%) in {:.2}s{}",
                src.display(),
                dst.display(),
                raw.len(),
                blob.len(),
                100.0 * blob.len() as f64 / raw.len().max(1) as f64,
                t0.elapsed().as_secs_f64(),
                note
            ))
        } else {
            let blob = fs::read(&src)
                .map_err(|e| format!("cannot read {}: {}", src.display(), e))?;
            let raw = decode_blob(
                &blob,
                args.get(4).map(|s| s.as_str()),
                args.get(5).map(|s| s.as_str()),
            )?;
            fs::write(&dst, &raw)
                .map_err(|e| format!("cannot write {}: {}", dst.display(), e))?;
            Ok(format!(
                "{} -> {}: decoded {} bytes in {:.2}s",
                src.display(),
                dst.display(),
                raw.len(),
                t0.elapsed().as_secs_f64()
            ))
        }
    })();
    match result {
        Ok(msg) => println!("{}", msg),
        Err(e) => {
            eprintln!("dz21: {}", e);
            exit(1);
        }
    }
}
