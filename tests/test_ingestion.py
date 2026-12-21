"""Unit tests for document ingestion, metadata extraction, and budget benchmarking."""

from __future__ import annotations

import unittest
from pathlib import Path

from app.ingestion import extract_budget_benchmarks, load_all_documents


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class TestIngestion(unittest.TestCase):
    def setUp(self) -> None:
        self.chunks = load_all_documents(DATA_DIR)

    def test_both_rag_sources_loaded(self) -> None:
        source_types = {str(c.metadata["source_type"]) for c in self.chunks}
        self.assertIn("transcript", source_types)
        self.assertIn("proposal", source_types)
        self.assertGreater(len(self.chunks), 50)

    def test_all_metadata_values_are_chroma_scalars(self) -> None:
        for chunk in self.chunks:
            for key, value in chunk.metadata.items():
                self.assertIsInstance(
                    value,
                    (str, int, float, bool),
                    msg=f"Non-scalar metadata {key}={value!r} in {chunk.chunk_id}",
                )

    def test_retail_budget_benchmarks_exact(self) -> None:
        bench = extract_budget_benchmarks(self.chunks, industry="retail")
        self.assertEqual(bench["count"], 2)
        self.assertEqual(bench["min_budget_usd"], 48500)
        self.assertEqual(bench["max_budget_usd"], 54000)
        self.assertEqual(bench["avg_budget_usd"], 51250)

    def test_all_ten_proposals_have_positive_budget(self) -> None:
        bench = extract_budget_benchmarks(self.chunks)
        self.assertEqual(bench["count"], 10)
        self.assertTrue(all(p["budget_usd"] > 0 for p in bench["proposals"]))

    def test_transcript_metadata_identifies_brightline(self) -> None:
        t_chunks = [c for c in self.chunks if c.metadata["source_type"] == "transcript"]
        self.assertGreater(len(t_chunks), 0)
        self.assertEqual(t_chunks[0].metadata["client_name"], "Brightline Retail Group")
        self.assertEqual(t_chunks[0].metadata["industry"], "retail")
        self.assertEqual(t_chunks[0].metadata["budget_usd"], 50000)


if __name__ == "__main__":
    unittest.main()
