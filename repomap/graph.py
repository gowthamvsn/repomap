"""Dependency graph over extracted symbols: edges mean "A calls B".

Edges also carry a `confidence` attribute, since matching calls to symbols by
bare name (no real import resolution) produces real false positives across
unrelated files that happen to share a name (a dict/requests `.get()` call
misread as calling an unrelated `ApiClient.get`, a stdlib `argparse.parse_args()`
call misread as calling an unrelated module-level `parse_args()`, etc.):

- "same_file": caller and callee are defined in the same file.
- "import_confirmed": cross-file, but the caller's file imports something that
  textually names the callee's class, module, or containing directory.
- "unconfirmed": cross-file, no such import evidence found.

"unconfirmed" is not proof the edge is wrong - a common registry/dispatch
pattern (iterating over a collection of classes imported under one name and
calling a shared method on each) also shows up as unconfirmed, since there is
no direct import of the individual target. It is a second signal to weigh, not
a hard true/false classification.
"""

from __future__ import annotations

import re
from pathlib import Path

import networkx as nx

from repomap.parse import Symbol

_WORD_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _symbol_import_tokens(sym: Symbol) -> set[str]:
    tokens = {sym.name.split(".", 1)[0]}
    path = Path(sym.file)
    tokens.add(path.stem)
    tokens.add(path.parent.name)
    return {t for t in tokens if t}


def _imports_mention(imports: list[str], tokens: set[str]) -> bool:
    for token in tokens:
        pattern = _WORD_RE_CACHE.get(token)
        if pattern is None:
            pattern = re.compile(rf"\b{re.escape(token)}\b")
            _WORD_RE_CACHE[token] = pattern
        for line in imports:
            if pattern.search(line):
                return True
    return False


def _edge_confidence(caller: Symbol, callee: Symbol) -> str:
    if caller.file == callee.file:
        return "same_file"
    if _imports_mention(caller.imports, _symbol_import_tokens(callee)):
        return "import_confirmed"
    return "unconfirmed"


def build_graph(symbols: list[Symbol]) -> nx.DiGraph:
    graph = nx.DiGraph()

    # last path component -> qualified name(s), for matching calls to symbols
    by_last_component: dict[str, list[str]] = {}
    by_name: dict[str, Symbol] = {}
    for sym in symbols:
        graph.add_node(sym.name, kind=sym.kind, file=sym.file)
        by_name[sym.name] = sym
        last = sym.name.rsplit(".", 1)[-1]
        by_last_component.setdefault(last, []).append(sym.name)

    for sym in symbols:
        for called in sym.calls:
            for target_name in by_last_component.get(called, []):
                if target_name == sym.name:
                    continue
                confidence = _edge_confidence(sym, by_name[target_name])
                graph.add_edge(sym.name, target_name, confidence=confidence)

    return graph


_CONF_RANK = {"unconfirmed": 0, "import_confirmed": 1, "same_file": 1}


def expand(graph: nx.DiGraph, seed_names: list[str], hops: int = 1) -> set[str]:
    """Return seeds plus their callers and callees within `hops` hops."""
    result: set[str] = set(n for n in seed_names if n in graph)
    frontier = set(result)

    for _ in range(hops):
        next_frontier: set[str] = set()
        for node in frontier:
            next_frontier.update(graph.successors(node))
            next_frontier.update(graph.predecessors(node))
        next_frontier -= result
        result.update(next_frontier)
        frontier = next_frontier

    return result


def expand_with_confidence(
    graph: nx.DiGraph, seed_names: list[str], hops: int = 1
) -> dict[str, str]:
    """Like `expand`, but maps each non-seed node to the best confidence
    ("same_file"/"import_confirmed" beats "unconfirmed") among the edges that
    connected it to the expansion frontier."""
    seeds = set(n for n in seed_names if n in graph)
    result: dict[str, str] = {}
    frontier = set(seeds)

    for _ in range(hops):
        next_frontier: set[str] = set()
        for node in frontier:
            for nb in graph.successors(node):
                _record(result, seeds, nb, graph.edges[node, nb].get("confidence", "unconfirmed"))
                next_frontier.add(nb)
            for nb in graph.predecessors(node):
                _record(result, seeds, nb, graph.edges[nb, node].get("confidence", "unconfirmed"))
                next_frontier.add(nb)
        next_frontier -= seeds
        frontier = next_frontier

    return result


def _record(result: dict[str, str], seeds: set[str], node: str, confidence: str) -> None:
    if node in seeds:
        return
    if node not in result or _CONF_RANK[confidence] > _CONF_RANK[result[node]]:
        result[node] = confidence
