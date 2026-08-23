"""Quick smoke test for repomap: parse -> graph -> (optional) embed+search."""

from __future__ import annotations

import os
import sys

from repomap.graph import build_graph
from repomap.parse import extract_symbols


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: python test_repomap.py <repo_path> [--embed]", file=sys.stderr)
        sys.exit(1)

    repo_path = sys.argv[1]
    do_embed = "--embed" in sys.argv[2:]

    # Stage 1: parsing
    symbols = extract_symbols(repo_path)
    print(f"[1/3] extracted {len(symbols)} symbols from {repo_path}")
    for sym in symbols[:5]:
        print(f"  - {sym.kind:8s} {sym.name:40s} {sym.file}:{sym.start_line}-{sym.end_line}")

    # Stage 2: graph
    graph = build_graph(symbols)
    print(f"[2/3] graph: {graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges")

    # Stage 3: embeddings + search (optional, costs API calls)
    if not do_embed:
        print("[3/3] skipped (pass --embed to run embedding + search)")
        return
    if not os.environ.get("MISTRAL_API_KEY"):
        print("[3/3] skipped (MISTRAL_API_KEY not set)")
        return

    from repomap.embed import embed_query, embed_symbols
    from repomap.search import search

    print("[3/3] embedding symbols (this calls the Mistral API)...")
    vectors = embed_symbols(symbols)
    print(f"  embedded {len(vectors)} symbols, dim={vectors.shape[1] if len(vectors) else 0}")

    query = "http request retry logic"
    query_vec = embed_query(query)
    results = search(query_vec, symbols, vectors, graph, top_k=5)
    print(f"  query: {query!r} -> {len(results)} results (with 1-hop graph expansion)")
    for sym, via, confidence, score in results:
        print(
            f"  - [{via:5s}|{confidence:16s}|{score:.3f}] {sym.kind:8s} {sym.name:40s} "
            f"{sym.file}:{sym.start_line}-{sym.end_line}"
        )


if __name__ == "__main__":
    main()
