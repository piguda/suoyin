"""把长文本切成语义上还算完整的块。

策略：先按空行分段；超长段落再按句子切；然后把句子贪心装进 <= size 的窗口，
相邻窗口之间保留 overlap 个字符的尾巴，避免答案正好跨在切缝上。
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from .config import CHUNK_MIN, CHUNK_OVERLAP, CHUNK_SIZE

_SENTENCE_END = re.compile(r"[。！？；!?;]|\n|\.(?=\s|$)")
_PARA_SPLIT = re.compile(r"\n[ \t]*\n+")
_SPACE_RUN = re.compile(r"[ \t\u3000]{2,}")


@dataclass
class Chunk:
    ord: int
    start: int
    end: int
    text: str
    line_start: int
    line_end: int


class _LineMap:
    def __init__(self, text: str) -> None:
        self.breaks = [i for i, ch in enumerate(text) if ch == "\n"]

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self.breaks, max(0, offset - 1)) + 1


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _SPACE_RUN.sub(" ", text)
    return text.strip("\n")


def _segments(text: str) -> list[tuple[int, int]]:
    """把文本切成若干 (start, end) 片段：段落优先，过长再按句子。"""
    spans: list[tuple[int, int]] = []
    cursor = 0
    para_bounds = [(m.start(), m.end()) for m in _PARA_SPLIT.finditer(text)]
    pieces: list[tuple[int, int]] = []
    for ps, pe in para_bounds:
        if ps > cursor:
            pieces.append((cursor, ps))
        cursor = pe
    if cursor < len(text):
        pieces.append((cursor, len(text)))

    for ps, pe in pieces:
        if pe - ps <= CHUNK_SIZE:
            spans.append((ps, pe))
            continue
        last = ps
        for m in _SENTENCE_END.finditer(text, ps, pe):
            cut = m.end()
            if cut - last >= CHUNK_SIZE // 2 or cut - ps > CHUNK_SIZE:
                spans.append((last, cut))
                last = cut
        if pe - last > 0:
            # 剩余部分若仍超长，硬切
            while pe - last > CHUNK_SIZE:
                spans.append((last, last + CHUNK_SIZE))
                last += CHUNK_SIZE
            spans.append((last, pe))
    return spans


def chunk_text(
    text: str,
    size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[Chunk]:
    text = normalize(text)
    if not text:
        return []

    lmap = _LineMap(text)
    spans = _segments(text)

    raw: list[tuple[int, int]] = []
    cur_start: int | None = None
    cur_end = 0
    for s, e in spans:
        if cur_start is None:
            cur_start, cur_end = s, e
            continue
        if e - cur_start <= size:
            cur_end = e
        else:
            raw.append((cur_start, cur_end))
            # 新块从上一块尾部（overlap）开始，但不早于当前片段起点
            cur_start = max(s, cur_end - overlap)
            cur_end = e
    if cur_start is not None:
        raw.append((cur_start, cur_end))

    chunks: list[Chunk] = []
    for s, e in raw:
        body = text[s:e].strip()
        if not body:
            continue
        lead = len(text[s:e]) - len(text[s:e].lstrip())
        start = s + lead
        end = start + len(body)
        chunks.append(
            Chunk(
                ord=len(chunks),
                start=start,
                end=end,
                text=body,
                line_start=lmap.line_of(start),
                line_end=lmap.line_of(end - 1),
            )
        )

    # 收尾清理：小于 CHUNK_MIN 的碎片并进前一块
    merged: list[Chunk] = []
    for ch in chunks:
        if merged and len(ch.text) < CHUNK_MIN:
            prev = merged[-1]
            prev.end = max(prev.end, ch.end)
            prev.text = text[prev.start:prev.end].strip()
            prev.line_end = max(prev.line_end, ch.line_end)
            continue
        merged.append(ch)
    if len(merged) > 1 and len(merged[0].text) < CHUNK_MIN:
        first = merged.pop(0)
        merged[0].start = min(first.start, merged[0].start)
        merged[0].text = text[merged[0].start:merged[0].end].strip()
        merged[0].line_start = min(first.line_start, merged[0].line_start)

    for i, ch in enumerate(merged):
        ch.ord = i
    return merged
