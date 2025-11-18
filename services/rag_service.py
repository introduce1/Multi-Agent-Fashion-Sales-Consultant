import os
import json
import asyncio
from typing import List, Dict, Any, Optional
from config.settings import get_settings
from .embedding_service import embedding_service
from .vector_store import VectorStore, vector_store

class RAGService:
    def __init__(self):
        s = get_settings()
        self.kb_path = os.path.join(str(s.PROJECT_ROOT), "data", "knowledge_base") if hasattr(s, "PROJECT_ROOT") else "data/knowledge_base"
        idx_path = os.path.join("data", "vector_store", "index.json")
        self.store = vector_store if vector_store.index_path == idx_path else VectorStore(idx_path)
        rcfg = getattr(s, "RAG_CONFIG", {})
        self.top_k = int(rcfg.get("top_k", 5))
        self.chunk_size = int(rcfg.get("chunk_size", 800))
        self.chunk_overlap = int(rcfg.get("chunk_overlap", 100))
        self.domain_map = rcfg.get("agent_domain_map", {
            "knowledge": None,
            "sales": ["product"],
            "order": ["faq"],
            "styling": ["product"],
        })

    async def ensure_index(self):
        self.store.load()
        if self.store.items:
            return
        await self.build_index()

    async def build_index(self):
        docs: List[Dict[str, Any]] = []
        files = []
        if os.path.isdir(self.kb_path):
            for name in os.listdir(self.kb_path):
                if name.endswith(".json"):
                    files.append(os.path.join(self.kb_path, name))
        texts: List[str] = []
        metas: List[Dict[str, Any]] = []
        for fp in files:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                base = os.path.basename(fp)
                for item in self._extract_items(data):
                    for chunk in self._chunk_text(item.get("text", "")):
                        texts.append(chunk)
                        meta = {"source": base}
                        for k, v in item.get("metadata", {}).items():
                            meta[k] = v
                        metas.append(meta)
            except Exception:
                pass
        if not texts:
            return
        embs = await embedding_service.embed_texts(texts)
        for i in range(len(texts)):
            docs.append({"id": f"kb_{i}", "text": texts[i], "metadata": metas[i], "embedding": embs[i]})
        self.store.add_documents(docs)

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        if not isinstance(data, dict):
            return items
        if "faqs" in data:
            for q in data.get("faqs", []):
                t = (q.get("question", "") + "\n" + q.get("answer", "")).strip()
                items.append({"text": t, "metadata": {"category": q.get("category", "faq")}})
        if "fabric_care_guide" in data:
            for _, v in data.get("fabric_care_guide", {}).items():
                parts = [v.get("name", ""), ",".join(v.get("characteristics", [])), ",".join(v.get("advantages", [])), ",".join(v.get("disadvantages", []))]
                ci = v.get("care_instructions", {})
                care = "\n".join([str(ci.get("washing", "")), str(ci.get("drying", "")), str(ci.get("ironing", "")), str(ci.get("storage", ""))])
                t = "\n".join([p for p in parts if p] + [care])
                items.append({"text": t.strip(), "metadata": {"category": "fabric"}})
        if "stain_removal" in data:
            for _, v in data.get("stain_removal", {}).items():
                t = (v.get("name", "") + "\n" + "\n".join(v.get("methods", []))).strip()
                items.append({"text": t, "metadata": {"category": "stain"}})
        if "seasonal_care" in data:
            for season, v in data.get("seasonal_care", {}).items():
                t = (season + "\n" + v.get("focus", "") + "\n" + "\n".join(v.get("tasks", [])) + "\n" + "\n".join(v.get("tips", []))).strip()
                items.append({"text": t, "metadata": {"category": "season"}})
        if "faq_categories" in data:
            for cat in data.get("faq_categories", []):
                cat_name = cat.get("category", "faq")
                for q in cat.get("questions", []):
                    t = (q.get("question", "") + "\n" + q.get("answer", "")).strip()
                    items.append({"text": t, "metadata": {"category": cat_name}})
        if "technical_categories" in data:
            for cat in data.get("technical_categories", []):
                cat_name = cat.get("category", "technical")
                for doc in cat.get("documents", []):
                    t = (doc.get("title", "") + "\n" + doc.get("content", "")).strip()
                    items.append({"text": t, "metadata": {"category": cat_name}})
        if "order_management" in data:
            om = data.get("order_management", {})
            for section in ["order_status", "order_operations", "logistics_management", "inventory_management", "payment_processing"]:
                v = om.get(section)
                if isinstance(v, dict):
                    for k2, v2 in v.items():
                        if isinstance(v2, dict):
                            t = json.dumps(v2, ensure_ascii=False)
                            items.append({"text": t, "metadata": {"category": "order"}})
        if "service_policies" in data:
            sp = data.get("service_policies", {})
            for k2, v2 in sp.items():
                t = json.dumps(v2, ensure_ascii=False)
                items.append({"text": t, "metadata": {"category": "policy"}})
        if "sales_process" in data or "product_categories" in data or "sales_techniques" in data:
            for k2, v2 in data.items():
                if k2 in ("sales_process", "product_categories", "sales_techniques", "seasonal_promotions"):
                    t = json.dumps(v2, ensure_ascii=False)
                    items.append({"text": t, "metadata": {"category": "sales"}})
        if "size_guide" in data or "body_type_guide" in data or "color_matching" in data or "occasion_dressing" in data:
            for k2, v2 in data.items():
                if k2 in ("size_guide", "body_type_guide", "color_matching", "occasion_dressing", "styling_tips"):
                    t = json.dumps(v2, ensure_ascii=False)
                    items.append({"text": t, "metadata": {"category": "styling"}})
        if "products" in data:
            for p in data.get("products", []):
                desc = p.get("description", "")
                feats = ", ".join(p.get("features", []))
                t = (p.get("name", "") + "\n" + desc + ("\n" + feats if feats else "")).strip()
                items.append({"text": t, "metadata": {"category": "product"}})
        if "competitor_analysis" in data:
            for c in data.get("competitor_analysis", []):
                adv = "\n".join(c.get("our_advantages", []))
                t = (c.get("competitor", "") + "\n" + adv).strip()
                items.append({"text": t, "metadata": {"category": "competitor"}})
        for k, v in data.items():
            if isinstance(v, str) and len(v) > 50:
                items.append({"text": v, "metadata": {"category": k}})
        return items

    def _chunk_text(self, text: str) -> List[str]:
        if not text:
            return []
        n = self.chunk_size
        o = self.chunk_overlap
        res = []
        i = 0
        L = len(text)
        while i < L:
            end = min(L, i + n)
            res.append(text[i:end])
            if end >= L:
                break
            i = end - o
            if i < 0:
                i = 0
        return res

    async def retrieve(self, query: str, domains: Optional[List[str]] = None, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        await self.ensure_index()
        emb = await embedding_service.embed_text(query)
        filters = None
        if domains:
            if len(domains) == 1:
                filters = {"category": domains[0]}
        k = top_k or self.top_k
        return self.store.similarity_search(emb, k, filters)

    async def get_agent_context(self, agent_type: str, query: str) -> str:
        domains = None
        dm = getattr(self, "domain_map", {})
        if agent_type in dm:
            domains = dm.get(agent_type)
        res = await self.retrieve(query, domains, self.top_k)
        parts = []
        for r in res:
            t = r.get("text", "")
            src = r.get("metadata", {}).get("source")
            cat = r.get("metadata", {}).get("category")
            head = []
            if cat:
                head.append(str(cat))
            if src:
                head.append(str(src))
            pre = " - ".join(head)
            if pre:
                parts.append(pre + "\n" + t)
            else:
                parts.append(t)
        return "\n\n".join(parts[:self.top_k])

rag_service = RAGService()