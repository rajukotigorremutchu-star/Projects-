"""chunkbench: compare RAG chunking strategies by what retrieval actually returns.

Modules:
    corpus     load Markdown documents and labeled questions, locate evidence spans
    chunkers   fixed-window, sentence-packing and heading-aware chunkers
    retrieve   BM25 index over chunks
    evaluate   per-strategy retrieval metrics against evidence spans
    cli        ``python -m chunkbench run``
"""

__version__ = "0.1.0"
