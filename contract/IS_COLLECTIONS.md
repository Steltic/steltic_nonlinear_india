# India NL RAG collection → corpus stem map

Canonical map: `snl/india_collections.py` (+ `snl/india_collection_stems.json`, regenerated from it; a test keeps
them equal).

Corpus: your IS corpus, built in the Steltic hub from your own licensed BIS PDFs (see CORPUS_FIX_LLM_INSTRUCTIONS.md).
Corpus root: `$INDIA_CORPUS_ROOT`, else a sibling corpus folder next to this repo, else the historical /workspace
path -- the same resolution as steltic_india (L-08).
The aliases file is `$RAG_ALIASES_FILE`, else `<corpus root>/indexes/aliases.json`. Live retrieval goes through
`RAG_API_URL` (the hub's IS corpus server, e.g. `http://127.0.0.1:8765/query`).

| collection= (either `engineering_standards_` or `engineering_standard_` prefix) | stem |
|---|---|
| `…_IS800` / `…_IS800_2026` | `IS_800_2026` (the fourth revision; the general IS 800 collection) |
| `…_IS800_2007` | `IS_800_2007` (the third revision, legacy projects) |
| `…_IS808` | `IS_808_2021` |
| `…_IS1161` | `IS_1161_2014` |
| `…_IS2062` | `IS_2062_Part_1_2025` |
| `…_IS18168` | `IS_18168_2023` (owner ruling D2: Table 1 Ry / Ru, 12.3.3.1 link rotation, 5.5 Ω) |
| `…_IS875_P1` … `…_IS875_P5` | `IS_875_Part_1_2026` … `IS_875_Part_5_1987` |
| `…_IS1893` / `…_IS1893_P1` | `IS_1893_Part_1_2016` |

**NL collections** (`NL_COLLECTIONS`: collect / review / revise): IS 1893, IS 800 (2026 and 2007), IS 18168, IS 2062, IS 808.
An NL job asks for the IS 800 edition its HR package used (`design/calc_package.json` `is800_edition`; `snl/is800.py`): `engineering_standards_IS800` for 2026, `engineering_standards_IS800_2007` for 2007.
**Mandatory every NL job:** `IS1893` (6.4.2 / Table 3 / Table 8 / 7.2.4 / 7.7.4 / 7.11.1) before quoting any value.
Load stems remain the HR package's responsibility via `load_plan`.

Never point this agent at the USA corpus (`/workspace/engineering_rag`).
