from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import chromadb
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder, SentenceTransformer

from app.config import get_settings
from app.db import get_db
from app.models import Citation, RagQueryResponse
from app.services.llm import get_gemini


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z0-9]+", text.lower())


class HybridRAGEngine:
    def __init__(self) -> None:
        settings = get_settings()
        self.chroma_client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
        self.collection = self.chroma_client.get_or_create_collection(
            name="tender_chunks",
            metadata={"hnsw:space": "cosine"},
        )
        self._embedder: Optional[SentenceTransformer] = None
        self._reranker: Optional[CrossEncoder] = None

    @property
    def embedder(self) -> SentenceTransformer:
        if self._embedder is None:
            self._embedder = SentenceTransformer("all-MiniLM-L6-v2")
        return self._embedder

    @property
    def reranker(self) -> Optional[CrossEncoder]:
        if self._reranker is None:
            try:
                self._reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
            except Exception:
                self._reranker = None
        return self._reranker

    async def index_chunks(self, chunks: List[Dict[str, Any]]) -> int:
        if not chunks:
            return 0
        db = get_db()
        # Save raw chunks to MongoDB for BM25 + citation lookup
        await db["chunks"].insert_many([dict(c) for c in chunks])

        texts = [c["text"] for c in chunks]
        embeddings = self.embedder.encode(texts, show_progress_bar=False).tolist()
        ids = [c["chunk_id"] for c in chunks]
        metadatas = [
            {
                "tender_id": c["tender_id"],
                "tender_title": c["tender_title"],
                "doc_type": c["doc_type"],
                "page_number": int(c["page_number"]),
            }
            for c in chunks
        ]
        self.collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )
        return len(chunks)

    async def delete_tender_chunks(self, tender_id: str) -> None:
        db = get_db()
        await db["chunks"].delete_many({"tender_id": tender_id})
        try:
            self.collection.delete(where={"tender_id": tender_id})
        except Exception:
            pass

    def _build_chroma_where(
        self,
        tender_ids: Optional[List[str]] = None,
        doc_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        clauses: List[Dict[str, Any]] = []
        if tender_ids:
            clauses.append({"tender_id": {"$in": tender_ids}})
        if doc_type:
            clauses.append({"doc_type": doc_type})
        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    async def _hybrid_retrieve_single(
        self,
        sub_query: str,
        tender_ids: Optional[List[str]] = None,
        doc_type: Optional[str] = None,
        candidate_k: int = 12,
    ) -> List[Dict[str, Any]]:
        db = get_db()
        # 1. Dense Vector Search (ChromaDB) with metadata filtering
        where_filter = self._build_chroma_where(tender_ids=tender_ids, doc_type=doc_type)
        query_emb = self.embedder.encode([sub_query], show_progress_bar=False).tolist()[0]

        total_count = self.collection.count()
        if total_count == 0:
            return []

        n_results = min(candidate_k, total_count)
        chroma_res = self.collection.query(
            query_embeddings=[query_emb],
            n_results=n_results,
            where=where_filter,
        )

        dense_docs: Dict[str, Dict[str, Any]] = {}
        dense_ranks: Dict[str, int] = {}
        ids_list = chroma_res.get("ids", [[]])[0]
        docs_list = chroma_res.get("documents", [[]])[0]
        metas_list = chroma_res.get("metadatas", [[]])[0]

        for rank, (cid, text, meta) in enumerate(zip(ids_list, docs_list, metas_list), start=1):
            dense_ranks[cid] = rank
            dense_docs[cid] = {
                "chunk_id": cid,
                "text": text,
                "tender_id": meta.get("tender_id", ""),
                "tender_title": meta.get("tender_title", ""),
                "doc_type": meta.get("doc_type", "NIT/RFP"),
                "page_number": int(meta.get("page_number", 1)),
            }

        # 2. Sparse Keyword Search (BM25) over MongoDB chunks matching metadata filter
        mongo_filter: Dict[str, Any] = {}
        if tender_ids:
            mongo_filter["tender_id"] = {"$in": tender_ids}
        if doc_type:
            mongo_filter["doc_type"] = doc_type

        cursor = db["chunks"].find(mongo_filter, {"_id": 0}).limit(1500)
        mongo_chunks = await cursor.to_list(length=1500)

        bm25_ranks: Dict[str, int] = {}
        if mongo_chunks:
            tokenized_corpus = [_tokenize(c["text"]) for c in mongo_chunks]
            bm25 = BM25Okapi(tokenized_corpus)
            scores = bm25.get_scores(_tokenize(sub_query))
            scored_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:candidate_k]
            for rank, idx in enumerate(scored_indices, start=1):
                if scores[idx] <= 0:
                    continue
                c = mongo_chunks[idx]
                cid = c["chunk_id"]
                bm25_ranks[cid] = rank
                if cid not in dense_docs:
                    dense_docs[cid] = {
                        "chunk_id": cid,
                        "text": c["text"],
                        "tender_id": c["tender_id"],
                        "tender_title": c["tender_title"],
                        "doc_type": c.get("doc_type", "NIT/RFP"),
                        "page_number": int(c.get("page_number", 1)),
                    }

        # 3. Reciprocal Rank Fusion (RRF)
        rrf_k = 60
        fused: List[Dict[str, Any]] = []
        for cid, doc in dense_docs.items():
            score = 0.0
            if cid in dense_ranks:
                score += 1.0 / (rrf_k + dense_ranks[cid])
            if cid in bm25_ranks:
                score += 1.0 / (rrf_k + bm25_ranks[cid])
            doc["rrf_score"] = score
            fused.append(doc)

        fused.sort(key=lambda x: x["rrf_score"], reverse=True)
        return fused[:candidate_k]

    async def query(
        self,
        query: str,
        tender_ids: Optional[List[str]] = None,
        doc_type: Optional[str] = None,
        top_k: int = 6,
        use_decomposition: bool = True,
        use_reranker: bool = True,
    ) -> RagQueryResponse:
        gemini = get_gemini()

        # Agentic step 1: Decide query decomposition
        sub_queries = [query]
        strategy = "Hybrid Search (Dense + BM25 RRF)"
        if use_decomposition and len(query.split()) > 6:
            sub_queries = gemini.decompose_query(query)
            if len(sub_queries) > 1:
                strategy = "Agentic Query Decomposition + Hybrid Search (RRF)"

        # Multi-query / multi-document retrieval
        merged_by_id: Dict[str, Dict[str, Any]] = {}
        for sq in sub_queries:
            candidates = await self._hybrid_retrieve_single(
                sub_query=sq,
                tender_ids=tender_ids,
                doc_type=doc_type,
                candidate_k=10,
            )
            for c in candidates:
                cid = c["chunk_id"]
                if cid not in merged_by_id or c["rrf_score"] > merged_by_id[cid]["rrf_score"]:
                    merged_by_id[cid] = c

        candidates_all = list(merged_by_id.values())
        if not candidates_all:
            return RagQueryResponse(
                answer="No indexed tender documents matched your query. Please upload a tender PDF or seed demo tenders first.",
                sub_queries=sub_queries,
                strategy=strategy,
                citations=[],
            )

        # Cross-Encoder Reranking
        if use_reranker and self.reranker is not None:
            pairs = [(query, c["text"]) for c in candidates_all]
            ce_scores = self.reranker.predict(pairs)
            for c, s in zip(candidates_all, ce_scores):
                c["final_score"] = float(s)
            candidates_all.sort(key=lambda x: x["final_score"], reverse=True)
            strategy += " + Cross-Encoder Reranker"
        else:
            for c in candidates_all:
                c["final_score"] = float(c["rrf_score"])
            candidates_all.sort(key=lambda x: x["final_score"], reverse=True)

        top_chunks = candidates_all[:top_k]

        # Build grounded prompt with page-level citation markers
        context_blocks: List[str] = []
        for idx, c in enumerate(top_chunks, start=1):
            context_blocks.append(
                f"[Source {idx} | Tender: {c['tender_title']} ({c['tender_id']}) | {c['doc_type']} | Page {c['page_number']}]\n{c['text']}"
            )
        context_str = "\n\n---\n\n".join(context_blocks)

        prompt = f"""
Answer the user's question using ONLY the tender excerpts below.
Rules:
1. Cite exact page numbers and tender names inline, e.g., (Tender Title, Page 14).
2. If comparing multiple tenders, use a clear bulleted comparison or markdown table.
3. If the answer is not in the provided excerpts, state clearly what is missing.
4. Keep the language simple and actionable for an Indian small business (MSME) owner.

USER QUESTION:
{query}

RETRIEVED TENDER EXCERPTS:
{context_str}
"""
        answer = gemini.generate_text(
            prompt=prompt,
            system_instruction="You are TenderLens, an AI tender advisor for Indian MSMEs. Never invent numbers, dates, or eligibility clauses.",
        )

        citations = [
            Citation(
                tender_id=c["tender_id"],
                tender_title=c["tender_title"],
                page_number=c["page_number"],
                doc_type=c["doc_type"],
                score=round(float(c["final_score"]), 4),
                snippet=c["text"][:260] + ("..." if len(c["text"]) > 260 else ""),
            )
            for c in top_chunks
        ]

        return RagQueryResponse(
            answer=answer,
            sub_queries=sub_queries,
            strategy=strategy,
            citations=citations,
        )


_rag_engine: Optional[HybridRAGEngine] = None


def get_rag_engine() -> HybridRAGEngine:
    global _rag_engine
    if _rag_engine is None:
        _rag_engine = HybridRAGEngine()
    return _rag_engine
