#!/usr/bin/env python3
"""Hybrid chooser wrapper DZHYB1 (2026-12-17, approved).

The DZ21P/DZ20D chooser wins on English prose and loses on
structured/numeric/code text (independent-test/results-ws3.md:
247,179 vs brotli 197,480 on 12 unseen files).  The hybrid
chooser therefore also tries brotli and zstd as candidates and
keeps the smallest blob, so the default encode is never worse
than the best single candidate (accounting for wrapper
overhead, below).

Wrapper format (7 bytes overhead):

    b"DZHYB1"     magic, 6 bytes
    candidate id  1 byte:
                    0 = DZ21P blob   (payload is a complete blob)
                    1 = DZ20D blob   (payload is a complete blob)
                    2 = brotli stream (quality 11, lgwin 22,
                                       generic mode, one-shot)
                    3 = zstd frame   (level 19, one-shot
                                       ZSTD_compress, content
                                       size in frame header,
                                       no checksum)
    payload       candidate bytes, to end of blob

Encoder policy (pipeline23_v21.encode_bytes, Rust dz21
encode_chooser -- identical): DZ candidates are emitted
*unwrapped* when they win, so a DZ win costs exactly the old
chooser blob (Carol stays 43,600, no +7).  Brotli/zstd
candidates are emitted wrapped, and only win when
len(payload) + 7 beats the best DZ blob.  The guarantee is
therefore

    output <= min(DZ20D, DZ21P, brotli + 7, zstd + 7)

i.e. never worse than the old DZ chooser, and never worse
than brotli/zstd plus the 7-byte wrapper.  Ids 0/1 exist so a
forced/all-wrapped form is representable and decodable; the
default encoder does not emit them.  Ties prefer DZ, then
brotli, then zstd (candidate order).

Checksum composition: DZ20K is always the outermost wrapper.
With --checksum each candidate is DZ20K-wrapped before the
chooser picks, so a brotli win is DZ20K(DZHYB1|2|brotli) and
a DZ win is DZ20K(DZ21P) exactly as before.  Decode unwraps
DZ20K (length + CRC verified before any inner decoding),
then dispatches DZHYB1.  DZHYB1 around a DZ20K blob is not
emitted; ids 0/1 payloads are decoded recursively, so it
would still read, but it is not a canonical form.

Implementations: Python uses the `brotli` module (same
libbrotli 1.1.0, byte-identical output to the C one-shot
encoder at quality 11 / lgwin 22 / generic -- verified) and
ctypes on the system libzstd.so.1 (no zstandard module on
this VM; the zstd CLI frame differs by its 4-byte checksum,
so the CLI is not used).  Rust dz21 FFI-links the same
libraries (static libbrotlienc/dec/common, shared
libzstd.so.1; see rust-v21/build.rs), so hybrid blobs are
byte-identical Python <-> Rust.
"""

import ctypes
import ctypes.util

MAGIC = b"DZHYB1"
OVERHEAD = len(MAGIC) + 1  # 7

CAND_DZ21P = 0
CAND_DZ20D = 1
CAND_BROTLI = 2
CAND_ZSTD = 3
CAND_NAMES = {0: "DZ21P", 1: "DZ20D", 2: "brotli", 3: "zstd"}

BROTLI_QUALITY = 11
BROTLI_LGWIN = 22
ZSTD_LEVEL = 19


class HybridError(ValueError):
    """A DZHYB1 blob is corrupt or names an unknown candidate."""


def is_hybrid(blob):
    return blob[:len(MAGIC)] == MAGIC


def wrap(candidate_id, payload):
    if candidate_id not in CAND_NAMES:
        raise HybridError(f"unknown DZHYB1 candidate id {candidate_id}")
    return MAGIC + bytes([candidate_id]) + payload


def unwrap(blob):
    """Return (candidate_id, payload); strict about the header."""
    if not is_hybrid(blob):
        raise HybridError("not a DZHYB1 (hybrid) blob")
    if len(blob) < OVERHEAD:
        raise HybridError(
            f"truncated DZHYB1 header: {len(blob)} bytes, "
            f"need {OVERHEAD}")
    candidate_id = blob[len(MAGIC)]
    if candidate_id not in CAND_NAMES:
        raise HybridError(
            f"unknown DZHYB1 candidate id {candidate_id} "
            f"(known: 0=DZ21P 1=DZ20D 2=brotli 3=zstd)")
    return candidate_id, blob[OVERHEAD:]


