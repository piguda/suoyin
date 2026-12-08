"""召回率对比：同一份语料、同一套查询，换不同嵌入器跑一遍。

用法:
  python tools/eval_recall.py --embedders hash st:Qwen/Qwen3-Embedding-0.6B
  python tools/eval_recall.py --embedders hash --pure-cosine
  python tools/eval_recall.py --check-labels          # 只校验标注是否正确

指标: Recall@1/3/5、MRR@10、目标文件首次出现的名次。
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from suoyin.embed import make_embedder  # noqa: E402
from suoyin.extract import UnsupportedFile, extract  # noqa: E402
from suoyin.indexer import index_paths  # noqa: E402
from suoyin.search import search  # noqa: E402
from suoyin.store import Index  # noqa: E402

EVAL_DIR = ROOT / ".eval"


@dataclass
class Query:
    id: str
    category: str
    query: str
    target: str
    witness: str = ""


@dataclass
class EmbedderResult:
    spec: str
    name: str
    dim: int
    index_seconds: float
    files: int
    chunks: int
    ranks: list[int | None] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)
    by_id: dict[str, int | None] = field(default_factory=dict)

    def recall(self, k: int) -> float:
        hits = sum(1 for r in self.ranks if r is not None and r <= k)
        return hits / len(self.ranks) if self.ranks else 0.0

    def mrr(self, cap: int = 10) -> float:
        total = 0.0
        for r in self.ranks:
            if r is not None and r <= cap:
                total += 1.0 / r
        return total / len(self.ranks) if self.ranks else 0.0

    def median_rank(self) -> float:
        found = [r for r in self.ranks if r is not None]
        return statistics.median(found) if found else float("nan")


def load_corpus(path: Path) -> list[Path]:
    spec = json.loads(path.read_text(encoding="utf-8"))
    paths = []
    for item in spec["paths"]:
        p = Path(item)
        if not p.is_absolute():
            p = ROOT / p
        paths.append(p)
    return paths


def load_queries(path: Path) -> list[Query]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Query(**q) for q in data["queries"]]


def check_labels(queries: list[Query], corpus: list[Path]) -> int:
    """确认 witness 只出现在目标文件里，避免用错标签算召回。"""
    from suoyin.indexer import walk_files

    texts: dict[str, str] = {}
    for path in walk_files(corpus):
        try:
            texts[path.name] = extract(path).text
        except UnsupportedFile:
            continue
        except Exception:
            continue

    missing_target = 0
    ambiguous = 0
    for q in queries:
        if q.target not in texts:
            print(f"  ! {q.id}: 目标文件不在语料里：{q.target}")
            missing_target += 1
            continue
        if not q.witness:
            continue
        owners = [name for name, text in texts.items() if q.witness in text]
        if q.target not in owners:
            print(f"  ! {q.id}: witness 不在目标文件里：{q.witness!r} → {owners[:3]}")
            missing_target += 1
        elif len(owners) > 1:
            print(f"  ~ {q.id}: witness 同时出现在多个文件 {owners[:4]}（标签可能歧义）")
            ambiguous += 1

    print(f"  语料 {len(texts)} 个文件 · 查询 {len(queries)} 条 · 标签异常 {missing_target} · 歧义 {ambiguous}")
    return 1 if missing_target else 0


def build_index(db: Path, corpus: list[Path], embedder, verbose: bool, reuse: bool = False) -> tuple[float, int, int]:
    if reuse and db.exists():
        index = Index(db)
        reason = index.check_compatible(getattr(embedder, "name", ""), int(getattr(embedder, "dim", 0)))
        if reason is None and index.chunk_count() > 0:
            chunks = index.chunk_count()
            files = int(index.stats().get("files", 0) or 0)
            index.close()
            if verbose:
                print(f"    复用已有索引：{files} 文件 / {chunks} 段")
            return 0.0, files, chunks
        index.close()
        if verbose:
            print(f"    复用失败（{reason or '索引为空'}），重建")
    if db.exists():
        db.unlink()
    index = Index(db)
    started = time.perf_counter()
    report = index_paths(index, corpus, embedder, progress=None)
    elapsed = time.perf_counter() - started
    chunks = index.chunk_count()
    index.close()
    if verbose:
        print(f"    索引：{report.scanned} 文件 / {chunks} 段 / {elapsed:.1f}s / {len(report.failed)} 失败")
    return elapsed, report.scanned, chunks


def run_embedder(
    spec: str,
    corpus: list[Path],
    queries: list[Query],
    pure_cosine: bool,
    verbose: bool,
    reuse: bool = False,
) -> tuple[EmbedderResult, list[dict]]:
    slug = spec.replace(":", "_").replace("/", "_").replace("\\", "_").replace(".", "_")[:60]
    db = EVAL_DIR / f"index_{slug}.db"
    embedder = make_embedder(spec)
    t0 = time.perf_counter()
    elapsed, files, chunks = build_index(db, corpus, embedder, verbose, reuse=reuse)
    print(f"  {spec}: 建索引 {elapsed:.1f}s（{files} 文件 / {chunks} 段），模型就绪 {time.perf_counter() - t0:.1f}s")

    index = Index(db)
    result = EmbedderResult(
        spec=spec,
        name=getattr(embedder, "name", "?"),
        dim=int(getattr(embedder, "dim", 0)),
        index_seconds=elapsed,
        files=files,
        chunks=chunks,
    )
    details = []
    for q in queries:
        started = time.perf_counter()
        hits = search(
            index,
            q.query,
            embedder,
            limit=10,
            per_file=10,  # 评测不限制同文件条数，避免人为压掉目标
            cos_weight=1.0 if pure_cosine else 0.74,
            lex_weight=0.0 if pure_cosine else 0.26,
        )
        result.latencies.append(time.perf_counter() - started)
        rank = None
        for i, hit in enumerate(hits, 1):
            if hit.name == q.target:
                rank = i
                break
        result.ranks.append(rank)
        result.by_id[q.id] = rank
        details.append(
            {
                "id": q.id,
                "query": q.query,
                "target": q.target,
                "rank": rank,
                "top5": [h.name for h in hits[:5]],
            }
        )
    index.close()
    return result, details


def fmt_rank(rank: int | None) -> str:
    return "—" if rank is None else str(rank)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="索引本 · 召回率对比")
    parser.add_argument("--corpus", default=str(ROOT / "eval" / "corpus.json"))
    parser.add_argument("--queries", default=str(ROOT / "eval" / "queries.json"))
    parser.add_argument("--embedders", nargs="+", default=["hash"])
    parser.add_argument("--pure-cosine", action="store_true", help="只用余弦排序，关掉词面加权")
    parser.add_argument("--reuse", action="store_true", help="复用 .eval 下已有的同嵌入器索引，不重新嵌入")
    parser.add_argument("--check-labels", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "eval" / "results.json"))
    args = parser.parse_args(argv)

    corpus = load_corpus(Path(args.corpus))
    queries = load_queries(Path(args.queries))
    print(f"语料 {len(corpus)} 个路径 · 查询 {len(queries)} 条 · 排序={'纯余弦' if args.pure_cosine else '混合'}")

    if args.check_labels:
        return check_labels(queries, corpus)

    EVAL_DIR.mkdir(exist_ok=True)
    results: list[EmbedderResult] = []
    all_details: dict[str, list[dict]] = {}
    for spec in args.embedders:
        res, details = run_embedder(spec, corpus, queries, args.pure_cosine, verbose=True, reuse=args.reuse)
        results.append(res)
        all_details[spec] = details

    print()
    header = f"{'嵌入器':<34}{'R@1':>7}{'R@3':>7}{'R@5':>7}{'MRR':>7}{'中位名次':>9}{'查询 ms':>9}"
    print(header)
    print("-" * len(header))
    for r in results:
        ms = statistics.median(r.latencies) * 1000
        med = r.median_rank()
        print(
            f"{r.spec:<34}{r.recall(1):>7.2f}{r.recall(3):>7.2f}{r.recall(5):>7.2f}"
            f"{r.mrr():>7.2f}{med:>9.1f}{ms:>9.0f}"
        )

    for category in ("semantic", "lexical"):
        ids = [q.id for q in queries if q.category == category]
        if not ids:
            continue
        print()
        print(f"[{category}] {len(ids)} 条")
        for r in results:
            ranks = [r.by_id[i] for i in ids]
            r1 = sum(1 for x in ranks if x is not None and x <= 1) / len(ranks)
            r5 = sum(1 for x in ranks if x is not None and x <= 5) / len(ranks)
            print(f"  {r.spec:<32} R@1 {r1:.2f}  R@5 {r5:.2f}")

    if len(results) > 1:
        base = results[0]
        print()
        print(f"逐条对比（{results[0].spec} → {results[-1].spec}）")
        for q in queries:
            a = base.by_id.get(q.id)
            b = results[-1].by_id.get(q.id)
            if a == b:
                continue
            mark = "↑" if (b is not None and (a is None or b < a)) else "↓"
            print(f"  {mark} {q.id} {q.query[:26]:<28} {fmt_rank(a):>3} → {fmt_rank(b):>3}  ({q.target})")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pure_cosine": args.pure_cosine,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "queries": [q.__dict__ for q in queries],
        "results": [
            {
                "spec": r.spec,
                "embedder": r.name,
                "dim": r.dim,
                "files": r.files,
                "chunks": r.chunks,
                "index_seconds": round(r.index_seconds, 2),
                "recall@1": round(r.recall(1), 4),
                "recall@3": round(r.recall(3), 4),
                "recall@5": round(r.recall(5), 4),
                "mrr@10": round(r.mrr(), 4),
                "median_latency_ms": round(statistics.median(r.latencies) * 1000, 1),
                "per_query": all_details[r.spec],
            }
            for r in results
        ],
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    print(f"结果写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
