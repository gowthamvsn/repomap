# repomap — Iteration Log

Chronological record of every change made while building repomap, 2026-08-22.

---

### 2026-08-22 10:31 — Project scaffold created
Ran `uv init --name repomap --python 3.12` in `D:\Mistral_AI`, which also initialized a local git repo since none existed and generated `pyproject.toml`, `.gitignore`, `.python-version`.
`uv init` defaulted to a `src/repomap` layout, which doesn't match the flat `repomap/` layout the spec required.

### 2026-08-22 10:32 — Restructured to flat package layout
Moved `src/repomap/` to `./repomap/` and removed the now-empty `src/` directory so the package sits directly under the project root as specified.
Rewrote `pyproject.toml`'s build-system from `uv_build` to `hatchling` with `[tool.hatch.build.targets.wheel] packages = ["repomap"]`, since `uv_build` assumes a src-layout by default.

### 2026-08-22 10:34 — Hardened `.gitignore`
Added `.env`, `.repomap_cache/`, and `target_repos/` to `.gitignore` so the Mistral API key, the disk index cache, and the cloned test repo never get committed.
This was done before creating any of those paths, so nothing sensitive was ever exposed to git tracking.

### 2026-08-22 10:34 — Stored Mistral API key locally
User supplied a Mistral API key mid-session; saved it to a new `.env` file (`MISTRAL_API_KEY=...`) rather than pasting it into any config or source file.
`.env` is gitignored and the key is never echoed back in chat output or logged to stderr.

### 2026-08-22 10:35 — `parse.py` implemented and self-corrected
Wrote tree-sitter-based symbol extraction: walks `*.py` files (skipping `.venv`, `.git`, `node_modules`, `tests`, `__pycache__`), producing `Symbol` dataclasses with qualified names, kind, line ranges, source, calls, and file imports.
Simplified the initial `kind` classification logic (removed a confusing/dead conditional) in favor of a clean post-pass that reclassifies `function` → `method` when the immediate parent is a class defined in the same file.

### 2026-08-22 10:35 — `graph.py` implemented
Built `build_graph(symbols)` using networkx `DiGraph`, matching call names to symbols by last-path-component (e.g. `obj.method()` → `method`), plus `expand(graph, seeds, hops)` doing BFS over both successors and predecessors.
Verified against a synthetic sample (`helper`, `Foo.bar`, `Foo.baz`, nested `inner`) confirming correct method/function classification and correct edges (`Foo.bar → helper`, `Foo.bar → Foo.baz`, etc.).

### 2026-08-22 10:36 — Verified parse+graph against real code
Ran `extract_symbols('.')` and `build_graph()` against repomap's own source (18 symbols at that point) to confirm the pipeline runs end-to-end before building further stages.
No code changes; this was a pure verification checkpoint requested by the "work incrementally" instruction.

### 2026-08-22 10:37 — `search.py` implemented
Wrote hybrid retrieval: cosine similarity of the query vector against all symbol vectors, top_k selection via `argsort`, then 1-hop graph expansion of the seed symbols via `graph.py`'s `expand()`.
Seeds are ordered first (by relevance) followed by the rest of the expansion set, so callers/callees don't bury the direct hits.

### 2026-08-22 10:38 — `server.py` implemented, `mcp` version pinned
Discovered the latest installed `mcp` package (2.0.0) had just undergone a full rewrite that removed `mcp.server.fastmcp.FastMCP` entirely; pinned `mcp>=1.9,<2` in `pyproject.toml` (resolved to 1.29.0) to keep the spec's required `FastMCP` API.
Wrote `server.py` with the `search_codebase` tool, `REPOMAP_STUB=1` short-circuit returning 3 hardcoded fake results, and `--repo` CLI arg wired to `cache.py`.

### 2026-08-22 10:39 — Stub-mode MCP server verified over real stdio transport
Wrote a throwaway MCP client script (`mcp_client_check.py`) that spawns `python -m repomap.server --repo .` as a subprocess, calls `list_tools` and `call_tool`, confirming the docstring and the 3 stub results come through correctly over the actual protocol.
This created the first `.repomap_cache/` directory (for `D:\Mistral_AI` itself, 23 symbols), proving `cache.py`'s build-and-save path works.

### 2026-08-22 10:40 — `embed.py` implemented
Inspected the installed `mistralai` 2.9.4 SDK source directly (no top-level `mistralai.Mistral` export in this version) and confirmed the correct import is `from mistralai.client import Mistral`, with `client.embeddings.create(model=..., inputs=[...])` returning `.data[i].embedding`.
Implemented `embed_symbols` (batches of 64, text = `"# {file}:{name}\n{code[:2000]}"`) and `embed_query`, both returning `np.float32` arrays.

