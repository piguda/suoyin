"""本地网页界面：三栏（结果 / 预览），墨绿配色。

只用标准库：http.server + 内嵌 HTML。目的是验证交互与排序，不是最终产品。
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, APP_SUBTITLE, __version__
from .config import badge_for
from .embed import make_embedder
from .extract import UnsupportedFile, extract
from .search import search
from .store import Index

PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__APP__ · __SUB__</title>
<style>
:root{
  --bg:#e9e6de; --win:#fbfaf6; --side:#f5f4ef; --line:#e7e4da; --text:#1a1b1e;
  --sub:#6f7277; --faint:#9a9c9f; --accent:#0e7c66; --accent-soft:#dff3ec;
  --mark:#c9ecdf; --code:#f4f2ec;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{background:radial-gradient(120% 100% at 15% 0%, #f7f6f1 0%, #e6e3da 45%, #dcd8cd 100%);
  font-family:"Segoe UI","Microsoft YaHei UI","Microsoft YaHei",system-ui,sans-serif;color:var(--text);
  display:flex;align-items:center;justify-content:center;padding:18px}
.win{width:min(1320px,100%);height:min(880px,100%);border-radius:16px;overflow:hidden;display:flex;flex-direction:column;
  background:var(--win);border:1px solid #d9d5ca;box-shadow:0 40px 90px -30px rgba(60,50,30,.45),0 1px 0 #fff inset}
.titlebar{height:40px;display:flex;align-items:center;gap:10px;padding:0 16px;border-bottom:1px solid var(--line);flex:none}
.logo{width:18px;height:18px;border-radius:5px;background:linear-gradient(145deg,#14957b,#0a5f4d);display:grid;place-items:center;color:#fff;font:700 10px/1 "Microsoft YaHei UI"}
.appname{font-size:12.5px;font-weight:600}
.appsub{font-size:11px;color:var(--faint)}
.ver{margin-left:auto;font:500 10.5px "Cascadia Code",Consolas,monospace;color:var(--faint)}
.body{flex:1;display:flex;min-height:0}
.side{width:228px;flex:none;background:var(--side);border-right:1px solid var(--line);padding:14px 12px;display:flex;flex-direction:column}
.grp{margin:14px 10px 6px;font-size:10.5px;letter-spacing:1px;color:var(--faint)}
.item{display:flex;align-items:center;gap:8px;height:28px;padding:0 10px;border-radius:7px;font-size:12px;color:#52545a}
.item .name{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.item .cnt{margin-left:auto;font-size:10.5px;color:var(--faint);font-family:"Cascadia Code",Consolas,monospace}
.sidefoot{margin-top:auto;background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.sidefoot .big{font-size:13px;font-weight:600}
.sidefoot .small{font-size:10.5px;color:var(--faint);margin-top:3px}
.main{flex:1;display:flex;flex-direction:column;min-width:0}
.head{padding:16px 20px 8px;flex:none}
.searchbox{height:44px;display:flex;align-items:center;gap:10px;background:#fff;border:1px solid var(--line);border-radius:10px;padding:0 14px;box-shadow:0 1px 2px rgba(30,25,10,.04)}
.searchbox svg{color:#8b8d86;flex:none}
.searchbox input{border:0;outline:0;flex:1;font-size:14.5px;background:transparent;color:#2b2c2f;font-family:inherit}
.kbd{font:500 10.5px "Cascadia Code",Consolas,monospace;color:#8b8d86;background:#f4f3ee;border:1px solid var(--line);border-radius:5px;padding:2px 6px}
.chips{display:flex;gap:8px;margin-top:10px}
.chip{height:26px;padding:0 11px;border-radius:999px;border:1px solid var(--line);background:#fff;font-size:11.5px;color:var(--sub);display:flex;align-items:center;cursor:pointer}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:500}
.content{flex:1;display:flex;min-height:0;border-top:1px solid var(--line)}
.results{flex:1;min-width:0;overflow:auto;padding:6px 0}
.meta{padding:8px 20px;font-size:11px;color:var(--faint);font-family:"Cascadia Code",Consolas,monospace}
.row{display:grid;grid-template-columns:34px 1fr auto;gap:12px;padding:10px 20px;cursor:pointer;position:relative}
.row:hover{background:#f2f6f1}
.row.sel{background:#edf7f1}
.row.sel::before{content:"";position:absolute;left:0;top:10px;bottom:10px;width:3px;border-radius:0 3px 3px 0;background:var(--accent)}
.tile{width:34px;height:34px;border-radius:8px;display:grid;place-items:center;font:600 9.5px/1 "Cascadia Code",Consolas,monospace;margin-top:1px;background:#eceade;color:#74725c}
.tile.code{background:#ddf2ea;color:#0c6b58}
.tile.doc{background:#f0e7da;color:#8a6135}
.tt{font-size:13.5px;font-weight:600;display:flex;align-items:baseline;gap:8px}
.tt .tag{font-size:10.5px;font-weight:400;color:var(--faint)}
.pp{font-size:11px;color:var(--faint);margin-top:2px;font-family:"Cascadia Code",Consolas,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ss{font-size:12px;color:#666a63;margin-top:4px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
mark{background:var(--mark);color:#075e4b;border-radius:2px;padding:0 1px}
.sc{font:500 11.5px "Cascadia Code",Consolas,monospace;color:#a3a59c;margin-top:3px;text-align:right}
.row.sel .sc{color:var(--accent)}
.preview{width:44%;max-width:560px;flex:none;border-left:1px solid var(--line);display:flex;flex-direction:column;min-height:0;background:#fdfcf9}
.pvhead{padding:12px 16px 10px;border-bottom:1px solid var(--line)}
.pvtitle{font-size:13px;font-weight:600;display:flex;align-items:center;gap:8px}
.pvpath{font-size:10.5px;color:var(--faint);margin-top:3px;font-family:"Cascadia Code",Consolas,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pvbtns{display:flex;gap:8px;margin-top:10px}
.btn{height:26px;padding:0 10px;border-radius:7px;font-size:11.5px;display:flex;align-items:center;gap:6px;border:1px solid var(--line);background:#fff;color:#4a4c50;cursor:pointer}
.btn:hover{border-color:#cfcabd}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:500}
.code{flex:1;overflow:auto;padding:10px 0;font:11.5px/1.7 "Cascadia Code",Consolas,monospace;color:#4b4d47}
.line{display:flex;white-space:pre}
.line .ln{width:40px;flex:none;text-align:right;padding-right:10px;color:#b4b1a6;user-select:none}
.line .cd{padding-right:14px}
.line.hi{background:#e3f3ec;box-shadow:inset 2px 0 0 var(--accent)}
.line.hi .ln{color:#7a9c90}
.pvfoot{padding:8px 16px;border-top:1px solid var(--line);font-size:10.5px;color:var(--faint);display:flex;gap:6px;align-items:center}
.empty{padding:60px 20px;text-align:center;color:var(--faint);font-size:12.5px;line-height:1.8}
</style>
</head>
<body>
<div class="win">
  <div class="titlebar">
    <div class="logo">索</div>
    <div class="appname">__APP__</div>
    <div class="appsub">__SUB__</div>
    <div class="ver">v__VER__ · 本地</div>
  </div>
  <div class="body">
    <aside class="side">
      <div class="grp">检索范围</div>
      <div class="item" data-suffix=""><span class="name">全部文件</span><span class="cnt" id="cnt-all">–</span></div>
      <div class="item" data-suffix="py,js,ts,cs,go,rs,java,cpp,c,h"><span class="name">代码</span><span class="cnt" id="cnt-code">–</span></div>
      <div class="item" data-suffix="md,txt,docx,pdf,rst"><span class="name">文档</span><span class="cnt" id="cnt-doc">–</span></div>
      <div class="grp">索引</div>
      <div id="dirs"></div>
      <div class="sidefoot">
        <div class="big" id="foot-big">–</div>
        <div class="small" id="foot-small">–</div>
      </div>
    </aside>
    <main class="main">
      <div class="head">
        <div class="searchbox">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/></svg>
          <input id="q" placeholder="自然语言描述你记得的内容，比如「二维码 BOM 扫不出」" autocomplete="off" autofocus>
          <span class="kbd">Ctrl K</span>
        </div>
        <div class="chips">
          <div class="chip on" data-suffix="">全部</div>
          <div class="chip" data-suffix="py,js,ts,cs,go,rs,java,cpp,c,h">代码</div>
          <div class="chip" data-suffix="md,txt,docx,pdf,rst">文档</div>
        </div>
      </div>
      <div class="content">
        <div class="results" id="results"><div class="empty">输入关键词开始检索</div></div>
        <div class="preview">
          <div class="pvhead">
            <div class="pvtitle" id="pvtitle">未选择</div>
            <div class="pvpath" id="pvpath">点击左侧结果预览</div>
            <div class="pvbtns">
              <div class="btn primary" id="btn-open">打开文件</div>
              <div class="btn" id="btn-folder">所在文件夹</div>
            </div>
          </div>
          <div class="code" id="code"><div class="empty">预览区</div></div>
          <div class="pvfoot"><span style="color:#0e7c66">●</span> 已建立索引 · 内容来自本地文件，未上传</div>
        </div>
      </div>
    </main>
  </div>
</div>
<script>
const $ = s => document.querySelector(s);
let state = {q:"", suffix:"", hits:[], sel:-1};
let timer = null;

function api(path){
  return fetch(path).then(r => r.json());
}

async function stats(){
  const s = await api("/api/stats");
  $("#cnt-all").textContent = s.files;
  $("#foot-big").textContent = `${s.chunks.toLocaleString()} 段已索引`;
  $("#foot-small").textContent = `${s.files} 个文件 · ${s.size} · ${s.updated}`;
  $("#cnt-code").textContent = s.code_files ?? "–";
  $("#cnt-doc").textContent = s.doc_files ?? "–";
  $("#dirs").innerHTML = (s.top_dirs||[]).map(d =>
    `<div class="item"><span class="name" title="${esc(d[0])}">${esc(d[0])}</span><span class="cnt">${d[1]}</span></div>`
  ).join("");
}

function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));}

function highlight(text, spans){
  if(!spans || !spans.length) return esc(text);
  let out = "", cur = 0;
  for(const [s,e] of spans){
    if(s < cur) continue;
    out += esc(text.slice(cur,s)) + "<mark>" + esc(text.slice(s,e)) + "</mark>";
    cur = e;
  }
  return out + esc(text.slice(cur));
}

async function run(){
  const q = state.q.trim();
  if(!q){ $("#results").innerHTML = '<div class="empty">输入关键词开始检索</div>'; return; }
  const url = `/api/search?q=${encodeURIComponent(q)}&n=20` + (state.suffix ? `&suffix=${encodeURIComponent(state.suffix)}` : "");
  const data = await api(url);
  state.hits = data.hits || []; state.sel = state.hits.length ? 0 : -1;
  render(data);
}

function render(data){
  const box = $("#results");
  if(!state.hits.length){ box.innerHTML = '<div class="empty">没有匹配结果</div>'; return; }
  box.innerHTML = `<div class="meta">${state.hits.length} 条 · ${data.elapsed_ms} ms</div>` + state.hits.map((h,i) => {
    const cls = h.kind && h.kind.indexOf("Py")===0 || ["js","ts","cs","go","rs","java","c","cpp","h"].includes(h.suffix) ? "code" : "doc";
    return `<div class="row${i===state.sel?' sel':''}" data-i="${i}">
      <div class="tile ${cls}">${esc(h.badge)}</div>
      <div>
        <div class="tt">${esc(h.name)} <span class="tag">${esc(h.kind)}</span></div>
        <div class="pp">${esc(h.path)}:${h.line_start}-${h.line_end}</div>
        <div class="ss">${highlight(h.snippet, h.spans)}</div>
      </div>
      <div class="sc">${h.score.toFixed(2)}</div>
    </div>`;
  }).join("");
  document.querySelectorAll(".row").forEach(row => {
    row.onclick = () => select(+row.dataset.i);
  });
  select(0);
}

async function select(i){
  if(i < 0 || i >= state.hits.length) return;
  state.sel = i;
  document.querySelectorAll(".row").forEach((r,idx) => r.classList.toggle("sel", idx===i));
  const h = state.hits[i];
  $("#pvtitle").textContent = h.name;
  $("#pvpath").textContent = h.path;
  const data = await api(`/api/preview?path=${encodeURIComponent(h.path)}&from=${h.line_start}&to=${h.line_end}`);
  $("#code").innerHTML = (data.lines||[]).map(l => {
    const hi = l.n >= h.line_start && l.n <= h.line_end;
    return `<div class="line${hi?' hi':''}"><span class="ln">${l.n}</span><span class="cd">${esc(l.t)||" "}</span></div>`;
  }).join("") || '<div class="empty">无法预览（二进制或解析失败）</div>';
  $("#code").scrollTop = Math.max(0, (h.line_start-4) * 19);
  const first = document.querySelector("#code .line.hi");
  if(first) first.scrollIntoView({block:"center"});
  $("#btn-open").onclick = () => fetch(`/api/open?path=${encodeURIComponent(h.path)}&mode=file`);
  $("#btn-folder").onclick = () => fetch(`/api/open?path=${encodeURIComponent(h.path)}&mode=folder`);
}

$("#q").addEventListener("input", e => {
  state.q = e.target.value; clearTimeout(timer);
  timer = setTimeout(run, 170);
});
document.querySelectorAll(".chip").forEach(chip => chip.onclick = () => {
  document.querySelectorAll(".chip").forEach(c => c.classList.remove("on"));
  chip.classList.add("on");
  state.suffix = chip.dataset.suffix || "";
  run();
});
document.addEventListener("keydown", e => {
  if(e.key === "ArrowDown" || e.key === "ArrowUp"){
    e.preventDefault();
    const next = state.sel + (e.key === "ArrowDown" ? 1 : -1);
    if(next >= 0 && next < state.hits.length){ select(next); document.querySelectorAll(".row")[next]?.scrollIntoView({block:"nearest"}); }
  } else if(e.key === "Enter" && state.sel >= 0 && document.activeElement.id !== "q"){
    const h = state.hits[state.sel];
    if(h) fetch(`/api/open?path=${encodeURIComponent(h.path)}&mode=file`);
  } else if((e.ctrlKey||e.metaKey) && e.key.toLowerCase() === "k"){
    e.preventDefault(); $("#q").focus(); $("#q").select();
  }
});
stats(); run();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    index: Index
    embedder = None
    db_path: Path
    server_version = f"Suoyin/{__version__}"

    def log_message(self, fmt, *args):  # 安静一点
        pass

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path in ("/", "/index.html"):
                page = PAGE.replace("__APP__", APP_NAME).replace("__SUB__", APP_SUBTITLE).replace("__VER__", __version__)
                self._html(page)
            elif parsed.path == "/api/stats":
                self._json(self._stats())
            elif parsed.path == "/api/search":
                self._search(qs)
            elif parsed.path == "/api/preview":
                self._preview(qs)
            elif parsed.path == "/api/open":
                self._open(qs)
            else:
                self._json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as exc:  # 原型阶段别让单个请求打挂服务
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    # ------------------------------------------------------------ api

    def _stats(self) -> dict:
        stats = self.index.stats()
        code = sum(n for s, n in stats["suffixes"] if s in {".py", ".js", ".ts", ".tsx", ".jsx", ".cs", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".vue"})
        doc = sum(n for s, n in stats["suffixes"] if s in {".md", ".txt", ".docx", ".pdf", ".rst", ".org"})
        return {
            "files": stats["files"],
            "chunks": stats["chunks"],
            "size": _fmt_bytes(stats["db_bytes"]),
            "updated": _ago(stats["last_indexed"]),
            "code_files": code,
            "doc_files": doc,
            "top_dirs": stats["top_dirs"][:6],
            "embedder": stats["embedder"],
            "dim": stats["dim"],
        }

    def _search(self, qs: dict) -> None:
        q = (qs.get("q", [""])[0] or "").strip()
        n = int(qs.get("n", ["20"])[0] or 20)
        suffix_raw = qs.get("suffix", [""])[0]
        suffixes = {"." + s.strip().lstrip(".") for s in suffix_raw.split(",") if s.strip()} or None
        started = time.perf_counter()
        hits = search(self.index, q, self.embedder, limit=n, suffixes=suffixes) if q else []
        elapsed = (time.perf_counter() - started) * 1000
        out = []
        for h in hits:
            suffix = Path(h.path).suffix.lower()
            out.append({
                "name": h.name,
                "path": h.path,
                "kind": h.chunk and _kind_label(suffix),
                "suffix": suffix.lstrip("."),
                "badge": badge_for(suffix),
                "line_start": h.chunk.line_start,
                "line_end": h.chunk.line_end,
                "score": round(h.score, 3),
                "snippet": h.snippet,
                "spans": h.spans,
            })
        self._json({"query": q, "elapsed_ms": round(elapsed, 1), "hits": out})

    def _preview(self, qs: dict) -> None:
        path = qs.get("path", [""])[0]
        if not path or not self.index.get_file(path):
            self._json({"lines": []})
            return
        text, _note = _file_text(Path(path))
        start = int(qs.get("from", ["1"])[0] or 1)
        end = int(qs.get("to", [str(start + 40)])[0] or start + 1)
        lo = max(1, start - 18)
        hi = end + 18
        lines = text.splitlines()
        self._json({"lines": [{"n": i, "t": lines[i - 1]} for i in range(lo, min(hi, len(lines)) + 1)]})

    def _open(self, qs: dict) -> None:
        path = qs.get("path", [""])[0]
        mode = qs.get("mode", ["file"])[0]
        if not path or not self.index.get_file(path):
            self._json({"ok": False}, 400)
            return
        if os.name == "nt":
            if mode == "folder":
                os.startfile(str(Path(path).parent))  # type: ignore[attr-defined]
            else:
                os.startfile(path)  # type: ignore[attr-defined]
        self._json({"ok": True})


_TEXT_CACHE: dict[str, tuple[float, str]] = {}


def _file_text(path: Path) -> tuple[str, str]:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return "", ""
    key = str(path)
    cached = _TEXT_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1], ""
    try:
        result = extract(path)
        text = result.text
    except UnsupportedFile:
        text = ""
    _TEXT_CACHE[key] = (mtime, text)
    return text, ""


def _kind_label(suffix: str) -> str:
    from .config import KIND_LABELS

    return KIND_LABELS.get(suffix, suffix.lstrip(".").upper() or "文件")


def _fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _ago(ts: float | None) -> str:
    if not ts:
        return "从未更新"
    delta = max(0.0, time.time() - ts)
    if delta < 60:
        return f"{delta:.0f} 秒前更新"
    if delta < 3600:
        return f"{delta / 60:.0f} 分钟前更新"
    return f"{delta / 3600:.1f} 小时前更新"


def run_server(db: Path, host: str, port: int, embedder_spec: str = "auto") -> int:
    if not db.exists():
        print("还没有索引。先运行：suoyin index <目录>")
        return 2
    index = Index(db, shared=True)
    embedder = make_embedder(embedder_spec)
    Handler.index = index
    Handler.embedder = embedder
    Handler.db_path = db
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    print(f"{APP_NAME} 网页界面 · {url}")
    print("  Ctrl+C 停止")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
        index.close()
    return 0
