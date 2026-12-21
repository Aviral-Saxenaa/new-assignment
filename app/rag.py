"""ChromaDB vector store wrapper with structured metadata filtering."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from app.config import settings
from app.ingestion import DocumentChunk, extract_budget_benchmarks, load_all_documents


def build_where_filter(
    *,
    source_type: str | None = None,
    industry: str | None = None,
    client_name: str | None = None,
    section: str | None = None,
    max_budget_usd: int | None = None,
    min_year: int | None = None,
) -> dict[str, Any] | None:
    """Build a valid ChromaDB metadata filter dict using $and / comparison operators."""
    clauses: list[dict[str, Any]] = []

    if source_type:
        clauses.append({"source_type": {"$eq": source_type.lower()}})
    if industry:
        clauses.append({"industry": {"$eq": industry.lower()}})
    if client_name:
        clauses.append({"client_name": {"$eq": client_name}})
    if section:
        clauses.append({"section": {"$eq": section.lower()}})
    if max_budget_usd is not None:
        clauses.append({"budget_usd": {"$lte": int(max_budget_usd)}})
    if min_year is not None:
        clauses.append({"year": {"$gte": int(min_year)}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class ChromaVectorStore:
    """Persistent ChromaDB store using local ONNX embeddings (all-MiniLM-L6-v2)."""

    def __init__(
        self,
        persist_dir: Path | str | None = None,
        collection_name: str | None = None,
    ) -> None:
        self.persist_dir = Path(persist_dir) if persist_dir is not None else settings.chroma_persist_dir
        self.collection_name = collection_name or settings.chroma_collection_name
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = None
        self._collection = None

    def _get_collection(self):
        if self._collection is not None:
            return self._collection

        import chromadb
        from chromadb.utils import embedding_functions

        self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        embed_fn = embedding_functions.DefaultEmbeddingFunction()
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=embed_fn,
            metadata={"hnsw:space": "cosine"},
        )
        return self._collection

    def reset(self) -> None:
        """Delete and recreate the collection for clean re-ingestion."""
        import chromadb

        client = self._client or chromadb.PersistentClient(path=str(self.persist_dir))
        try:
            client.delete_collection(name=self.collection_name)
        except Exception:
            pass
        self._client = client
        self._collection = None
        self._get_collection()

    def upsert_chunks(self, chunks: list[DocumentChunk], batch_size: int = 64) -> int:
        """Idempotently upsert document chunks into ChromaDB."""
        if not chunks:
            return 0
        collection = self._get_collection()
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            collection.upsert(
                ids=[c.chunk_id for c in batch],
                documents=[c.text for c in batch],
                metadatas=[c.metadata for c in batch],
            )
        return len(chunks)

    def ingest_directory(self, data_dir: Path | str | None = None, *, reset: bool = False) -> dict[str, Any]:
        """Load both RAG sources from disk and persist them in ChromaDB."""
        if reset:
            self.reset()
        chunks = load_all_documents(data_dir or settings.data_dir)
        count = self.upsert_chunks(chunks)
        stats = self.get_stats()
        stats["ingested_chunks"] = count
        return stats

    def search(
        self,
        query: str,
        *,
        n_results: int = 5,
        source_type: str | None = None,
        industry: str | None = None,
        client_name: str | None = None,
        section: str | None = None,
        max_budget_usd: int | None = None,
        min_year: int | None = None,
    ) -> list[dict[str, Any]]:
        """Semantic vector search with structured metadata filtering."""
        collection = self._get_collection()
        if collection.count() == 0:
            return []

        where = build_where_filter(
            source_type=source_type,
            industry=industry,
            client_name=client_name,
            section=section,
            max_budget_usd=max_budget_usd,
            min_year=min_year,
        )
        kwargs: dict[str, Any] = {
            "query_texts": [query],
            "n_results": min(n_results, collection.count()),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where

        raw = collection.query(**kwargs)
        ids = (raw.get("ids") or [[]])[0]
        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        hits: list[dict[str, Any]] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, dists):
            hits.append(
                {
                    "id": cid,
                    "text": doc,
                    "metadata": meta,
                    "distance": round(float(dist), 4),
                    "similarity": round(max(0.0, 1.0 - float(dist)), 4),
                }
            )
        return hits

    def get_budget_benchmarks(self, industry: str | None = None) -> dict[str, Any]:
        """Compute budget benchmarks from proposal metadata stored in ChromaDB."""
        chunks = load_all_documents(settings.data_dir)
        return extract_budget_benchmarks(chunks, industry=industry)

    def get_stats(self) -> dict[str, Any]:
        """Return chunk counts broken down by source_type and industry."""
        collection = self._get_collection()
        total = collection.count()
        if total == 0:
            return {"total_chunks": 0, "by_source_type": {}, "by_industry": {}}

        meta_dump = collection.get(include=["metadatas"]).get("metadatas") or []
        source_counts = Counter(str(m.get("source_type", "unknown")) for m in meta_dump)
        industry_counts = Counter(str(m.get("industry", "unknown")) for m in meta_dump)
        return {
            "collection": self.collection_name,
            "total_chunks": total,
            "by_source_type": dict(sorted(source_counts.items())),
            "by_industry": dict(sorted(industry_counts.items())),
        }