### 2026-08-22 10:41 — Cloned `psf/requests` for realistic smoke testing
Ran `git clone --depth 1 https://github.com/psf/requests target_repos/requests` as the test corpus requested in the task's "after building" step.
Ran `test_repomap.py target_repos/requests` (parse + graph only): 321 symbols extracted, graph built with 301 nodes / 824 edges, confirming the pipeline scales past the toy self-test.

### 2026-08-22 10:41 — Real embedding + search verified end-to-end
Ran `test_repomap.py target_repos/requests --embed` with the real `MISTRAL_API_KEY`: embedded all 321 symbols (dim=1536) via `codestral-embed`, then queried `"http request retry logic"`.
Top results correctly surfaced `RetryError`, `HTTPAdapter.send`, `HTTPAdapter.__init__`, and `Session.request` — confirming both the embedding call and the graph-expansion logic behave as intended on real code.

### 2026-08-22 10:44 — Non-stub server verification interrupted, then resumed
An attempted Bash call to spin up the real (non-stub) MCP server for a second, deeper verification (cache reuse across calls) was rejected by the user; explained current status and asked whether to proceed with the extra API-cost verification.
User confirmed via AskUserQuestion ("Run it") to proceed with the real cache-reuse test.

### 2026-08-22 10:46 — Cache bug discovered: split cache directories
Running the real server twice against `target_repos/requests` produced two different `.repomap_cache/<key>/` directories instead of one — the second call still re-embedded all 321 symbols instead of reusing the first call's saved vectors.
Root-caused via debug logging: `_cache_key` recomputed `git rev-parse HEAD` as a subprocess on every save, and under concurrent embedding HTTP calls that 5-second-timeout subprocess call occasionally missed its deadline, silently falling back to a `"no-git"` placeholder and producing a different key than the load call had used.

### 2026-08-22 10:50 — Cache bug fixed
Rewrote `cache.py` so the cache key is computed exactly once, in `load_or_build_index`, and stored on the `Index` dataclass (`cache_key` field) instead of being recomputed by `save_index` via a fresh git subprocess call each time; also raised the git subprocess timeout from 5s to 15s as a secondary safeguard.
This guarantees the load and save paths always agree on the same on-disk directory regardless of system load during embedding.

### 2026-08-22 10:51 — Fix verified; cache now reused correctly
Cleared `target_repos/requests/.repomap_cache/`, re-ran the real server twice: run 1 built the index and embedded 321 symbols (7 HTTP batch calls, 23.0s), run 2 loaded the cached vectors and made only 1 HTTP call — for the query itself — completing in 3.0s.
Confirmed only a single cache directory (`3bc68d451db61932`) now exists for that repo, resolving the split-cache bug.

### 2026-08-22 10:51 — Cleaned up unused import
Removed an unused `expand` import from `test_repomap.py` (flagged by a Pylance diagnostic) that was left over from an earlier draft of the script; `expand` is only used internally by `search.py`, not by the smoke test.
No behavior change; this was a lint-only cleanup.

### 2026-08-22 10:56 — Investigated vibe's real config format
A vibe session claimed MCP servers are configured via `~/.vibe/config.json`; checked the actual filesystem and found `~/.vibe/config.toml` already exists (containing only `theme = "atom-one-light"`), confirming that claim was inaccurate and TOML is the real format.
Also confirmed via the user that the vibe session's working directory (`C:\Users\koole\hackathon-aug22`) differs from where repomap was built (`D:\Mistral_AI`), which matters for path resolution in the config.

### 2026-08-22 10:57 — Registered repomap in `~/.vibe/config.toml`
Appended `[[mcp_servers]]` (name, stdio transport, `uv run --project D:/Mistral_AI ...`, `REPOMAP_STUB=1`) and `[tools.repomap_search_codebase] permission = "always"` to the user's existing config, preserving the pre-existing `theme` line.
Used `--project D:/Mistral_AI` and an absolute `--repo` path specifically so the server resolves correctly no matter which directory vibe happens to launch it from.

### 2026-08-22 10:58 — Config-exact command verified cwd-independent
Ran the literal command/args/env now in `config.toml` with the subprocess's working directory set to `C:\Users\koole` (a directory with no `pyproject.toml`) to simulate vibe launching it from an arbitrary location.
Confirmed `uv run --project D:/Mistral_AI` correctly found the project regardless of cwd, loaded the cached `D:\Mistral_AI` index, and returned the stub result — validating the registered config will work from vibe's actual launch directory.

