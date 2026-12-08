"""不依赖 pytest 的冒烟测试：python tests/test_smoke.py"""

from __future__ import annotations

import contextlib
import json
import shutil
import sys
from uuid import uuid4
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from suoyin.chunk import chunk_text  # noqa: E402
from suoyin.embed import HashEmbedder, make_embedder, query_terms  # noqa: E402
from suoyin.extract import extract, UnsupportedFile  # noqa: E402
from suoyin.indexer import index_paths  # noqa: E402
from suoyin.search import search  # noqa: E402
from suoyin.store import Index  # noqa: E402

CASES: list[tuple[str, callable]] = []
_TMP_ROOT = ROOT / ".test-tmp"


@contextlib.contextmanager
def temp_dir():
    """沙箱里 mkdtemp 会建出写不进去的目录，这里用普通 mkdir。"""
    _TMP_ROOT.mkdir(exist_ok=True)
    path = _TMP_ROOT / f"t{uuid4().hex[:10]}"
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def case(fn):
    CASES.append((fn.__name__, fn))
    return fn


def check(cond, message: str) -> None:
    if not cond:
        raise AssertionError(message)


# ------------------------------------------------------------------ chunk


@case
def test_chunk_long_document():
    text = "\n\n".join(
        f"## 第{i}节\n\n这是第{i}节的正文，讨论索引与检索的实现细节。" * 3 for i in range(1, 40)
    )
    chunks = chunk_text(text, size=400, overlap=80)
    check(len(chunks) > 5, f"应当切成多块，实际 {len(chunks)}")
    for ch in chunks:
        check(ch.text.strip(), "分块不应为空")
        check(len(ch.text) <= 400 + 120, f"块过大：{len(ch.text)}")
        check(ch.line_start <= ch.line_end, f"行号反了：{ch.line_start}-{ch.line_end}")
    covered = "".join(ch.text for ch in chunks)
    check("第39节" in covered, "尾部内容丢失")
    check("第1节" in covered, "开头内容丢失")


@case
def test_chunk_offsets_match_text():
    text = "第一段内容。\n\n第二段内容，稍长一点点。\n\n" + "第三段" * 200
    chunks = chunk_text(text, size=200, overlap=40)
    for ch in chunks:
        check(text[ch.start : ch.end] == ch.text, "字符偏移与文本不一致")


@case
def test_chunk_short_text():
    chunks = chunk_text("只有一句话。")
    check(len(chunks) == 1, f"短文本应只有 1 块，实际 {len(chunks)}")
    check(chunk_text("   \n\n  ") == [], "空白文本应返回空")


# ------------------------------------------------------------------ embed


@case
def test_embedding_prefers_related_text():
    emb = HashEmbedder()
    q = emb.embed_one("二维码 BOM 扫不出来")
    good = emb.embed_one("二维码里混进了 BOM，手机扫不出来")
    bad = emb.embed_one("今天晚饭吃什么，红烧肉还是清蒸鱼")
    sim_good = sum(a * b for a, b in zip(q, good))
    sim_bad = sum(a * b for a, b in zip(q, bad))
    check(sim_good > sim_bad + 0.1, f"相关文本应明显更近：{sim_good:.3f} vs {sim_bad:.3f}")


@case
def test_embedder_deterministic():
    emb = HashEmbedder()
    a = emb.embed_one("稳定性检查 stable")
    b = emb.embed_one("稳定性检查 stable")
    check(a == b, "同一文本两次嵌入结果应一致（跨进程也要稳定）")


@case
def test_query_terms_cjk():
    words, grams, phrase = query_terms("二维码 BOM")
    check("bom" in words, f"英文词未拆出：{words}")
    check("二维" in grams and "维码" in grams, f"中文 bigram 缺失：{grams}")


# ------------------------------------------------------------------ extract


@case
def test_extract_markdown_and_csv():
    with temp_dir() as tmp:
        md = Path(tmp) / "a.md"
        md.write_text("# 标题\n\n正文内容", encoding="utf-8")
        res = extract(md)
        check("正文内容" in res.text, "markdown 文本丢失")
        check(res.kind == "Markdown", f"类型识别错误：{res.kind}")

        csv = Path(tmp) / "b.csv"
        csv.write_text("date,task\n2026-12-01,索引\n", encoding="utf-8")
        check("索引" in extract(csv).text, "csv 文本丢失")


@case
def test_extract_docx():
    docx = ROOT / "samples" / "requirements.docx"
    if not docx.exists():
        return
    res = extract(docx)
    check("验收标准" in res.text, "docx 正文未抽出")
    check("索引" in res.text, "docx 中文丢失")


@case
def test_extract_html_strips_tags():
    with temp_dir() as tmp:
        page = Path(tmp) / "p.html"
        page.write_text("<html><head><title>t</title><style>.a{}</style></head><body><h1>标题</h1><p>段落</p><script>var x=1;</script></body></html>", encoding="utf-8")
        text = extract(page).text
        check("段落" in text, "html 正文丢失")
        check("var x" not in text, "script 内容应被剔除")


@case
def test_extract_rejects_binary():
    with temp_dir() as tmp:
        blob = Path(tmp) / "x.dat.bin"
        blob.write_bytes(b"\x00\x01\x02" * 100)
        try:
            extract(blob)
        except UnsupportedFile:
            return
        raise AssertionError("二进制文件应当被拒绝")


# ------------------------------------------------------------------ index + search


