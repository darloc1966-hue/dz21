#!/usr/bin/env python3
"""Checksum wrapper for v20 blobs (2026-12-16, compression list
item 6): error detection around an unchanged inner blob.

Plain v20 (DZ20C/DZ20L and the legacy magics) has no integrity
check: one flipped byte in the arithmetic stream decodes to
wrong text, silently.  This wrapper adds one without touching
the inner format, so plain blobs keep their exact bytes and
keep decoding, and a wrapped blob's payload is byte-identical
to the plain blob for the same text.

Format (magic DZ20K, K = checK):

    b"DZ20K"                magic, 5 bytes
    varint payload_len      bytes of inner blob that follow
    varint original_len     bytes the inner blob decodes to
    crc32, 4 bytes LE       CRC-32 (IEEE 802.3, the gzip/zlib
                            polynomial) over everything before
                            it -- magic + both varints as
                            stored -- plus the payload
    payload                 the complete inner blob, with its
                            own magic (DZ20C, DZ20L, ...)

Varints are the codec's usual unsigned LEB128, but read
strictly here: canonical form only, at most 10 bytes, value
< 2**64 (matching the Rust port's u64).  Overhead is
5 + len(varint payload_len) + len(varint original_len) + 4:
11 bytes minimum (small texts), 15 bytes on A Christmas Carol
(46,373 -> 46,388, +0.032%).

Why CRC-32 and not something stronger: the job is detecting
accidental corruption, and CRC-32 provably catches every
single-byte error, every burst of <= 32 bits, and every
1/2/3-bit error at any realistic length; a random multi-byte
corruption slips through with probability 2**-32, the same
assurance gzip/PNG/ZIP have relied on for decades.  It is NOT
authentication -- anyone can recompute a CRC, and a truncated
SHA-256 would be equally recomputable, so a cryptographic hash
buys nothing against tampering without a key.  If archival
paranoia ever wants 64 bits, that is a new magic beside this
one, not a change to it; DZ20K blobs would keep decoding.

Why two length fields, when the CRC already covers the
payload: payload_len makes truncation and trailing garbage
fail before any decoding, with expected-vs-actual numbers in
the error; original_len is checked after decoding, so even a
payload that passes CRC but decodes wrong (wrong shared
core/endings tables, decoder bug) fails loudly instead of
returning wrong text, and the expected output size is known
up front.  Both varints are inside the CRC, so corrupting a
length field is itself detected (a payload_len change also
trips the exact-length check first).

Verification order on decode: magic, strict varints, exact
payload length, CRC -- all before the inner decoder runs --
then inner decode, then original_len.  Every failure raises
ChecksumError (a ValueError) with a plain message; no partial
or wrong text is ever returned.

pipeline22_v20.py wires this in: encode takes checksum=False
by default (plain output byte-identical to before), the CLI
takes --checksum on encode, and decode_bytes auto-detects
DZ20K.  rust-v20/dz20 does the same and produces
byte-identical wrapped blobs.  This module itself is
codec-agnostic: it wraps/unwraps any payload bytes.
"""

import binascii

MAGIC = b"DZ20K"
_CRC_LEN = 4
_MAX_VARINT_BYTES = 10          # ceil(64 / 7)
_MAX_VALUE = 1 << 64


class ChecksumError(ValueError):
    """A DZ20K blob is corrupt, truncated, or inconsistent.

    Subclasses ValueError so existing decode error handling
    (which already expects ValueError for bad magics) catches
    it without change."""


def _varint(n):
    if not 0 <= n < _MAX_VALUE:
        raise ValueError(f"length {n} does not fit the DZ20K header")
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(buf, pos, what):
    """Strict LEB128: canonical, <= 10 bytes, value < 2**64."""
    start = pos
    n = shift = 0
    while True:
        if pos >= len(buf):
            raise ChecksumError(
                f"truncated DZ20K header: {what} length missing "
                f"(blob is {len(buf)} bytes)")
        if pos - start >= _MAX_VARINT_BYTES:
            raise ChecksumError(
                f"corrupt DZ20K header: {what} length varint "
                f"longer than {_MAX_VARINT_BYTES} bytes")
        b = buf[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            break
        shift += 7
    if n >= _MAX_VALUE or _varint(n) != buf[start:pos]:
        raise ChecksumError(
            f"corrupt DZ20K header: non-canonical {what} length")
    return n, pos


def overhead(payload_len, original_len):
    """Header bytes wrap_blob adds for these lengths."""
    return (len(MAGIC) + len(_varint(payload_len))
            + len(_varint(original_len)) + _CRC_LEN)


def is_checked(blob):
    return blob[:len(MAGIC)] == MAGIC


def wrap_blob(payload, original_len):
    """Wrap a complete inner blob (any magic) in DZ20K.

    original_len is the byte length the payload decodes to;
    it is stored and checked on decode."""
    header = MAGIC + _varint(len(payload)) + _varint(original_len)
    crc = binascii.crc32(payload, binascii.crc32(header)) & 0xFFFFFFFF
    return header + crc.to_bytes(_CRC_LEN, "little") + payload


def unwrap_blob(blob):
    """Verify a DZ20K blob and return (payload, original_len).

    Raises ChecksumError on any inconsistency; the payload is
    returned only after length and CRC both check out."""
    if not is_checked(blob):
        raise ChecksumError("not a DZ20K (checksummed) blob")
    pos = len(MAGIC)
    payload_len, pos = _read_varint(blob, pos, "payload")
    original_len, pos = _read_varint(blob, pos, "original")
    header = blob[:pos]
    if len(blob) < pos + _CRC_LEN:
        raise ChecksumError(
            f"truncated DZ20K blob: header promises "
            f"{payload_len} payload bytes but the blob ends "
            f"inside the checksum ({len(blob)} bytes total)")
    stored_crc = int.from_bytes(blob[pos:pos + _CRC_LEN], "little")
    payload = blob[pos + _CRC_LEN:]
    if len(payload) != payload_len:
        kind = "truncated" if len(payload) < payload_len \
            else "trailing garbage after"
        raise ChecksumError(
            f"{kind} DZ20K blob: header says {payload_len} "
            f"payload bytes, {len(payload)} present")
    actual_crc = binascii.crc32(
        payload, binascii.crc32(header)) & 0xFFFFFFFF
    if actual_crc != stored_crc:
        raise ChecksumError(
            f"DZ20K checksum mismatch: stored CRC-32 "
            f"{stored_crc:08x}, computed {actual_crc:08x} -- "
            f"the blob is corrupt, not decoding it")
    return payload, original_len


def check_decoded(raw, original_len):
    """Post-decode length check (wrong tables / decoder bug)."""
    if len(raw) != original_len:
        raise ChecksumError(
            f"DZ20K length mismatch: header says the text is "
            f"{original_len} bytes, decoding produced "
            f"{len(raw)} -- wrong core/endings tables?")
    return raw
