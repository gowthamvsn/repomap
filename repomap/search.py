"""Hybrid retrieval: cosine similarity over embeddings, then graph expansion."""

from __future__ import annotations

import networkx as nx
import numpy as np

from repomap.graph import expand_with_confidence
from repomap.parse import Symbol


def _cosine_sims(query_vec: np.ndarray, vectors: np.ndarray) -> np.ndarray:
    query_norm = np.linalg.norm(query_vec) + 1e-10
    vec_norms = np.linalg.norm(vectors, axis=1) + 1e-10
    return (vectors @ query_vec) / (vec_norms * query_norm)


def search(
    query_vec: np.ndarray,
    symbols: list[Symbol],
    vectors: np.ndarray,
    graph: nx.DiGraph,
    top_k: int = 5,
    include_unconfirmed: bool = False,
    min_score: float = 0.60,
) -> list[tuple[Symbol, str, str, float]]:
    """Returns (symbol, via, confidence, score) tuples.

    via is "match" (direct cosine hit) or "graph" (pulled in by 1-hop
    caller/callee expansion of the matches). confidence is "direct" for
    matches; for graph results it's "same_file"/"import_confirmed" (the
    caller's file imports something naming the callee) or "unconfirmed"
    (no import evidence - could be a real registry/dispatch call, or a
    name collision between unrelated symbols). score is the cosine
    similarity between the query and that symbol.

    Only symbols scoring >= min_score qualify as a "match"/seed at all - a
    weak, vague query (e.g. two fragment words) that doesn't clearly hit
    anything real should come back empty rather than surface a low-confidence
    top-5 that isn't actually about what was asked. If no symbol clears the
    threshold, this returns []. Graph results reachable from a qualifying
    seed are still returned regardless of their own score - their
    justification is the structural (caller/callee) relationship, not a
    semantic score.

    By default, "unconfirmed" graph results are also dropped entirely - only
    the direct matches and the graph results with real import evidence
    (same_file/import_confirmed) are returned. Pass include_unconfirmed=True
    to see the full, noisier expansion instead.
    """
    if len(symbols) == 0 or vectors is None or len(vectors) == 0:
        return []

    sims = _cosine_sims(query_vec, vectors)
    ranked = list(np.argsort(-sims))
    top_idx = [i for i in ranked[:top_k] if sims[i] >= min_score]
    seed_names = [symbols[i].name for i in top_idx]
    if not seed_names:
        return []

    score_by_name = {s.name: float(sims[i]) for i, s in enumerate(symbols)}
    confidence_by_name = expand_with_confidence(graph, seed_names, hops=1)
    name_to_symbol = {s.name: s for s in symbols}
    seed_set = set(seed_names)
    # Seeds first (in relevance order), then the rest of the expansion.
    ordered = seed_names + [n for n in confidence_by_name if n not in seed_set]
    return [
        (
            name_to_symbol[n],
            "match" if n in seed_set else "graph",
            "direct" if n in seed_set else confidence_by_name[n],
            score_by_name[n],
        )
        for n in ordered
        if n in name_to_symbol
        and (include_unconfirmed or n in seed_set or confidence_by_name[n] != "unconfirmed")
    ]