# ---------------- brotli (python-brotli == libbrotli) -----------

def brotli_compress(raw):
    import brotli
    if not raw:
        # Canonical empty stream: the C one-shot encoder
        # (BrotliEncoderCompress, Rust dz21) emits b"\x06"
        # for empty input, python-brotli emits b";" (the
        # lgwin-22 header).  Both decode to b""; DZHYB1
        # canonicalizes to the C byte so blobs stay
        # byte-identical Python <-> Rust.  Non-empty inputs
        # are byte-identical already (verified 1..64 B sweep
        # plus the corpus/books in test_hybrid.py).
        return b"\x06"
    return brotli.compress(raw, quality=BROTLI_QUALITY,
                           lgwin=BROTLI_LGWIN,
                           mode=brotli.MODE_GENERIC)


def brotli_decompress(payload):
    import brotli
    try:
        return brotli.decompress(payload)
    except Exception as e:
        raise HybridError(f"corrupt brotli payload in DZHYB1: {e}")


# ---------------- zstd (ctypes on system libzstd) ---------------

_zstd = None


def _libzstd():
    global _zstd
    if _zstd is None:
        name = ctypes.util.find_library("zstd") or "libzstd.so.1"
        lib = ctypes.CDLL(name)
        lib.ZSTD_compressBound.restype = ctypes.c_size_t
        lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
        lib.ZSTD_compress.restype = ctypes.c_size_t
        lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                      ctypes.c_void_p, ctypes.c_size_t,
                                      ctypes.c_int]
        lib.ZSTD_decompress.restype = ctypes.c_size_t
        lib.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                        ctypes.c_void_p, ctypes.c_size_t]
        lib.ZSTD_getFrameContentSize.restype = ctypes.c_ulonglong
        lib.ZSTD_getFrameContentSize.argtypes = [ctypes.c_void_p,
                                                 ctypes.c_size_t]
        lib.ZSTD_isError.restype = ctypes.c_uint
        lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
        lib.ZSTD_getErrorName.restype = ctypes.c_char_p
        lib.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
        _zstd = lib
    return _zstd


def _zstd_check(lib, code, what):
    if lib.ZSTD_isError(code):
        msg = lib.ZSTD_getErrorName(code).decode("utf-8", "replace")
        raise HybridError(f"zstd {what} failed: {msg}")
    return code


def zstd_compress(raw):
    """One-shot ZSTD_compress at level 19.  The frame carries
    the content size and no checksum -- exactly what the Rust
    FFI encoder emits (the zstd CLI adds a 4-byte checksum and
    is not byte-identical)."""
    lib = _libzstd()
    cap = lib.ZSTD_compressBound(len(raw))
    out = ctypes.create_string_buffer(cap)
    src = ctypes.create_string_buffer(raw, len(raw)) if raw \
        else ctypes.create_string_buffer(1)
    n = _zstd_check(lib, lib.ZSTD_compress(out, cap, src, len(raw),
                                           ZSTD_LEVEL), "compress")
    return out.raw[:n]


# ZSTD_CONTENTSIZE_UNKNOWN / _ERROR sentinels (zstd.h).
_ZSTD_CONTENTSIZE_UNKNOWN = (1 << 64) - 1
_ZSTD_CONTENTSIZE_ERROR = (1 << 64) - 2


def zstd_decompress(payload):
    lib = _libzstd()
    src = ctypes.create_string_buffer(payload, len(payload)) \
        if payload else ctypes.create_string_buffer(1)
    size = lib.ZSTD_getFrameContentSize(src, len(payload))
    if size == _ZSTD_CONTENTSIZE_ERROR:
        raise HybridError("corrupt zstd payload in DZHYB1: "
                          "bad frame header")
    if size == _ZSTD_CONTENTSIZE_UNKNOWN:
        raise HybridError("zstd payload in DZHYB1 has no content "
                          "size in its frame header (not a "
                          "one-shot DZHYB1 zstd candidate)")
    out = ctypes.create_string_buffer(max(size, 1))
    n = _zstd_check(lib, lib.ZSTD_decompress(out, size, src,
                                             len(payload)),
                    "decompress")
    if n != size:
        raise HybridError(
            f"zstd payload in DZHYB1 decoded to {n} bytes, "
            f"frame header says {size}")
    return out.raw[:n]
