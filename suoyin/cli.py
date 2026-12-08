"""命令行入口：index / search / stats / watch / serve / clear。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import APP_NAME, APP_SUBTITLE, __version__
from .config import KIND_LABELS, MAX_FILE_BYTES, default_db_path
from .embed import make_embedder
from .indexer import IndexReport, index_paths
from .search import Hit, timed_search
from .store import Index

ACCENT = (14, 124, 102)
DIM = (120, 122, 118)
FAINT = (152, 154, 150)


def _enable_ansi() -> bool:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                return False
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
            return True
        except Exception:
            return False
    return True


class Style:
    def __init__(self, enabled: bool) -> None:
        self.on = enabled

    def _wrap(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.on else text

    def accent(self, text: str) -> str:
        r, g, b = ACCENT
        return self._wrap(text, f"38;2;{r};{g};{b}")

    def bold_accent(self, text: str) -> str:
        r, g, b = ACCENT
        return self._wrap(text, f"1;38;2;{r};{g};{b}")

    def dim(self, text: str) -> str:
        r, g, b = DIM
        return self._wrap(text, f"38;2;{r};{g};{b}")

    def faint(self, text: str) -> str:
        r, g, b = FAINT
        return self._wrap(text, f"38;2;{r};{g};{b}")

    def bold(self, text: str) -> str:
        return self._wrap(text, "1")

    def mark(self, text: str) -> str:
        return self._wrap(text, "1;7")


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def time_ago(ts: float | None) -> str:
    if not ts:
        return "从未"
    delta = max(0.0, time.time() - ts)
    if delta < 60:
        return f"{delta:.0f} 秒前"
    if delta < 3600:
        return f"{delta / 60:.0f} 分钟前"
    if delta < 86400:
        return f"{delta / 3600:.1f} 小时前"
    return f"{delta / 86400:.0f} 天前"


def short_path(path: str, base: Path) -> str:
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return path


def kind_of(path: str) -> tuple[str, str]:
    suffix = Path(path).suffix.lower()
    return suffix, KIND_LABELS.get(suffix, suffix.lstrip(".").upper() or "文件")


# ---------------------------------------------------------------- index


def cmd_index(args: argparse.Namespace, st: Style) -> int:
    roots = [Path(p).resolve() for p in (args.paths or [os.getcwd()])]
    for root in roots:
        if not root.exists():
            print(f"目录不存在：{root}", file=sys.stderr)
            return 2

    index = Index(Path(args.db))
    embedder = make_embedder(args.embedder)
    problem = index.check_compatible(embedder.name, embedder.dim)
    if problem:
        print(f"⚠ {problem}；请加 --rebuild 重建。", file=sys.stderr)
        if not args.rebuild:
            index.close()
            return 3
        index.clear()

    print(st.bold_accent(f"{APP_NAME} · 建索引"))
    for root in roots:
        print(st.dim(f"  {root}"))

    verbose = args.verbose
    counters = {"added": 0, "updated": 0, "removed": 0, "failed": 0, "skipped": 0}

    def progress(event: dict) -> None:
        kind = event.get("kind")
        if kind in counters:
            counters[kind] += 1
        if verbose and kind in ("added", "updated", "failed", "removed"):
            mark = {"added": "+", "updated": "~", "failed": "!", "removed": "-"}[kind]
            extra = f" · {event.get('chunks')} 段" if event.get("chunks") else ""
            message = event.get("message", "")
            print(f"  {st.accent(mark)} {event['path']}{st.faint(extra)}{st.dim('  ' + message) if message else ''}")
        elif not verbose and sys.stdout.isatty():
            sys.stdout.write(f"\r  扫描中… {counters['added'] + counters['updated']} 个文件已入库")
            sys.stdout.flush()

    report: IndexReport = index_paths(
        index,
        roots,
        embedder,
        max_bytes=args.max_size,
        progress=progress,
        force=args.rebuild,
    )
    if not verbose and sys.stdout.isatty():
        sys.stdout.write("\r" + " " * 48 + "\r")

    stats = index.stats()
    print()
    print(
        f"  {st.accent('✓')} 新增 {report.added} · 更新 {report.updated} · "
        f"未变 {report.unchanged} · 移除 {report.removed} · 跳过 {report.skipped} · 失败 {len(report.failed)}"
    )
    print(
        st.dim(
            f"  {report.scanned} 个文件 · 入库 {report.chunks} 段 · {human_size(report.chars)} 文本 · "
            f"{report.seconds:.2f} s"
        )
    )
    print(
        st.faint(
            f"  索引库 {short_path(str(index.path), Path.cwd())} · 共 {stats['files']} 文件 / "
            f"{stats['chunks']} 段 · {human_size(stats['db_bytes'])}"
        )
    )
    for path, message in report.failed[:5]:
        print(st.dim(f"  ! {short_path(path, Path.cwd())}：{message}"))
    index.close()
    return 0


# ---------------------------------------------------------------- search


def _render_hit(hit: Hit, rank: int, st: Style, base: Path, explain: bool) -> None:
    _suffix, kind = kind_of(hit.path)
    loc = f"{short_path(hit.path, base)}:{hit.chunk.line_start}-{hit.chunk.line_end}"
    print(f" {st.dim(f'{rank:>2}')}  {st.bold(hit.name)}  {st.faint(kind)}  {st.accent(f'{hit.score:.2f}')}")
    print(f"     {st.faint(loc)}")
    snippet = hit.snippet.replace("\n", " ")
    if hit.spans:
        out = []
        cursor = 0
        for s, e in hit.spans:
            if s < cursor:
                continue
            out.append(snippet[cursor:s])
            out.append(st.mark(snippet[s:e]))
            cursor = e
        out.append(snippet[cursor:])
        snippet = "".join(out)
    print(f"     {snippet}")
    if explain:
        print(st.faint(f"     cos={hit.cos:.3f} lex={hit.lex:.3f} score={hit.score:.3f}"))
    print()


def cmd_search(args: argparse.Namespace, st: Style) -> int:
    index_path = Path(args.db)
    if not index_path.exists():
        print("还没有索引。先运行：python suoyin.py index <目录>", file=sys.stderr)
        return 2
    index = Index(index_path)
    embedder = make_embedder(args.embedder)
    problem = index.check_compatible(embedder.name, embedder.dim)
    if problem:
        print(f"⚠ {problem}", file=sys.stderr)
        index.close()
        return 3

    suffixes = None
    if args.suffix:
        suffixes = {"." + s.strip().lstrip(".") for s in args.suffix.split(",") if s.strip()}
    under = str(Path(args.under).resolve()) if args.under else None

    hits, elapsed = timed_search(
        index,
        args.query,
        embedder,
        limit=args.limit,
        suffixes=suffixes,
        under=under,
        per_file=args.per_file,
    )

    if args.json:
        payload = [
            {
                "rank": i,
                "score": round(h.score, 4),
                "cos": round(h.cos, 4),
                "lex": round(h.lex, 4),
                "path": h.path,
                "name": h.name,
                "line_start": h.chunk.line_start,
                "line_end": h.chunk.line_end,
                "snippet": h.snippet,
                "text": h.chunk.text,
            }
            for i, h in enumerate(hits, 1)
        ]
        print(
            json.dumps(
                {"query": args.query, "elapsed_ms": round(elapsed * 1000, 1), "hits": payload},
                ensure_ascii=False,
                indent=2,
            )
        )
        index.close()
        return 0

    base = Path(args.base or os.getcwd())
    print()
    print(f" {st.bold_accent('「' + args.query + '」')}   {st.faint(f'{index.chunk_count()} 段 · {elapsed * 1000:.0f} ms')}")
    print()
    if not hits:
        print(st.dim("  没有匹配。试试更短的关键词，或先 index 更多目录。"))
        index.close()
        return 1
    for i, hit in enumerate(hits, 1):
        _render_hit(hit, i, st, base, args.explain)

    if args.open and hits and hasattr(os, "startfile"):
        os.startfile(hits[0].path)
    index.close()
    return 0


# ---------------------------------------------------------------- stats


def cmd_stats(args: argparse.Namespace, st: Style) -> int:
    index_path = Path(args.db)
    if not index_path.exists():
        print("还没有索引。先运行：python suoyin.py index <目录>", file=sys.stderr)
        return 2
    index = Index(index_path)
    stats = index.stats()
    print()
    print(f" {st.bold_accent(APP_NAME)} {st.dim('· ' + APP_SUBTITLE)}")
    print()
    print(f"  文件      {st.accent(str(stats['files']))}")
    print(f"  分块      {st.accent(str(stats['chunks']))}")
    print(f"  文本量    {human_size(stats['chars'])}")
    print(f"  索引库    {short_path(str(index_path), Path.cwd())} ({human_size(stats['db_bytes'])})")
    print(f"  嵌入器    {stats['embedder']} · {stats['dim']} 维")
    print(f"  更新于    {time_ago(stats['last_indexed'])}")
    if stats["suffixes"]:
        print()
        print(st.dim("  文件类型"))
        for suffix, count in stats["suffixes"][:10]:
            label = suffix or "(无后缀)"
            print(f"    {st.accent(f'{label:<10}')} {count}")
    if stats["top_dirs"]:
        print()
        print(st.dim("  主要目录"))
        for path, count in stats["top_dirs"]:
            print(f"    {count:>4}  {path}")
    print()
    index.close()
    return 0


# ---------------------------------------------------------------- watch


def cmd_watch(args: argparse.Namespace, st: Style) -> int:
    roots = [Path(p).resolve() for p in (args.paths or [os.getcwd()])]
    index = Index(Path(args.db))
    embedder = make_embedder(args.embedder)
    print(st.bold_accent("监听中") + st.dim(f" · 每 {args.interval:.0f} 秒检查一次 · Ctrl+C 退出"))
    try:
        while True:
            report = index_paths(index, roots, embedder, max_bytes=args.max_size, prune=True)
            if report.added or report.updated or report.removed:
                stamp = time.strftime("%H:%M:%S")
                print(
                    st.dim(stamp)
                    + f"  {st.accent('+')}{report.added} {st.accent('~')}{report.updated} "
                    + f"{st.faint('-')}{report.removed}  {st.faint(f'{report.chunks} 段 / {report.seconds:.1f}s')}"
                )
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(st.dim("已停止监听"))
    finally:
        index.close()
    return 0


# ---------------------------------------------------------------- clear / serve


def cmd_clear(args: argparse.Namespace, st: Style) -> int:
    db = Path(args.db)
    if not db.exists():
        print("索引本来就不存在。")
        return 0
    if not args.yes:
        answer = input(f"删除索引 {db} ？[y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("已取消")
            return 1
    index = Index(db)
    index.clear()
    index.close()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db) + suffix)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    print(st.accent("✓") + " 索引已清空")
    return 0


def cmd_serve(args: argparse.Namespace, st: Style) -> int:
    from .server import run_server

    return run_server(Path(args.db), args.host, args.port, embedder_spec=args.embedder)


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="suoyin",
        description=f"{APP_NAME} · {APP_SUBTITLE}（Python 原型）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python suoyin.py index E:\\文档             建索引（增量）
  python suoyin.py search "二维码 BOM"        语义 + 词面混合检索
  python suoyin.py search "部署 docker" -n 5 --json
  python suoyin.py stats                      看索引概况
  python suoyin.py watch E:\\文档              监听目录变化（原型轮询）
  python suoyin.py serve --port 8765          浏览器界面（三栏）
""",
    )
    parser.add_argument("--db", default=str(default_db_path()), help="索引库路径（默认 .suoyin/index.db）")
    parser.add_argument("--embedder", default="auto", help="auto | hash | st[:模型] | http:URL[:模型]")
    parser.add_argument("--no-color", action="store_true", help="关闭彩色输出")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", aliases=["i"], help="扫描并建立/更新索引")
    p_index.add_argument("paths", nargs="*", help="要索引的目录或文件（默认当前目录）")
    p_index.add_argument("--max-size", type=int, default=MAX_FILE_BYTES, help="单文件大小上限（字节）")
    p_index.add_argument("--rebuild", action="store_true", help="清空后完整重建")
    p_index.add_argument("-v", "--verbose", action="store_true", help="逐个文件打印")
    p_index.set_defaults(func=cmd_index)

    p_search = sub.add_parser("search", aliases=["s"], help="搜索")
    p_search.add_argument("query", help="查询内容（自然语言也行）")
    p_search.add_argument("-n", "--limit", type=int, default=10, help="返回条数")
    p_search.add_argument("--suffix", help="只看这些扩展名，逗号分隔，如 py,md")
    p_search.add_argument("--under", help="只看这个路径下的文件")
    p_search.add_argument("--per-file", type=int, default=1, help="同一文件最多几条")
    p_search.add_argument("--json", action="store_true", help="输出 JSON")
    p_search.add_argument("--explain", action="store_true", help="显示打分细节")
    p_search.add_argument("--open", action="store_true", help="用默认程序打开第一条")
    p_search.add_argument("--base", help="路径显示的基准目录")
    p_search.set_defaults(func=cmd_search)

    p_stats = sub.add_parser("stats", help="索引概况")
    p_stats.set_defaults(func=cmd_stats)

    p_watch = sub.add_parser("watch", help="轮询监听目录并增量更新")
    p_watch.add_argument("paths", nargs="*", help="要监听的目录（默认当前目录）")
    p_watch.add_argument("--interval", type=float, default=3.0, help="轮询间隔（秒）")
    p_watch.add_argument("--max-size", type=int, default=MAX_FILE_BYTES)
    p_watch.set_defaults(func=cmd_watch)

    p_serve = sub.add_parser("serve", help="启动本地网页界面")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.set_defaults(func=cmd_serve)

    p_clear = sub.add_parser("clear", help="清空索引")
    p_clear.add_argument("-y", "--yes", action="store_true", help="不再确认")
    p_clear.set_defaults(func=cmd_clear)

    return parser


GLOBAL_VALUE_FLAGS = {"--db", "--embedder"}
GLOBAL_BOOL_FLAGS = {"--no-color"}


def _normalize_argv(argv: list[str]) -> list[str]:
    """允许 --db / --embedder / --no-color 写在子命令后面。"""
    head: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(argv):
        item = argv[i]
        if item in GLOBAL_VALUE_FLAGS and i + 1 < len(argv):
            head.extend([item, argv[i + 1]])
            i += 2
            continue
        if any(item.startswith(flag + "=") for flag in GLOBAL_VALUE_FLAGS) or item in GLOBAL_BOOL_FLAGS:
            head.append(item)
            i += 1
            continue
        rest.append(item)
        i += 1
    return head + rest


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass
    raw = sys.argv[1:] if argv is None else list(argv)
    parser = build_parser()
    args = parser.parse_args(_normalize_argv(raw))
    st = Style(_enable_ansi() and not args.no_color)
    try:
        return int(args.func(args, st) or 0)
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
