# repomap

A codebase-indexing MCP server that gives a coding agent semantic search over a
Python repository — instead of grep or reading files blind, an agent asks
`search_codebase("retry logic for HTTP requests")` and gets back the most
relevant functions/classes, plus their direct callers and callees.

## How it works

1. **Parse** (`repomap/parse.py`) — tree-sitter walks every `.py` file in a
   repo and extracts each function, class, and method as a `Symbol`: its
   qualified name, kind, file, line range, source, the names it calls, and
   the file's import statements.
2. **Graph** (`repomap/graph.py`) — builds a `networkx` `DiGraph` of "A calls
   B" edges. Each edge also carries a **confidence** tag based on whether the
   caller's file actually imports something naming the callee:
   - `same_file` — caller and callee are in the same file.
   - `import_confirmed` — cross-file, but a real import backs the call.
   - `unconfirmed` — no import evidence found. This isn't proof the edge is
     wrong (a registry/dispatch pattern looks the same), but it's a real
     signal worth surfacing rather than hiding.
3. **Embed** (`repomap/embed.py`) — each symbol is embedded via Mistral's
   `codestral-embed` model.
4. **Cache** (`repomap/cache.py`) — the full index (symbols, graph, vectors)
   is cached to disk under `.repomap_cache/`, keyed by repo path + git HEAD
   commit, so repeated runs on an unchanged repo are free.
5. **Search** (`repomap/search.py`) — cosine similarity ranks symbols against
   a query; only symbols scoring `>= min_score` (default 0.60) qualify as a
   direct match at all — a vague query returns nothing rather than a
   low-confidence guess. Matches are then expanded one hop on the call graph
   to pull in their real callers/callees.
6. **Server** (`repomap/server.py`) — an MCP server (stdio transport) built
   on `mcp.server.fastmcp.FastMCP`, exposing one tool: `search_codebase`.

## Install

```bash
uv sync
```

Requires `MISTRAL_API_KEY` in the environment (or `~/.vibe/.env`) for the
embedding calls. Set `REPOMAP_STUB=1` to skip embedding entirely and return
three hardcoded results — useful for testing the MCP wiring without API cost.

## Register with vibe

Add to `~/.vibe/config.toml`:

```toml
[[mcp_servers]]
name = "repomap"
transport = "stdio"
command = "uv"
args = ["run", "--project", "/path/to/repomap", "python", "-m", "repomap.server", "--repo", "/path/to/your/project"]
env = { "MISTRAL_API_KEY" = "..." }
```

## Try it locally

```bash
uv run python demo_app.py
```

Opens a small local web UI (default port 8000) to build an index for any
repo, search it, and see the live call-graph diagram behind the results —
color-coded by match/confidence, with the real cosine similarity score shown
for every result.

```bash
uv run python test_repomap.py <repo_path> [--embed]
```

Quick smoke test: parses a repo, builds the graph, prints symbol/node/edge
counts, and (with `--embed` and a real API key) runs one sample search.

## A known, honest limitation

Graph edges are matched by bare call-name, not full static analysis — a
generic method name (`.get()`, `.run()`) can produce a false edge to an
unrelated symbol that happens to share the name. The `confidence` tag exists
specifically to make that visible rather than hidden: on a real ~7,700-symbol
codebase, roughly two-thirds of raw call-graph edges came back
`unconfirmed`. Treat `unconfirmed` results as a hint worth checking, not an
established fact.
