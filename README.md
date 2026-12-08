# 索引本 · 本地文件语义搜索（Python 原型）

在你自己的硬盘上，用「记得的大概内容」找回文件，而不是记住文件名。

> 这是方案 B 的可运行原型：先验证**检索链路 + 交互形态**，再决定要不要接真嵌入模型、要不要包成 C# 托盘应用。

## 30 秒跑起来

```powershell
# 1. 建索引（不装任何第三方包也能跑）
python suoyin.py index samples

# 2. 搜
python suoyin.py search "二维码 BOM 扫不出来"

# 3. 浏览器界面（三栏，墨绿配色）
python suoyin.py serve
# 打开 http://127.0.0.1:8765
```

装 `numpy` 之后检索快一个数量级（见下方性能）；不装也能正常工作。

## 它怎么工作

```
文件 ──extract──▶ 纯文本 ──chunk──▶ 700 字块 ──embed──▶ 2048 维向量
                                                            │
                                                     SQLite（文件表 + 分块表 + 向量 BLOB）
                                                            │
查询 ──embed──▶ 向量 ──余弦 + 词面覆盖──▶ 排序 ──▶ 高亮片段
```

几个刻意的选择：

- **零依赖优先**：`extract` 用标准库解 docx/pptx/xlsx（zip + XML），HTML 用 `HTMLParser`，PDF 有库就用、没有就明确跳过。
- **确定性哈希**：特征哈希用 `blake2b` 而不是内置 `hash()`，同一份文本在任何进程、任何机器上都得到同一个向量，索引可以反复增量更新。
- **中英双轨**：中文用字 bigram/trigram，英文用词 + 词内 4-gram + 复合词拆分（`qwen3-embedding-0.6b` → `qwen3` / `embedding`），所以「二维码」能命中「二维码」，`deployment` 也能蹭到 `deploy`。
- **流式打分**：查询时按批读向量算余弦，不把整个库读进内存，10 万段也不会撑爆。

打分是混合的：

```
score = 0.74 × cos(查询向量, 分块向量) + 0.26 × (0.62 × 词覆盖率 + 0.38 × 整句命中)
```

余弦负责「长得像」，词覆盖负责「确实提到了」，整句命中给精确匹配一点额外奖励。既没有词面命中、余弦又低于 0.12 的块会被直接丢掉，避免凑数结果。

## 命令

| 命令 | 说明 |
| --- | --- |
| `python suoyin.py index <目录...>` | 建/更新索引；`-v` 逐文件、`--rebuild` 全量重建 |
| `python suoyin.py search "查询"` | 检索；`-n 10`、`--suffix py,md`、`--under 路径`、`--json`、`--explain`、`--open` |
| `python suoyin.py stats` | 文件数、段数、体积、类型分布 |
| `python suoyin.py watch <目录>` | 轮询监听（默认 3 秒），文件改了自动重索引 |
| `python suoyin.py serve --port 8765` | 本地网页界面（结果 + 预览 + 高亮 + 打开文件） |
| `python suoyin.py clear` | 清空索引 |

全局参数 `--db`、`--embedder`、`--no-color` 写在子命令前面后面都行。

## 换成真语义模型

原型默认的 `hash` 嵌入器是**词面相似度**，不是真语义。接真模型只改一个参数，索引结构不用动：

```powershell
# 已经装了 sentence-transformers（RTX 3050 Ti 4GB 跑 0.6B 够用，fp16）
pip install numpy sentence-transformers
python suoyin.py --embedder st:Qwen/Qwen3-Embedding-0.6B index E:\文档

# 或者指向任意 OpenAI 兼容服务（LM Studio / Ollama / Xinference）
python suoyin.py --embedder http:http://127.0.0.1:1234/v1:qwen3-embedding index E:\文档
```

换嵌入器后旧索引会因为维度不一致被拒绝，加 `--rebuild` 重建即可（元数据里记了 embedder 名和维度，防止混用）。

两个实测踩过的坑：

- **CPU 上必须用 float32**。sentence-transformers 6.x 默认给 CPU 加载 bfloat16，Qwen3-0.6B 实测只有 0.2 段/秒；强制 float32 后是 1.16 段/秒（约 7 倍）。本项目已默认在 CPU 上用 float32，可用 `SUOYIN_ST_DEVICE=cuda` 切到 GPU。
- **有些模型需要查询指令**。Qwen3 的 ST 配置自带 `Instruct: ...`，`encode_query` 会自动加；bge-zh 系列的 query 指令在配置里是空串，需要手动加前缀（否则检索质量明显下降）：
  ```powershell
  $env:SUOYIN_QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
  ```

## 召回率实测（hash vs 真语义模型）

26 个文件 / 326 段 / 46 条标注查询（31 条语义改写 + 15 条词面检索），默认混合排序：

