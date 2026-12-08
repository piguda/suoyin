"""检索：向量余弦 + 词面命中加权的混合排序。"""

from __future__ import annotations

import heapq
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .embed import Embedder, query_terms
from .store import ChunkRow, Index

try:  # numpy 只是加速，没有也能跑
    import numpy as _np
except Exception:  # pragma: no cover
    _np = None

SNIPPET_WIDTH = 160
_WS = re.compile(r"\s+")


@dataclass
class Hit:
    score: float
    cos: float
    lex: float
    chunk: ChunkRow
    snippet: str
    spans: list[tuple[int, int]] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.chunk.path

    @property
    def name(self) -> str:
        return Path(self.chunk.path).name


def _dot_numpy(q, vecs):
    qa = _np.frombuffer(q.tobytes(), dtype=_np.float32)
    arr = _np.frombuffer(vecs, dtype=_np.float32)
    return _np.dot(arr, qa)


def _top_scores(index: Index, qvec, limit: int, suffixes, under) -> list[tuple[int, float]]:
    """流式扫描所有分块向量，保留分数最高的若干块。"""
    heap: list[tuple[float, int]] = []
    if _np is not None:
        q = _np.frombuffer(qvec.tobytes(), dtype=_np.float32)
        for cid, vec in index.iter_vectors(suffixes=suffixes, under=under):
            score = float(_np.dot(_np.frombuffer(vec.tobytes(), dtype=_np.float32), q))
            if len(heap) < limit:
                heapq.heappush(heap, (score, cid))
            elif score > heap[0][0]:
                heapq.heapreplace(heap, (score, cid))
    else:
        for cid, vec in index.iter_vectors(suffixes=suffixes, under=under):
            score = sum(a * b for a, b in zip(vec, qvec))
            if len(heap) < limit:
                heapq.heappush(heap, (score, cid))
            elif score > heap[0][0]:
                heapq.heapreplace(heap, (score, cid))
    return sorted(heap, reverse=True)


def _lex_score(text: str, words: set[str], grams: set[str], phrase: str) -> float:
    lowered = text.lower()
    total = len(words) + len(grams)
    if not total:
        return 0.0
    hit = sum(1 for w in words if w in lowered) + sum(1 for g in grams if g in lowered)
    coverage = hit / total
    phrase_bonus = 1.0 if phrase.strip() and phrase.strip() in _WS.sub(" ", lowered) else 0.0
    return 0.62 * coverage + 0.38 * phrase_bonus


def _find_all(haystack: str, needle: str) -> list[int]:
    out: list[int] = []
    if not needle:
        return out
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            return out
        out.append(idx)
        start = idx + len(needle)


def make_snippet(text: str, words: set[str], grams: set[str], width: int = SNIPPET_WIDTH) -> tuple[str, list[tuple[int, int]]]:
    """挑一个命中最多词的面包屑窗口，并给出高亮区间（相对 snippet）。"""
    flat = _WS.sub(" ", text.strip())
    if not flat:
        return "", []

    terms = sorted(words | grams, key=len, reverse=True)
    hits: list[tuple[int, str]] = []
    for term in terms:
        for pos in _find_all(flat, term):
            hits.append((pos, term))
    if not hits:
        cut = flat[:width]
        return (cut + "…") if len(flat) > width else cut, []

    hits.sort()
    best_start = 0
    best_count = -1
    best_terms = 0
    for i, (pos, _) in enumerate(hits):
        start = max(0, pos - width // 4)
        end = start + width
        window = [t for p, t in hits if start <= p < end]
        distinct = len(set(window))
        if (distinct, len(window)) > (best_terms, best_count):
            best_terms, best_count, best_start = distinct, len(window), start

    start = best_start
    end = min(len(flat), start + width)
    if end - start < width // 2 and start > 0:
        start = max(0, end - width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    body = flat[start:end]

    spans: list[tuple[int, int]] = []
    for term in terms:
        for pos in _find_all(body, term):
            spans.append((pos + len(prefix), pos + len(prefix) + len(term)))
    spans = _merge_spans(spans)
    return prefix + body + suffix, spans


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    spans.sort()
    out = [spans[0]]
    for s, e in spans[1:]:
        ls, le = out[-1]
        if s <= le:
            out[-1] = (ls, max(le, e))
        else:
            out.append((s, e))
    return out


def search(
    index: Index,
    query: str,
    embedder: Embedder,
    limit: int = 10,
    suffixes: set[str] | None = None,
    under: str | None = None,
    per_file: int = 1,
    candidates: int | None = None,
    min_cos: float = 0.12,
    cos_weight: float = 0.74,
    lex_weight: float = 0.26,
) -> list[Hit]:
    query = query.strip()
    if not query:
        return []
    words, grams, phrase_lower = query_terms(query)
    qvec = embedder.embed_query(query)

    pool = candidates or max(limit * 12, 80)
    ranked = _top_scores(index, qvec, pool, suffixes, under)
    if not ranked:
        return []

    ids = [cid for _, cid in ranked]
    cos_map = {cid: max(0.0, score) for score, cid in ranked}
    rows = index.chunk_rows(ids)
    hits: list[Hit] = []
    for row in rows:
        cos = cos_map.get(row.id, 0.0)
        lex = _lex_score(row.text, words, grams, phrase_lower)
        # 过滤纯噪声：既没有词面命中、余弦也很弱的块
        if lex <= 0.0 and cos < min_cos:
            continue
        score = cos_weight * cos + lex_weight * lex
        snippet, spans = make_snippet(row.text, words, grams)
        hits.append(Hit(score=score, cos=cos, lex=lex, chunk=row, snippet=snippet, spans=spans))

    hits.sort(key=lambda h: (-h.score, h.path, h.chunk.ord))

    # 同一文件最多 per_file 段，避免一个文件刷屏
    per_file_count: dict[str, int] = {}
    picked: list[Hit] = []
    for hit in hits:
        if per_file_count.get(hit.path, 0) >= per_file:
            continue
        per_file_count[hit.path] = per_file_count.get(hit.path, 0) + 1
        picked.append(hit)
        if len(picked) >= limit:
            break
    return picked


def timed_search(index: Index, query: str, embedder: Embedder, **kwargs) -> tuple[list[Hit], float]:
    t0 = time.perf_counter()
    hits = search(index, query, embedder, **kwargs)
    return hits, time.perf_counter() - t0
