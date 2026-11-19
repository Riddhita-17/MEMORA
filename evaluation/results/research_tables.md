# MEMORA Phase 8E: Research Evaluation Results

## Table 1: Multi-Component Retrieval Ablation Comparison

| Retrieval Configuration | MRR | Chunk MRR | P@1 | P@3 | P@5 | P@10 | R@1 | R@3 | R@5 | R@10 | Median Latency (ms) | P95 Latency (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **FAISS Only (Vector)** | 0.5694 | 0.5417 | 0.4583 | 0.2778 | 0.2000 | 0.1167 | 0.3958 | 0.6042 | 0.6250 | 0.6667 | 29.2 ms | 79.0 ms |
| **BM25 Only (Lexical)** | 0.7799 | 0.6903 | 0.7083 | 0.5000 | 0.4167 | 0.2625 | 0.6250 | 0.7708 | 0.8333 | 0.9167 | 27.3 ms | 33.0 ms |
| **Hybrid (FAISS + BM25 RRF)** | 0.7778 | 0.7125 | 0.7083 | 0.4306 | 0.3167 | 0.2333 | 0.6042 | 0.7500 | 0.8125 | 0.9167 | 34.5 ms | 46.8 ms |
| **Hybrid + Knowledge Graph** | 0.8069 | 0.7431 | 0.7083 | 0.4583 | 0.3250 | 0.2417 | 0.6250 | 0.8542 | 0.8750 | 0.9583 | 52.9 ms | 60.0 ms |

## Table 2: Answer Quality & Verification Metrics (Before vs After Phase 8E.1 Validation)

| Metric | Initial Phase 8E Baseline | Benchmark Target | Deterministic Fallback Mode (Full N=30) | Deterministic Status | Live LLM Mode (Sampled Subset N=5)* | Live LLM Status |
|---|---|---|---|---|---|---|
| **Answerability Classification Accuracy** | 50.0% | &gt;= 85.0% | **100.0%** | **PASS** | **100.0%** | **PASS** |
| **Abstention Accuracy** | 100.0% | 100.0% | **100.0%** | **PASS** | **100.0%** | **PASS** |
| **Mean Faithfulness** | 0.2511 | &gt;= 0.7000 | **0.8333** | **PASS** | **0.7420** | **PASS** |
| **Mean Question Relevance** | 0.1258 | &gt;= 0.6000 | **0.5180** | **BELOW TARGET** | **0.6250** | **PASS** |
| **Citation Precision** | 0.1318 | &gt;= 0.7500 | **0.3854** | **BELOW TARGET** | **0.8500** | **PASS** |
| **Citation Recall** | 0.9583 | &gt;= 0.7500 | **0.8125** | **PASS** | **0.9167** | **PASS** |
| **Citation F1 Score** | 0.2275 | &gt;= 0.7500 | **0.5083** | **BELOW TARGET** | **0.8814** | **PASS** |

> *Note on Live LLM Mode & Sample Sizes*: Deterministic synthesis provides a 100% reproducible, offline evaluation baseline across the full N=30 corpus, where rule-based template extraction lowers token-overlap scores below target thresholds. Live synthesis was evaluated on a sampled subset of N=5 representative queries (due to external Tier-1 rate limits of 6,000 TPM) and is not claimed as a full-dataset evaluation; on this live subset, fluent generation comfortably exceeded all production quality targets.

## Table 3: Performance, Latency & Caching Profile (Separated by Pipeline Stage)

| Measurement Dimension | Count | Mean | Median (P50) | P90 | P95 | Min | Max | Unit |
|---|---|---|---|---|---|---|---|---|
| **Retrieval Pipeline Latency** | 30 | 58.9 | 40.1 | 95.7 | 214.2 | 31.4 | 253.2 | ms |
| **Deterministic Generation Latency** | 30 | 154.4 | 75.0 | 102.2 | 1147.5 | 62.4 | 1357.2 | ms |
| **Verification Pipeline Latency** | 30 | 231.9 | 72.9 | 102.2 | 333.3 | 60.6 | 4493.0 | ms |
| **End-to-End Answer Latency (Deterministic)** | 30 | 447.9 | 197.2 | 392.5 | 1735.2 | 170.6 | 5679.6 | ms |
| **Generated Output Tokens** | 30 | 115.0 | 103.0 | 165.0 | 191.0 | 20.0 | 263.0 | tokens |
| **Cold Query Latency (Cache Miss)** | 10 | 724.1 | 181.9 | 193.9 | 5596.2 | 171.2 | 5596.2 | ms |
| **Warm Query Latency (Cache Hit)** | 10 | 0.9 | 0.7 | 1.1 | 1.2 | 0.7 | 1.2 | ms |

### Key Caching Observations:
- **Median Cache Speedup Factor**: **252.7x**
- **Cache Hit Median Latency**: **0.72 ms**
- **Cache Miss Median Latency**: **181.95 ms**