| 嵌入器 | R@1 | R@3 | R@5 | MRR | 建索引 | 查询 |
| --- | --- | --- | --- | --- | --- | --- |
| `hash` | 0.54 | 0.70 | 0.80 | 0.64 | 0.4 s | 12 ms |
| `st:BAAI/bge-small-zh-v1.5` | 0.57 | 0.65 | 0.72 | 0.64 | 11.3 s | 21 ms |
| `st:Qwen/Qwen3-Embedding-0.6B` | **0.67** | **0.80** | **0.85** | **0.75** | 280.8 s | 271 ms |

差距集中在「用户不记得原话」的语义类查询：hash 的 R@1 是 0.35，Qwen3 是 0.55；而只要查询里带原文术语，两者都是 0.93。代价是 Qwen3 在 CPU 上建索引约 1.16 段/秒（10 万段要 24 小时），**本地真语义必须上 GPU 或走 `http:` 端点**。

完整数据、逐条名次变化和失败分析见 [eval/REPORT.md](eval/REPORT.md)，复现用 `python tools\eval_recall.py --embedders hash st:Qwen/Qwen3-Embedding-0.6B`。

## 性能（实测，本机）

300 个文件 / 600 段 / 245 KB 文本：

| 项目 | 耗时 |
| --- | --- |
| 建索引（含切块 + 向量化 + 写库） | 3.2 s |
| 查询（numpy） | 22–30 ms |
| 查询（纯 Python 回退） | ~90 ms |
| 索引库体积 | 5.6 MB（2048 维 float32） |

纯 Python 回退大约 0.5 ms/段，numpy 约 0.05 ms/段——线性的，估算 10 万段时纯 Python 会很吃力，装 numpy 即可。

## 支持的文件

- 文本类：txt / md / csv / json / yaml / toml / ini / html / 各类源码（30+ 扩展名）
- Office：docx / pptx / xlsx（标准库解析，不需要装 Office）
- PDF：装了 `pypdf` 或 `PyMuPDF` 才抽取，否则提示并跳过（扫描件本来也抽不到）
- 自动跳过：二进制、`.git` / `node_modules` / 隐藏目录、>4 MB 文件、`~$` 临时文件

## 已知限制（原型阶段）

- `hash` 嵌入器不理解同义词，「怎么退货」找不到「退款流程」；换成 `st:`/`http:` 才有真语义。
- 没有文件系统事件监听，`watch` 是轮询；大目录下轮询有明显开销。
- 结果只给「分块级」定位，同一文件多个相关段落默认只显示最相关的一段（`--per-file` 可放宽）。
- 网页界面没有鉴权，只绑 `127.0.0.1`，别改成 `0.0.0.0`。
- 索引是单机单用户假设，没有并发写入保护以外的锁策略。

## 目录结构

```
suoyin.py            # 入口：python suoyin.py <命令>
suoyin/
  config.py          # 常量、排除规则、类型标签
  extract.py         # 各格式 → 纯文本
  chunk.py           # 段落/句子切块（带重叠与行号）
  embed.py           # 特征哈希 / sentence-transformers / HTTP 三种嵌入器
  store.py           # SQLite 表结构与读写
  indexer.py         # 目录扫描、增量判断、剪枝
  search.py          # 混合打分、片段与高亮
  cli.py             # 命令行与彩色输出
  server.py          # 标准库 HTTP 服务 + 三栏页面
tests/test_smoke.py  # 15 个冒烟测试，不依赖 pytest
eval/                # 标注查询集、语料清单、召回率报告
tools/eval_recall.py # 召回率对比脚本（支持 --check-labels / --reuse / --pure-cosine）
samples/             # 中文/英文混合的小语料，用来试效果
design/              # 之前画的三张界面稿（HTML 源 + PNG）
```

## 测试

```powershell
python tests/test_smoke.py
```

覆盖切块边界、字符偏移、嵌入确定性、docx/HTML/CSV 抽取、二进制拒绝、排序正确性、增量更新与删除剪枝、CLI JSON 输出、`--under` 相对路径过滤。

## 下一步（如果要继续）

1. **文件级聚合 + 交叉编码器重排**：Qwen3 已经把语义类 R@1 从 0.35 提到 0.55，剩下的错误多是「长文档被切碎后互相稀释」，重排比换更大模型更划算。
2. 真语义落地的算力问题：本机 CPU 建索引 1.16 段/秒，要么上 GPU（3050 Ti 跑 fp16），要么走 `http:` 端点接本地/远端服务。
3. 文件系统事件监听（`ReadDirectoryChangesW`）替代轮询。
4. 包一层 C# 托盘 + 全局热键（设计稿 `design/mockup-a.html`），Python 侧保留索引服务。
5. 图片 OCR 放到后面。
