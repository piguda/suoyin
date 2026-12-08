"""把文本变成向量。

原型里默认用「特征哈希 + 字符 n-gram」的轻量嵌入器：
- 零依赖、确定性（blake2b，不用内置 hash，跨进程稳定）
- 对中文用字 bigram/trigram，对英文用词 + 4-gram，天然带一点模糊匹配
- 语义能力来自「共现的片段」，不是真正的语义模型，但足够验证检索链路

真正上语义时，把 embedder 换成：
- sentence-transformers（本地 GPU 跑 Qwen3-Embedding-0.6B）
- 任意 OpenAI 兼容的 /v1/embeddings 服务（LM Studio / Ollama / Xinference）
"""

from __future__ import annotations

import hashlib
import math
import re
from array import array

from .config import EMBED_DIM

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff]+")
WORD_RE = re.compile(r"[a-z0-9]+(?:[._\-/][a-z0-9]+)*")
STOP_WORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are",
    "was", "were", "be", "been", "it", "this", "that", "with", "as", "at", "by",
    "from", "we", "you", "i", "he", "she", "they", "not", "no", "do", "does",
    "的", "了", "是", "在", "和", "与", "也", "就", "都", "而", "及", "对",
}


def _hash_feature(key: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % dim, (-1.0 if (value >> 63) & 1 else 1.0)


def features_of(text: str) -> dict[str, float]:
    """文本 -> {特征: 权重}。权重用 sqrt(tf) 抑制长文档偏置。"""
    text = text.lower()
    counts: dict[str, float] = {}

    def add(key: str, weight: float) -> None:
        counts[key] = counts.get(key, 0.0) + weight

    for m in WORD_RE.finditer(text):
        word = m.group()
        if len(word) < 2:
            continue
        add("w:" + word, 1.0)
        if len(word) >= 4:
            for i in range(len(word) - 3):
                add("q:" + word[i : i + 4], 0.22)
        # 复合词再拆一次：qwen3-embedding-0.6b、share/card 这类写法
        if any(ch in word for ch in "._-/"):
            for part in re.split(r"[._\-/]+", word):
                if len(part) >= 2:
                    add("w:" + part, 0.8)

    for m in CJK_RE.finditer(text):
        run = m.group()
        if len(run) == 1:
            add("u:" + run, 0.9)
            continue
        for i in range(len(run) - 1):
            add("b:" + run[i : i + 2], 1.0)
        for i in range(len(run) - 2):
            add("t:" + run[i : i + 3], 0.45)
    return counts


def query_terms(query: str) -> tuple[set[str], set[str], str]:
    """拆出用于「精确命中」加权的词：英文词 + 中文 bigram。"""
    q = query.lower()
    words = {w for w in WORD_RE.findall(q) if len(w) >= 2 and w not in STOP_WORDS}
    grams: set[str] = set()
    for m in CJK_RE.finditer(q):
        run = m.group()
        if len(run) == 1:
            grams.add(run)
        for i in range(len(run) - 1):
            grams.add(run[i : i + 2])
    return words, grams, q


class Embedder:
    name = "base"
    dim = EMBED_DIM

    def embed(self, texts: list[str]) -> list[array]:
        raise NotImplementedError

    def embed_one(self, text: str) -> array:
        return self.embed([text])[0]

    def embed_query(self, text: str) -> array:
        """查询侧嵌入。语义模型（如 Qwen3-Embedding）会在这里加 instruction。"""
        return self.embed_one(text)


class HashEmbedder(Embedder):
    name = "hash"

    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[array]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for key, weight in features_of(text).items():
                idx, sign = _hash_feature(key, self.dim)
                vec[idx] += sign * math.sqrt(weight)
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append(array("f", (v / norm for v in vec)))
        return out


class _VectorMixin:
    dim: int

    @staticmethod
    def _to_array(values) -> array:
        return array("f", (float(v) for v in values))


class SentenceTransformerEmbedder(_VectorMixin, Embedder):
    name = "st"

    def __init__(
        self,
        model: str = "Qwen/Qwen3-Embedding-0.6B",
        dim: int = 1024,
        device: str | None = None,
        batch_size: int = 16,
    ) -> None:
        import os

        import torch  # type: ignore
        from sentence_transformers import SentenceTransformer  # type: ignore

        self.model_name = model
        self.batch_size = batch_size
        self.device = device or os.environ.get("SUOYIN_ST_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        kwargs = {}
        if self.device == "cpu":
            # CPU 上 bf16 在多数 x86 机器上比 float32 慢一个数量级（实测 0.2 vs 1.4 docs/s）
            kwargs["model_kwargs"] = {"dtype": torch.float32}
        self._model = SentenceTransformer(model, device=self.device, **kwargs)
        try:
            self.dim = int(self._model.get_embedding_dimension())
        except Exception:
            try:
                self.dim = int(self._model.get_sentence_embedding_dimension())
            except Exception:
                self.dim = dim

    def embed(self, texts: list[str]) -> list[array]:
        vectors = self._model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        return [self._to_array(v) for v in vectors]

    def embed_query(self, text: str) -> array:
        import os

        prefix = os.environ.get("SUOYIN_QUERY_PREFIX", "")
        if prefix:
            # bge-zh 这类模型必须带检索指令前缀，否则检索质量明显下降
            return self.embed_one(prefix + text)
        # sentence-transformers 5+ 支持 prompt_name="query"（Qwen3 自带 instruction 模板）
        try:
            vec = self._model.encode_query(text, normalize_embeddings=True, convert_to_numpy=True)
            return self._to_array(vec)
        except Exception:
            pass
        try:
            vec = self._model.encode(
                text,
                prompt_name="query",
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
            return self._to_array(vec)
        except Exception:
            return self.embed_one(text)


class HttpEmbedder(_VectorMixin, Embedder):
    """任意 OpenAI 兼容的 /v1/embeddings 端点。"""

    name = "http"

    def __init__(self, base_url: str, model: str = "text-embedding", dim: int = 1024, api_key: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self.dim = dim
        self.api_key = api_key

    def embed(self, texts: list[str]) -> list[array]:
        import json
        import urllib.request

        out: list[array] = []
        for start in range(0, len(texts), 16):
            batch = texts[start : start + 16]
            payload = json.dumps({"model": self.model_name, "input": batch}).encode("utf-8")
            req = urllib.request.Request(
                self.base_url + "/embeddings",
                data=payload,
                headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})},
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            for item in body["data"]:
                vec = self._to_array(item["embedding"])
                if self.dim and len(vec) != self.dim:
                    self.dim = len(vec)
                out.append(vec)
        return out

    def embed_query(self, text: str) -> array:
        # OpenAI 兼容端点多数不需要前缀；Qwen3 系建议加 instruction，可通过环境变量覆盖
        import os

        template = os.environ.get("SUOYIN_QUERY_INSTRUCTION", "")
        return self.embed_one(template + text if template else text)


def make_embedder(spec: str = "auto") -> Embedder:
    """spec: auto | hash | st[:model] | http:<base_url>[:model]。"""
    spec = (spec or "auto").strip()
    if spec in ("", "auto"):
        try:
            import sentence_transformers  # noqa: F401

            return SentenceTransformerEmbedder()
        except Exception:
            return HashEmbedder()
    if spec == "hash":
        return HashEmbedder()
    if spec.startswith("st"):
        model = spec.split(":", 1)[1] if ":" in spec else "Qwen/Qwen3-Embedding-0.6B"
        return SentenceTransformerEmbedder(model)
    if spec.startswith("http"):
        rest = spec.split(":", 1)[1] if ":" in spec else ""
        if not rest:
            raise SystemExit("用法：--embedder http:http://127.0.0.1:1234/v1[:模型名]")
        base, _, model = rest.rpartition(":")
        if not base:
            base, model = rest, "text-embedding"
        return HttpEmbedder(base, model or "text-embedding")
    raise SystemExit(f"未知的 embedder：{spec}")
