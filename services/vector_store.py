import os
import json
from typing import List, Dict, Any, Optional
import numpy as np

class VectorStore:
    def __init__(self, index_path: str = "data/vector_store/index.json"):
        self.index_path = index_path
        self.items: List[Dict[str, Any]] = []
        self._matrix: Optional[np.ndarray] = None

    def load(self):
        try:
            if os.path.isfile(self.index_path):
                with open(self.index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.items = data.get("items", [])
                self._rebuild_matrix()
        except Exception:
            self.items = []
            self._matrix = None

    def _ensure_dir(self):
        d = os.path.dirname(self.index_path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)

    def _rebuild_matrix(self):
        if not self.items:
            self._matrix = None
            return
        arr = []
        for it in self.items:
            e = it.get("embedding")
            if isinstance(e, list):
                arr.append(np.array(e, dtype=np.float32))
            else:
                arr.append(np.array(e, dtype=np.float32))
        self._matrix = np.vstack(arr) if arr else None

    def add_documents(self, docs: List[Dict[str, Any]]):
        for d in docs:
            emb = d.get("embedding")
            if isinstance(emb, np.ndarray):
                d["embedding"] = emb.tolist()
            self.items.append(d)
        self._ensure_dir()
        try:
            with open(self.index_path, "w", encoding="utf-8") as f:
                json.dump({"items": self.items}, f, ensure_ascii=False)
        except Exception:
            pass
        self._rebuild_matrix()

    def _cosine(self, a: np.ndarray, b: np.ndarray) -> float:
        na = np.linalg.norm(a)
        nb = np.linalg.norm(b)
        if na == 0 or nb == 0:
            return 0.0
        return float((a @ b) / (na * nb))

    def similarity_search(self, query_emb: Any, top_k: int = 5, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        if isinstance(query_emb, list):
            q = np.array(query_emb, dtype=np.float32)
        elif isinstance(query_emb, np.ndarray):
            q = query_emb.astype(np.float32)
        else:
            q = np.array(query_emb, dtype=np.float32)
        if self._matrix is None or not self.items:
            return []
        scores = []
        for i, it in enumerate(self.items):
            if filters:
                ok = True
                for k, v in filters.items():
                    if str(it.get("metadata", {}).get(k)) != str(v):
                        ok = False
                        break
                if not ok:
                    scores.append((-1.0, i))
                    continue
            s = self._cosine(q, self._matrix[i])
            scores.append((s, i))
        scores.sort(key=lambda x: x[0], reverse=True)
        res = []
        count = 0
        for s, idx in scores:
            if s < 0:
                continue
            res.append({"score": s, **self.items[idx]})
            count += 1
            if count >= top_k:
                break
        return res

vector_store = VectorStore()