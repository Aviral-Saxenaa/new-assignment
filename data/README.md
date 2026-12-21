# Knowledge Base Documents (RAG Sources)

Two distinct document sources are ingested into **ChromaDB** with rich metadata for filtered vector retrieval:

## 1. Transcripts (`source_type="transcript"`)
| File | Client | Industry | Date | Budget Signals |
|---|---|---|---|---|
| `transcripts/client_transcript.txt` | Brightline Retail Group | `retail` | May 2026 | $50,000 stated / up to $120,000 discussed |

## 2. Past Proposals (`source_type="proposal"`)
| File | Client | Industry | Date | Total Cost |
|---|---|---|---|---|
| `proposals/proposal_retail.txt` | Cornerstone Home Goods | `retail` | Aug 2025 | $48,500 |
| `proposals/proposal_retail2.txt` | Northgate Sporting Goods | `retail` | Sep 2025 | $54,000 |
| `proposals/proposal_consulting.txt` | Vantage Consulting Partners | `consulting` | Oct 2025 | $71,500 |
| `proposals/proposal_fintech.txt` | Meridian Payment Solutions | `fintech` | Nov 2025 | $78,000 |
| `proposals/proposal_construction.txt` | Caldwell Construction Group | `construction` | Dec 2025 | $67,500 |
| `proposals/proposal_logistics.txt` | Hartwell Logistics Inc. | `logistics` | Jan 2026 | $72,000 |
| `proposals/proposal_distribution.txt` | Summit Food Distribution | `distribution` | Jan 2026 | $83,000 |
| `proposals/proposal_manufacturing.txt` | Redstone Manufacturing Co. | `manufacturing` | Feb 2026 | $94,000 |
| `proposals/proposal_healthcare.txt` | Lakeview Medical Group | `healthcare` | Mar 2026 | $61,000 |
| `proposals/proposal_fleet.txt` | Pinnacle Last-Mile Logistics | `fleet` | Mar 2026 | $89,500 |
