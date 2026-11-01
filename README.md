# MEMORA – Graph & Reasoning Engine

An evidence-based knowledge graph and hybrid retrieval component developed as part of the MEMORA project.

## My Contribution

Graph retrieval, hybrid retrieval, evidence verification, and reasoning.

## Modules

- Entity Extraction
- Entity Validation
- Relationship Extraction
- Relationship Validation
- Graph Ready Data
- Neo4j Import
- Graph Retrieval
- Hybrid Retrieval
- Experts Module

## Technology Stack

- Python
- Neo4j
- FAISS
- Sentence Transformers
- Hugging Face Transformers
- PyTorch
- Pandas
- NumPy
- Scikit-learn

## Setup

Install dependencies:

    pip install -r requirements.txt

Configure Neo4j and set the NEO4J_PASSWORD environment variable.

## Testing

    python run_regression_tests.py

    python -m reasoning.experts

## Development Status

Hybrid retrieval and Experts module implemented.
Decisions and Risks modules planned.

## Security

Never commit credentials, API keys, private datasets, or database backups.
