"""扫描目录、增量建索引。"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import extract as extract_mod
from .chunk import chunk_text
from .config import EXCLUDED_DIRS, EXCLUDED_FILE_SUFFIXES, MAX_FILE_BYTES
from .embed import Embedder
from .store import Index

Progress = Callable[[dict], None]


@dataclass
class IndexReport:
    scanned: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    chunks: int = 0
    chars: int = 0
    seconds: float = 0.0

    def merge(self, other: "IndexReport") -> None:
        self.scanned += other.scanned
        self.added += other.added
        self.updated += other.updated
        self.unchanged += other.unchanged
        self.removed += other.removed
        self.skipped += other.skipped
        self.failed.extend(other.failed)
        self.chunks += other.chunks
        self.chars += other.chars


def walk_files(roots: Iterable[Path]) -> Iterable[Path]:
    seen: set[str] = set()
    for root in roots:
        root = Path(root)
        if root.is_file():
            key = str(root.resolve()).lower()
            if key not in seen:
                seen.add(key)
                yield root
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS and not d.startswith(".")]
            for name in filenames:
                path = Path(dirpath) / name
                suffix = path.suffix.lower()
                if suffix in EXCLUDED_FILE_SUFFIXES:
                    continue
                if name.startswith("~$") or name.endswith(".tmp"):
                    continue
                key = str(path).lower()
                if key in seen:
                    continue
                seen.add(key)
                yield path


def _sha1(path: Path, limit: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha1()
    remaining = limit
    with path.open("rb") as fh:
        while remaining > 0:
            block = fh.read(min(65536, remaining))
            if not block:
                break
            remaining -= len(block)
            h.update(block)
    return h.hexdigest()


def index_paths(
    index: Index,
    roots: list[Path],
    embedder: Embedder,
    max_bytes: int = MAX_FILE_BYTES,
    progress: Progress | None = None,
    force: bool = False,
    prune: bool = True,
) -> IndexReport:
    t0 = time.perf_counter()
    report = IndexReport()
    roots = [Path(r) for r in roots]
    seen_paths: set[str] = set()

    def emit(**event) -> None:
        if progress:
            progress(event)

    for path in walk_files(roots):
        report.scanned += 1
        path_str = str(path.resolve())
        seen_paths.add(path_str)
        try:
            stat = path.stat()
        except OSError as exc:
            report.failed.append((path_str, str(exc)))
            emit(kind="failed", path=path_str, message=str(exc))
            continue

        existing = index.get_file(path_str)
        if existing and not force and abs(existing.mtime - stat.st_mtime) < 1e-6 and existing.size == stat.st_size:
            report.unchanged += 1
            emit(kind="unchanged", path=path_str)
            continue

        try:
            result = extract_mod.extract(path, max_bytes=max_bytes)
        except extract_mod.UnsupportedFile as exc:
            report.skipped += 1
            emit(kind="skipped", path=path_str, message=str(exc))
            continue
        except Exception as exc:  # 解析器自身异常不应打断整轮扫描
            report.failed.append((path_str, f"{type(exc).__name__}: {exc}"))
            emit(kind="failed", path=path_str, message=str(exc))
            continue

        try:
            chunks = chunk_text(result.text)
        except Exception as exc:
            report.failed.append((path_str, f"切块失败：{exc}"))
            continue
        if not chunks:
            report.skipped += 1
            continue

        vectors = embedder.embed([c.text for c in chunks])
        payload = [
            (c.ord, c.start, c.end, c.line_start, c.line_end, c.text, vec)
            for c, vec in zip(chunks, vectors)
        ]
        sha = _sha1(path)
        try:
            index.upsert_file(
                path=path_str,
                mtime=stat.st_mtime,
                size=stat.st_size,
                sha=sha,
                suffix=result.suffix,
                kind=result.kind,
                chars=len(result.text),
                chunks=payload,
            )
        except Exception as exc:
            report.failed.append((path_str, f"写入索引失败：{exc}"))
            emit(kind="failed", path=path_str, message=str(exc))
            continue

        if existing:
            report.updated += 1
            emit(kind="updated", path=path_str, chunks=len(chunks), kind_label=result.kind)
        else:
            report.added += 1
            emit(kind="added", path=path_str, chunks=len(chunks), kind_label=result.kind)
        report.chunks += len(chunks)
        report.chars += len(result.text)

    if prune:
        for root in roots:
            root_str = str(root.resolve())
            for row in index.files():
                if not row.path.startswith(root_str):
                    continue
                if row.path in seen_paths:
                    continue
                if not Path(row.path).exists():
                    index.remove_file(row.path)
                    report.removed += 1
                    emit(kind="removed", path=row.path)

    report.seconds = time.perf_counter() - t0
    index.set_meta("last_index_at", str(time.time()))
    index.set_meta("embedder", getattr(embedder, "name", "?"))
    index.set_meta("dim", str(getattr(embedder, "dim", 0)))
    return report
