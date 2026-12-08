"""SQLite 存储：文件表 + 分块表 + 向量 BLOB。"""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
from array import array
from dataclasses import dataclass
from pathlib import Path

from .config import SCHEMA_VERSION

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    id         INTEGER PRIMARY KEY,
    path       TEXT NOT NULL UNIQUE,
    mtime      REAL NOT NULL,
    size       INTEGER NOT NULL,
    sha        TEXT NOT NULL,
    suffix     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    n_chunks   INTEGER NOT NULL,
    chars      INTEGER NOT NULL,
    indexed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id         INTEGER PRIMARY KEY,
    file_id    INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    ord        INTEGER NOT NULL,
    start      INTEGER NOT NULL,
    end        INTEGER NOT NULL,
    line_start INTEGER NOT NULL,
    line_end   INTEGER NOT NULL,
    text       TEXT NOT NULL,
    vec        BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_id);
CREATE INDEX IF NOT EXISTS idx_files_suffix ON files(suffix);
"""


@dataclass
class FileRow:
    id: int
    path: str
    mtime: float
    size: int
    sha: str
    suffix: str
    kind: str
    n_chunks: int
    chars: int
    indexed_at: float


@dataclass
class ChunkRow:
    id: int
    file_id: int
    path: str
    ord: int
    start: int
    end: int
    line_start: int
    line_end: int
    text: str


class Index:
    def __init__(self, path: Path, shared: bool = False) -> None:
        """shared=True 时允许跨线程共用连接（网页服务的多线程请求）。"""
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.path), check_same_thread=not shared)
        self._lock = threading.RLock() if shared else None
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(SCHEMA)
        self.con.commit()

    # ------------------------------------------------------------ meta

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def _guard(self):
        return self._lock if self._lock is not None else contextlib.nullcontext()

    def set_meta(self, key: str, value: str) -> None:
        with self._guard():
            self.con.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def check_compatible(self, embedder_name: str, dim: int) -> str | None:
        """返回不兼容的原因；None 表示可以继续用现有索引。"""
        empty = self.chunk_count() == 0
        meta_dim = self.get_meta("dim")
        meta_emb = self.get_meta("embedder")
        schema = self.get_meta("schema_version")
        if schema is None or empty:
            # 空库没有可失效的数据，直接把元数据改成本次使用的嵌入器
            self.set_meta("schema_version", str(SCHEMA_VERSION))
            self.set_meta("dim", str(dim))
            self.set_meta("embedder", embedder_name)
            return None
        if int(schema) != SCHEMA_VERSION:
            return f"索引结构版本不同（{schema} → {SCHEMA_VERSION}），需要重建"
        if meta_dim and int(meta_dim) != dim:
            return f"向量维度不同（索引 {meta_dim} 维，当前 {dim} 维），需要重建"
        if meta_emb and meta_emb != embedder_name:
            return f"嵌入器不同（索引 {meta_emb}，当前 {embedder_name}），需要重建"
        return None

    # ------------------------------------------------------------ files

    def files(self) -> list[FileRow]:
        rows = self.con.execute("SELECT * FROM files").fetchall()
        return [FileRow(**dict(r)) for r in rows]

    def get_file(self, path: str) -> FileRow | None:
        row = self.con.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
        return FileRow(**dict(row)) if row else None

    def upsert_file(
        self,
        path: str,
        mtime: float,
        size: int,
        sha: str,
        suffix: str,
        kind: str,
        chars: int,
        chunks: list[tuple[int, int, int, int, int, str, array]],
    ) -> None:
        with self._guard():
            self._upsert_file_locked(path, mtime, size, sha, suffix, kind, chars, chunks)

    def _upsert_file_locked(self, path, mtime, size, sha, suffix, kind, chars, chunks) -> None:
        cur = self.con.execute("SELECT id FROM files WHERE path=?", (path,))
        row = cur.fetchone()
        now = time.time()
        if row:
            file_id = row["id"]
            self.con.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))
            self.con.execute(
                "UPDATE files SET mtime=?, size=?, sha=?, suffix=?, kind=?, n_chunks=?, "
                "chars=?, indexed_at=? WHERE id=?",
                (mtime, size, sha, suffix, kind, len(chunks), chars, now, file_id),
            )
        else:
            cur = self.con.execute(
                "INSERT INTO files(path, mtime, size, sha, suffix, kind, n_chunks, chars, indexed_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (path, mtime, size, sha, suffix, kind, len(chunks), chars, now),
            )
            file_id = int(cur.lastrowid)
        self.con.executemany(
            "INSERT INTO chunks(file_id, ord, start, end, line_start, line_end, text, vec) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [
                (file_id, ord_, start, end, ls, le, text, vec.tobytes())
                for (ord_, start, end, ls, le, text, vec) in chunks
            ],
        )
        self.con.commit()

    def remove_file(self, path: str) -> bool:
        with self._guard():
            row = self.con.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()
            if not row:
                return False
            self.con.execute("DELETE FROM files WHERE id=?", (row["id"],))
            self.con.commit()
            return True

    # ------------------------------------------------------------ chunks

    def iter_vectors(
        self,
        batch: int = 2000,
        suffixes: set[str] | None = None,
        under: str | None = None,
    ):
        sql = "SELECT c.id AS cid, c.vec AS vec FROM chunks c JOIN files f ON f.id=c.file_id WHERE 1=1"
        params: list[object] = []
        if suffixes:
            sql += f" AND f.suffix IN ({','.join('?' * len(suffixes))})"
            params.extend(sorted(suffixes))
        if under:
            # 注意：Windows 路径全是反斜杠，不能用 ESCAPE '\\'（会和路径冲突）
            sql += " AND f.path LIKE ?"
            params.append(under + "%")
        sql += " ORDER BY c.id"
        cur = self.con.execute(sql, params)
        while True:
            rows = cur.fetchmany(batch)
            if not rows:
                break
            for r in rows:
                yield r["cid"], array("f", bytes(r["vec"]))  # float32 解包

    def chunk_rows(self, ids: list[int]) -> list[ChunkRow]:
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        rows = self.con.execute(
            f"SELECT c.*, f.path AS path FROM chunks c JOIN files f ON f.id=c.file_id WHERE c.id IN ({marks})",
            ids,
        ).fetchall()
        return [
            ChunkRow(
                id=r["id"], file_id=r["file_id"], path=r["path"], ord=r["ord"],
                start=r["start"], end=r["end"], line_start=r["line_start"],
                line_end=r["line_end"], text=r["text"],
            )
            for r in rows
        ]

    def chunk_count(self) -> int:
        return int(self.con.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"])

    def stats(self) -> dict:
        files = self.con.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(chars),0) AS chars, MAX(indexed_at) AS last FROM files"
        ).fetchone()
        chunks = self.con.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()
        suffix_rows = self.con.execute(
            "SELECT suffix, COUNT(*) AS n FROM files GROUP BY suffix ORDER BY n DESC"
        ).fetchall()
        dirs: dict[str, int] = {}
        for r in self.con.execute("SELECT path FROM files").fetchall():
            parent = str(Path(r["path"]).parent)
            dirs[parent] = dirs.get(parent, 0) + 1
        top_dirs = sorted(dirs.items(), key=lambda kv: -kv[1])[:8]
        size = sum(
            p.stat().st_size
            for p in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm"))
            if p.exists()
        )
        return {
            "files": files["n"],
            "chunks": chunks["n"],
            "chars": files["chars"],
            "last_indexed": files["last"],
            "db_bytes": size,
            "suffixes": [(r["suffix"], r["n"]) for r in suffix_rows],
            "top_dirs": top_dirs,
            "embedder": self.get_meta("embedder", "-"),
            "dim": self.get_meta("dim", "-"),
        }

    def clear(self) -> None:
        self.con.executescript("DELETE FROM chunks; DELETE FROM files;")
        self.con.commit()

    def close(self) -> None:
        try:
            self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        self.con.close()
