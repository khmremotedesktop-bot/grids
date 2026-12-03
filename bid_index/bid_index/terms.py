"""Keyword matching shared by the scanner (counting in the body) and the classifier (title / path).

Counts are keyed by the flattened spelling (upper case, '-' / '_' / spaces -> one space): 'HOOK-UP' -> 'HOOK UP'.
English terms match as whole words, case-insensitive ('SIS' does not match 'ANALYSIS', 'I/O' and 'F&G' work).
Korean terms match as plain substrings (Korean words take particles: 계장설비, 계장은 ...).
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

HANGUL = re.compile(r"[가-힣]")


def flat(t: str) -> str:
    return re.sub(r"[\s\-_]+", " ", str(t).upper()).strip()


class Matcher:
    def __init__(self, terms):
        self.canon = {}
        for t in terms:
            if str(t).strip():
                self.canon.setdefault(flat(t), str(t).upper())
        keys = sorted(self.canon, key=len, reverse=True)
        en = [t for t in keys if not HANGUL.search(t)]
        self.ko = [t for t in keys if HANGUL.search(t)]
        self.re = re.compile(r"(?<![A-Z0-9])(" + "|".join(re.escape(t).replace(r"\ ", r"[\s\-_]+") for t in en)
                             + r")(?![A-Z0-9])") if en else None

    def count(self, text: str) -> Counter:
        c = Counter()
        if not text:
            return c
        up = text.upper()
        if self.re:
            for m in self.re.finditer(up):
                k = flat(m.group(1))
                c[k] += 1
        for t in self.ko:
            n = up.count(t)
            if n:
                c[t] += n
        return c

    def find(self, text: str) -> set:
        return set(self.count(text))


def all_terms(codes: dict) -> list[str]:
    out = []
    for grp in ("disciplines", "doctypes"):
        for v in codes.get(grp, {}).values():
            out += v.get("title", [])
    for v in codes.get("inst_terms", {}).values():
        out += v
    return out


@lru_cache(maxsize=8)
def _cached(key: tuple) -> Matcher:
    return Matcher(key)


def matcher(terms) -> Matcher:
    return _cached(tuple(sorted({str(t).upper() for t in terms})))


def inst_weights(codes: dict) -> dict:
    w = {}
    for k, terms in codes.get("inst_terms", {}).items():
        for t in terms:
            w[flat(t)] = max(w.get(flat(t), 0), int(k))
    return w


def inst_score(kw: dict, codes: dict) -> int:
    """Weighted count of instrumentation words (each word counted at most 10 times, so one long table of
    'CONTROL' does not make an electrical spec 'core instrumentation')."""
    w = inst_weights(codes)
    return sum(w[t] * min(n, 10) for t, n in kw.items() if t in w)
