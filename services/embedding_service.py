import os
import numpy as np
import re
from typing import List
from config.settings import get_settings

try:
    from openai import AsyncOpenAI
except Exception:
    AsyncOpenAI = None

class EmbeddingService:
    def __init__(self, dim: int = 384, seed: int = 42):
        self.dim = dim
        rng = np.random.RandomState(seed)
        self._proj = rng.normal(0, 1, (2048, dim)).astype(np.float32)
        s = get_settings()
        cfg = getattr(s, "RAG_CONFIG", {})
        self.backend = str(cfg.get("embedding_backend", os.getenv("EMBEDDING_BACKEND", "local"))).lower()
        self._st_model = None
        self._oa_client = None
        self._oa_model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
        self._init_backends()

    def _init_backends(self):
        if self.backend == "sentence_transformers":
            try:
                from sentence_transformers import SentenceTransformer
                s = get_settings()
                cfg = getattr(s, "RAG_CONFIG", {})
                model_name = str(cfg.get("st_model", os.getenv("ST_MODEL", "paraphrase-multilingual-MiniLM-L12-v2")))
                self._st_model = SentenceTransformer(model_name)
            except Exception:
                self.backend = "local"
        elif self.backend == "openai":
            try:
                s = get_settings()
                cfg = s.LLM_CONFIG.get("openai", {})
                self._oa_client = AsyncOpenAI(api_key=cfg.get("api_key"), base_url=cfg.get("base_url"), timeout=cfg.get("timeout", 30)) if AsyncOpenAI else None
                if self._oa_client is None:
                    self.backend = "local"
            except Exception:
                self.backend = "local"

    def _tokens(self, text: str):
        if not text:
            return []
        # 简单的中文分词：按中文字符边界分割
        # 匹配中文字符和标点符号
        pattern = r'[\w\u4e00-\u9fff]+|[^\w\s]'
        return re.findall(pattern, text)

    def _hash(self, token: str) -> int:
        h = 0
        for ch in token:
            h = (h * 131 + ord(ch)) & 0x7FFFFFFF
        return h % 2048

    def _embed_local(self, text: str) -> np.ndarray:
        toks = self._tokens(text)
        if not toks:
            return np.zeros((self.dim,), dtype=np.float32)
        vec = np.zeros((2048,), dtype=np.float32)
        for t in toks:
            vec[self._hash(t)] += 1.0
        emb = vec @ self._proj
        n = np.linalg.norm(emb)
        if n > 0:
            emb = emb / n
        return emb.astype(np.float32)

    async def _embed_openai_batch(self, texts: List[str]) -> List[np.ndarray]:
        resp = await self._oa_client.embeddings.create(model=self._oa_model, input=texts)
        out = []
        for d in resp.data:
            v = np.array(d.embedding, dtype=np.float32)
            n = np.linalg.norm(v)
            if n > 0:
                v = v / n
            out.append(v)
        return out

    def _embed_st_batch(self, texts: List[str]) -> List[np.ndarray]:
        vecs = self._st_model.encode(texts, batch_size=32, normalize_embeddings=True)
        return [np.array(v, dtype=np.float32) for v in vecs]

    async def embed_texts(self, texts):
        if self.backend == "openai" and self._oa_client:
            return await self._embed_openai_batch(texts)
        if self.backend == "sentence_transformers" and self._st_model is not None:
            return self._embed_st_batch(texts)
        return [self._embed_local(t) for t in texts]

    async def embed_text(self, text: str):
        if self.backend == "openai" and self._oa_client:
            return (await self._embed_openai_batch([text]))[0]
        if self.backend == "sentence_transformers" and self._st_model is not None:
            return self._embed_st_batch([text])[0]
        return self._embed_local(text)

embedding_service = EmbeddingService()