"""MCP server (stdio transport) exposing codebase search to a coding agent."""

from __future__ import annotations

import argparse
import json
import os
import sys

from mcp.server.fastmcp import FastMCP

from repomap.cache import Index, load_or_build_index, save_index

mcp = FastMCP("repomap")

_index: Index | None = None

_STUB_RESULTS = [
    {
        "symbol": "Session.request",
        "kind": "method",
        "file": "requests/sessions.py",
        "lines": "500-587",
        "snippet": (
            "def request(self, method, url, params=None, data=None,\n"
            "            headers=None, cookies=None, files=None, auth=None,\n"
            "            timeout=None, allow_redirects=True, proxies=None,\n"
            "            hooks=None, stream=None, verify=None, cert=None,\n"
            "            json=None):"
        ),
        "via": "match",
        "confidence": "direct",
        "score": 0.42,
    },
    {
        "symbol": "HTTPAdapter.send",
        "kind": "method",
        "file": "requests/adapters.py",
        "lines": "600-667",
        "snippet": (
            "def send(self, request, stream=False, timeout=None,\n"
            "         verify=True, cert=None, proxies=None):\n"
            '    """Sends PreparedRequest object. Returns Response object."""\n'
            "    try:\n"
            "        conn = self.get_connection_with_tls_context("
        ),
        "via": "match",
        "confidence": "direct",
        "score": 0.42,
    },
    {
        "symbol": "Retry.increment",
        "kind": "method",
        "file": "urllib3/util/retry.py",
        "lines": "480-540",
        "snippet": (
            "def increment(self, method=None, url=None, response=None,\n"
            "              error=None, _pool=None, _stacktrace=None):\n"
            '    """Return a new Retry object with incremented retry counters."""\n'
            "    if self.total is False and error:\n"
            "        raise reraise(type(error), error, _stacktrace)"
        ),
        "via": "match",
        "confidence": "direct",
        "score": 0.42,
    },
]


def _snippet(source: str, lines: int = 5) -> str:
    return "\n".join(source.splitlines()[:lines])


@mcp.tool()
def search_codebase(query: str, top_k: int = 5) -> str:
    """Semantic search over the codebase. Returns the most relevant functions/classes
    for a task or bug description, plus their direct callers and callees. Use this
    FIRST before grep or reading files. Each result has "via": "match" (a direct
    semantic hit) or "graph" (pulled in because it calls, or is called by, a match),
    plus "confidence": "direct" for matches, or for graph results "same_file"/
    "import_confirmed" (real import evidence links the two files) vs "unconfirmed"
    (no import evidence - treat with more suspicion; it may be a name collision
    between unrelated code, not an actual call). "score" is the cosine
    similarity (0-1) between the query and that symbol, shown even for graph
    results - a low score there means it was pulled in by a caller/callee
    link, not because it matched the query text."""
    if os.environ.get("REPOMAP_STUB") == "1":
        return json.dumps(_STUB_RESULTS[:top_k])

    assert _index is not None, "index not loaded"

    from repomap.embed import embed_query, embed_symbols
    from repomap.search import search as run_search

    if _index.vectors is None:
        print("[repomap] no cached embeddings, embedding symbols now...", file=sys.stderr)
        _index.vectors = embed_symbols(_index.symbols)
        _index.vector_names = [s.name for s in _index.symbols]
        save_index(_index)

    query_vec = embed_query(query)
    results = run_search(query_vec, _index.symbols, _index.vectors, _index.graph, top_k=top_k)

    out = [
        {
            "symbol": sym.name,
            "kind": sym.kind,
            "file": sym.file,
            "lines": f"{sym.start_line}-{sym.end_line}",
            "snippet": _snippet(sym.source),
            "via": via,
            "confidence": confidence,
            "score": round(score, 4),
        }
        for sym, via, confidence, score in results
    ]
    return json.dumps(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="repomap MCP server")
    parser.add_argument("--repo", default=".", help="path to the repo to index")
    args = parser.parse_args()

    global _index
    _index = load_or_build_index(args.repo)

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