### 2026-08-22 11:05 — Vibe kept reporting zero MCP tools; re-verified against real vibe source
Asked twice more in a vibe session (including after an `exit`/restart) whether MCP tools were available; it kept answering "no MCP tools" and referencing a `~/.vibe/config.json` that doesn't exist, which was a strong signal that response was the model improvising rather than real introspection.
Located the actual installed `vibe` package under `AppData\Local\uv\cache\archive-v0\...\site-packages\vibe` and read `core/config/models.py` + `core/config/vibe_schema.py` directly, confirming `~/.vibe/config.toml`'s `[[mcp_servers]]` with `name`/`transport`/`command`/`args`/`env`/`cwd` exactly matches the real `MCPStdio` pydantic model.

### 2026-08-22 11:06 — Removed a non-existent config field
Found that `tools.<name>` in vibe's real schema only recognizes an `allowlist` key (for gating risky command/file/URL patterns) — there is no `permission` field, so the `[tools.repomap_search_codebase] permission = "always"` block I'd added was being silently ignored rather than doing anything.
Removed that block from `~/.vibe/config.toml` since `search_codebase(query, top_k)` has no risky parameters requiring an allowlist entry; the `[[mcp_servers]]` block alone is sufficient per the schema.

### 2026-08-22 11:07 — Identified the real verification command
Found `vibe/cli/textual_ui/mcp_commands.py` and `app.py`'s `_show_mcp_status`, confirming `/mcp status` is the actual slash command that reports true per-server connection status (or "No MCP servers configured." if none are registered) — unlike free-text chat questions, which don't reliably reflect real tool state.
Asked the user to run `/mcp status` in their vibe session as the authoritative next check, instead of continuing to rely on natural-language answers about tool availability.

### 2026-08-22 11:10 — MCP registration confirmed working end-to-end in vibe
User's vibe session ran `ps aux | grep mcp` (uninformative — a stdio server shows as `uv`/`python`, not literally "mcp") and gave an uncertain prose answer, so asked for a direct tool call instead: "Call the search_codebase tool with query='retry logic', top_k=3".
Vibe returned exactly the 3 hardcoded stub results from `server.py` (`Session.request`, `HTTPAdapter.send`, `Retry.increment`) verbatim — definitive proof the `repomap` MCP server is correctly registered, spawned over stdio, and its `search_codebase` tool is being called for real inside a live vibe session.

### 2026-08-22 11:12 — Switched from stub mode to real search in vibe config
Removed `REPOMAP_STUB=1` from `~/.vibe/config.toml` and added `MISTRAL_API_KEY` to the server's `env` block instead, then re-verified the exact config command end-to-end against `D:/Mistral_AI`'s own (self-referential) index: real embedding + search returned genuinely relevant results (`cache.py`'s `save_index`/`load_or_build_index`, `server.py`'s `search_codebase`) for the query "disk cache for the index".
Discovered `D:\Mistral_AI` is a git repo with zero commits (from `uv init`), so repomap's git-HEAD cache key never changes there — the self-index will keep serving a stale snapshot from whenever it was first built until a commit is made or the cache is cleared manually.

### 2026-08-22 11:13 — Repointed the registered server at a real project
User confirmed the actual target should be `C:/Users/koole/hackathon-aug22` (their real vibe working directory) rather than repomap's own source; updated `args` in `~/.vibe/config.toml` accordingly.
Found `hackathon-aug22` has no `.git` of its own — `git -C` walks up and resolves to `C:\Users\koole` itself, which is a git repo with zero commits, so the same cache-key fallback (`"no-git"`) applies there too; user opted to accept this and clear `.repomap_cache/` manually after edits rather than `git init`-ing the project.

### 2026-08-22 11:14 — Final config verified against the real target, one limitation surfaced
Ran the exact final config command against `C:/Users/koole/hackathon-aug22` (a Temporal-workflows project): built a 116-symbol index, embedded it, and a query for "worker entrypoint" returned genuinely relevant hits (`worker.py: main`, `discover_workflows`, `_start_worker`/`_stop_worker`, several workflow `.run()` methods).
Noticed `"main"` appeared twice in the results pointing at identical file/lines — root cause: `Symbol.name` is only qualified within its file, not globally unique, so per the spec's own design (graph nodes/dict keys are bare symbol names) two distinct `main()` functions in different files collide into one lookup entry; flagged as a known spec-inherent limitation rather than fixed, since fixing it would mean deviating from the given node/key design.

