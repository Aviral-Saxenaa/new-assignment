"""CLI script to ingest client transcripts and past proposals into ChromaDB."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import settings
from app.rag import ChromaVectorStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest RAG documents into ChromaDB.")
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir, help="Directory containing transcripts/ and proposals/")
    parser.add_argument("--reset", action="store_true", help="Drop and rebuild the ChromaDB collection before ingesting")
    args = parser.parse_args()

    store = ChromaVectorStore()
    stats = store.ingest_directory(args.data_dir, reset=args.reset)
    print("Ingestion complete:")
    print(json.dumps(stats, indent=2))

    print("\nSample query 1 (source_type='transcript'):")
    hits_t = store.search(
        "budget constraints and existing system integrations",
        n_results=2,
        source_type="transcript",
    )
    for hit in hits_t:
        print(f"  - [{hit['similarity']:.3f}] {hit['metadata']['filename']} ({hit['metadata']['section']})")

    print("\nSample query 2 (source_type='proposal', industry='retail'):")
    hits_p = store.search(
        "multi-store inventory sync Shopify PostgreSQL cost timeline",
        n_results=2,
        source_type="proposal",
        industry="retail",
    )
    for hit in hits_p:
        print(
            f"  - [{hit['similarity']:.3f}] {hit['metadata']['client_name']} "
            f"(${hit['metadata']['budget_usd']:,} | {hit['metadata']['section']})"
        )


if __name__ == "__main__":
    main()