def _build_corpus(tmp: Path) -> None:
    (tmp / "notes").mkdir()
    (tmp / "qr.md").write_text(
        "生成分享卡片时链接带 UTF-8 BOM，二维码里混入不可见字符，手机扫码后打不开。\n"
        "修复：读取时用 utf-8-sig，输出前 lstrip。\n",
        encoding="utf-8",
    )
    (tmp / "notes" / "deploy.md").write_text(
        "用 Docker 部署内网服务：docker build 打镜像，docker run 映射端口。\n"
        "回滚时切回上一个镜像 tag，三十秒完成。\n",
        encoding="utf-8",
    )
    (tmp / "notes" / "expense.md").write_text(
        "报销流程：每月 25 日前提交，发票抬头必须是公司全称，审批通过后每周五打款。\n",
        encoding="utf-8",
    )
    (tmp / "code.py").write_text(
        "def p95(values):\n    values.sort()\n    return values[int(len(values) * 0.95) - 1]\n",
        encoding="utf-8",
    )


@case
def test_index_and_search_ranking():
    with temp_dir() as tmp:
        root = Path(tmp)
        _build_corpus(root)
        db = root / ".suoyin" / "index.db"
        index = Index(db)
        emb = make_embedder("hash")
        report = index_paths(index, [root], emb)
        check(report.added == 4, f"应索引 4 个文件，实际 {report.added}")
        check(index.chunk_count() >= 4, "分块数量异常")

        cases = [
            ("二维码 BOM 扫不出来", "qr.md"),
            ("docker 部署 镜像 回滚", "deploy.md"),
            ("发票抬头 报销", "expense.md"),
            ("P95 统计 耗时", "code.py"),
        ]
        for query, expected in cases:
            hits = search(index, query, emb, limit=3)
            check(hits, f"「{query}」没有结果")
            check(hits[0].name == expected, f"「{query}」首位应为 {expected}，实际 {hits[0].name}")
            check(0.0 <= hits[0].score <= 1.0, "分数越界")
        index.close()


@case
def test_incremental_update_and_prune():
    with temp_dir() as tmp:
        root = Path(tmp)
        _build_corpus(root)
        index = Index(root / ".suoyin" / "index.db")
        emb = make_embedder("hash")

        first = index_paths(index, [root], emb)
        check(first.added == 4, "首轮应全为新增")

        second = index_paths(index, [root], emb)
        check(second.unchanged == 4 and second.added == 0, "第二轮应全部未变")

        target = root / "qr.md"
        time.sleep(0.01)
        target.write_text("二维码扫不出来是因为静区小于 4 个模块，不是 BOM。\n", encoding="utf-8")
        third = index_paths(index, [root], emb)
        check(third.updated == 1, f"改动应触发 1 次更新，实际 {third.updated}")

        (root / "notes" / "expense.md").unlink()
        fourth = index_paths(index, [root], emb)
        check(fourth.removed == 1, f"删除应触发 1 次移除，实际 {fourth.removed}")

        hits = search(index, "静区 模块", emb, limit=3)
        check(hits and hits[0].name == "qr.md", "更新后的内容应可检索")
        check("静区" in hits[0].chunk.text, "检索到的是旧内容")
        index.close()


@case
def test_search_no_result_and_filters():
    with temp_dir() as tmp:
        root = Path(tmp)
        _build_corpus(root)
        index = Index(root / ".suoyin" / "index.db")
        emb = make_embedder("hash")
        index_paths(index, [root], emb)

        hits = search(index, "量子纠缠实验室", emb, limit=5)
        check(hits == [], f"无关查询应无结果，实际 {len(hits)}")

        hits = search(index, "部署", emb, limit=5, suffixes={".md"})
        check(all(h.path.endswith(".md") for h in hits), "扩展名过滤失效")
        index.close()


@case
def test_cli_json_output():
    from suoyin.cli import main
    import io
    import contextlib

    with temp_dir() as tmp:
        root = Path(tmp)
        _build_corpus(root)
        db = root / "idx.db"
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--db", str(db), "--no-color", "index", str(root)]) == 0
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--db", str(db), "--no-color", "search", "二维码 BOM", "--json"])
        check(code == 0, "搜索退出码应为 0")
        payload = json.loads(buf.getvalue())
        check(payload["hits"], "JSON 结果为空")
        check(payload["hits"][0]["name"] == "qr.md", "JSON 首位错误")


@case
def test_cli_under_relative_path():
    """--under 传相对路径时也要能命中（Windows 反斜杠 + LIKE 的经典坑）。"""
    from suoyin.cli import main
    import io
    import contextlib
    import os

    with temp_dir() as tmp:
        root = Path(tmp)
        _build_corpus(root)
        db = root / "idx.db"
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--db", str(db), "--no-color", "index", str(root)]) == 0

        cwd = os.getcwd()
        try:
            os.chdir(root)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(["--db", str(db), "--no-color", "search", "发票 报销", "--under", "notes", "--json"])
        finally:
            os.chdir(cwd)
        check(code == 0, "过滤后应当有结果")
        payload = json.loads(buf.getvalue())
        check(payload["hits"], "相对路径过滤把结果过滤空了")
        check(all("notes" in h["path"] for h in payload["hits"]), "过滤到了 notes 之外的文件")


def main() -> int:
    passed, failed = 0, 0
    for name, fn in CASES:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"✗ {name}")
            print("  " + "".join(traceback.format_exception_only(type(exc), exc)).strip())
        else:
            passed += 1
            print(f"✓ {name}")
    print(f"\n{passed} 通过 / {failed} 失败")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())