### 2026-08-22 11:20 — `env` block disappeared from config.toml, then reappeared
`~/.vibe/config.toml`'s `repomap` entry briefly lost its `env = { "MISTRAL_API_KEY" = ... }` line (cause unclear — user was making changes inside vibe directly); flagged to the user rather than silently re-adding it, since it would have caused `search_codebase` to fail with `RuntimeError: MISTRAL_API_KEY is not set` on the next real (non-stub) call.
User made a change inside vibe that restored the `env` line; confirmed by re-reading `config.toml` (key present again) and by the user's own vibe session output — a real (non-stub) `search_codebase` call for "retry logic" returned `_execute_with_retry` from `test_workflow.py`, a genuinely on-point result, proving real embedding-backed search now works end-to-end from inside vibe.

### 2026-08-22 11:35 — Tagged results with "via": "match"/"graph"
Added a "via" field to every result so it's possible to tell, from inside a vibe session, which results are direct semantic hits ("match") vs. ones pulled in only by 1-hop caller/callee graph expansion ("graph") — previously the two were indistinguishable in the returned JSON.
Changed `search.py:search()` to return `(Symbol, via)` pairs instead of bare `Symbol`s, updated `server.py` and `test_repomap.py`'s call sites accordingly, added the same tag to the 3 stub results for schema consistency, and appended a sentence to the tool's docstring explaining the field; verified against `requests` (exactly 5 `[match]` seeds, rest correctly `[graph]`) and against stub mode.

### 2026-08-22 11:40 — Ran the match/graph split locally against real queries
Ran 4 real queries against `hackathon-aug22`'s cached index (no new API cost) to judge whether graph expansion earns its keep: "retry logic" (5 match/7 graph, tight and useful) and "dangerous goods validation" (5/4, tight) were clean; "human in the loop approval" (5/**20**) and "sandboxed code validation" (5/10) ballooned with mostly-unrelated activities from other example workflows.
Root cause: 1-hop expansion off a "hub" symbol (a `Workflow.run()` that calls many activities) pulls in all of its neighbors indiscriminately — confirms this is a real, spec-inherent tradeoff (no scoping in the naive name-matching graph), not free value. Left as-is per user's earlier "keep it minimal" framing; a possible future guardrail (cap graph additions to ~2x match count) was discussed but not implemented.

### 2026-08-22 11:45 — Discovered the real hackathon target: a live GitHub fork of vibe itself
User revealed the actual project repo is `github.com/andred1729/mistral-vibe-ultra-index` — confirmed via `gh api` to be a genuine fork of `mistralai/mistral-vibe` (not a fresh scaffold), sitting at the exact same commit as upstream `v2.24.3` with zero divergent commits yet.
This reframed the scope question: does "improve upon" mean rebuilding repomap as a native feature inside vibe's own source, or keeping the external MCP server already built? Cloned the fork read-only to `D:\mistral-vibe-ultra-index` to inspect its actual tool architecture before deciding (a genuine open question, not something to guess at).

### 2026-08-22 11:50 — Inspected the fork's tool architecture, found a third option, decided
Read `vibe/core/tools/builtins/grep.py` as a template: built-in tools are `BaseTool[Args, Result, Config, State]` pydantic classes with async `run()`, permission resolution, and UI display methods — a real but learnable pattern to port repomap's logic into.
Also found `tool_paths` in vibe's config schema — a way to load a custom `BaseTool`-style tool from an external directory without forking vibe's source at all. Presented all three options (native-in-fork / native-via-tool_paths / keep-external-MCP) to the user; **decided: keep the external MCP server exactly as built.** The fork remains untouched — cloned only for reference, no commits planned there.

### 2026-08-22 11:52 — "via" tags confirmed live in vibe after restart
User restarted their vibe session and re-ran the "worker entrypoint" query; `"via": "match"/"graph"` now appears correctly (confirms the earlier stale-subprocess theory was right — a restart was all that was needed).
Vibe's own qualitative read of the graph-expanded results: ~13 of ~15 useful (`discover_workflows`, `_RestartHandler`, other workflows' `.run()` methods), only `ApiClient.get`/`_parse_json` judged as noise — a notably better ratio than the earlier "human in the loop approval" query, reinforcing that graph value is query-dependent rather than uniformly good or bad. The `main` triple-duplicate (known name-collision limitation) reappeared as expected, unrelated to this change.
