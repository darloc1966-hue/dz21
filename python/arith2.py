#!/usr/bin/env python3
"""Multi-model adaptive arithmetic coding.

Same coder as pipeline5 (32-bit range, E1/E2/E3 renormalization,
Fenwick-tree frequency models, rescale at 2^15), but many named
models share one arithmetic stream. Each symbol is coded under
a model chosen by the caller, so a grammar-driven stream (a
dictionary block, an order-1 tag stream) can switch alphabets
symbol by symbol. The decoder mirrors the same model sequence,
which the grammar makes deterministic.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pipeline5 import TOP, HALF, Q1, Q3, Model


class MultiEncoder:
    def __init__(self):
        self.models = {}
        self.out = bytearray()
        self.bitbuf = 0
        self.bitcnt = 0
        self.low = 0
        self.high = TOP - 1
        self.pending = 0

    def _model(self, key, size):
        m = self.models.get(key)
        if m is None:
            m = Model(size)
            self.models[key] = m
        return m

    def _emit(self, bit):
        for b in [bit] + [1 - bit] * self.pending:
            self.bitbuf = (self.bitbuf << 1) | b
            self.bitcnt += 1
            if self.bitcnt == 8:
                self.out.append(self.bitbuf)
                self.bitbuf, self.bitcnt = 0, 0
        self.pending = 0

    def encode(self, key, sym, size):
        model = self._model(key, size)
        total = model.fenwick.total
        cum_lo = model.fenwick.prefix(sym)
        cum_hi = cum_lo + model.counts[sym]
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
        model.update(sym)

    def finish(self):
        self.pending += 1
        self._emit(0 if self.low < Q1 else 1)
        if self.bitcnt:
            self.out.append(self.bitbuf << (8 - self.bitcnt))
        return bytes(self.out)


class MultiDecoder:
    def __init__(self, data):
        self.data = data
        self.models = {}
        self.pos = 0
        self.value = 0
        for _ in range(32):
            self.value = (self.value << 1) | self._next_bit()
        self.low = 0
        self.high = TOP - 1

    def _model(self, key, size):
        m = self.models.get(key)
        if m is None:
            m = Model(size)
            self.models[key] = m
        return m

    def _next_bit(self):
        byte = self.data[self.pos >> 3] if (self.pos >> 3) < len(self.data) else 0
        b = (byte >> (7 - (self.pos & 7))) & 1
        self.pos += 1
        return b

    def decode(self, key, size):
        model = self._model(key, size)
        total = model.fenwick.total
        rng = self.high - self.low + 1
        cum = ((self.value - self.low + 1) * total - 1) // rng
        sym = model.fenwick.find(cum)
        cum_lo = model.fenwick.prefix(sym)
        cum_hi = cum_lo + model.counts[sym]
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
            self.value = ((self.value << 1) & (TOP - 1)) | self._next_bit()
        model.update(sym)
        return sym
