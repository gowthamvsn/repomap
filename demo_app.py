"""Local demo UI for repomap: pick a repo, build its index (cached), search it.

Run with: uv run python demo_app.py
Then open http://127.0.0.1:8000
"""

from __future__ import annotations

import html
import json
import time
from pathlib import Path

from flask import Flask, jsonify, request

from repomap.cache import Index, load_or_build_index, save_index
from repomap.embed import embed_query, embed_symbols

app = Flask(__name__)

RESULTS_DIR = Path(r"D:\hackathon_pilot\results")

TASKS_META = {
    "task_a_fraud_scoring": {
        "title": "Task A — fraud scoring skip",
        "ask": "Skip fraud scoring (return neutral score) if photo analysis "
        "returned no usable results, instead of scoring against missing data.",
        "verdict": (
            "Treatment used search_codebase (2 calls) and was 19% faster (83s vs "
            "102s). Both fixes are correct, but baseline's check "
            "(any(r.confidence > 0.0 ...)) is slightly more precise - it catches "
            "the case where photo results exist but all have near-zero "
            "confidence, which treatment's simpler `if not photo_results` check "
            "misses."
        ),
    },
    "task_b_file_size_check": {
        "title": "Task B — file size check",
        "ask": "Reject files over 1MB in the code-modernization scan step, and "
        "report which files were skipped.",
        "verdict": (
            "Treatment made 0 search_codebase calls this time (adoption is "
            "query-dependent, not guaranteed) and was 2.7x slower (176s vs 65s). "
            "But its fix is clearly more complete: it added a proper SkippedFile "
            "model and threaded skipped-file data through to the workflow's "
            "final result and user-facing summary. Baseline only reports "
            "skipped files via a print() statement inside the activity - never "
            "actually returned to the caller."
        ),
    },
}

# In-process cache of loaded Index objects, keyed by resolved repo path, so a
# second search against the same repo in this server's lifetime doesn't even
# need to touch disk. The on-disk cache (repomap/cache.py) is what makes a
# *fresh* server process (or a different repo) fast too.
_LOADED: dict[str, Index] = {}


@app.post("/api/build")
def api_build():
    repo_path = request.json["repo_path"].strip()
    resolved = str(Path(repo_path).resolve())

    index = load_or_build_index(resolved)
    _LOADED[resolved] = index

    return jsonify(
        {
            "repo_path": resolved,
            "symbols": len(index.symbols),
            "nodes": index.graph.number_of_nodes(),
            "edges": index.graph.number_of_edges(),
            "embedded": index.vectors is not None,
        }
    )


@app.post("/api/search")
def api_search():
    from repomap.search import search as run_search

    body = request.json
    repo_path = str(Path(body["repo_path"].strip()).resolve())
    query = body["query"]
    top_k = int(body.get("top_k", 5))

    index = _LOADED.get(repo_path)
    if index is None:
        return jsonify({"error": "Build the index first."}), 400

    embed_seconds = None
    if index.vectors is None:
        t0 = time.time()
        index.vectors = embed_symbols(index.symbols)
        index.vector_names = [s.name for s in index.symbols]
        save_index(index)
        embed_seconds = round(time.time() - t0, 2)

    t0 = time.time()
    query_vec = embed_query(query)
    results = run_search(query_vec, index.symbols, index.vectors, index.graph, top_k=top_k)
    search_seconds = round(time.time() - t0, 2)

    result_names = {sym.name for sym, _via, _conf, _score in results}
    edges = [
        {"from": u, "to": v, "confidence": d.get("confidence", "unconfirmed")}
        for u, v, d in index.graph.edges(data=True)
        if u in result_names and v in result_names
    ]

    return jsonify(
        {
            "embed_seconds": embed_seconds,
            "search_seconds": search_seconds,
            "results": [
                {
                    "symbol": sym.name,
                    "kind": sym.kind,
                    "file": sym.file,
                    "lines": f"{sym.start_line}-{sym.end_line}",
                    "snippet": "\n".join(sym.source.splitlines()[:5]),
                    "via": via,
                    "confidence": confidence,
                    "score": round(score, 4),
                }
                for sym, via, confidence, score in results
            ],
            "edges": edges,
        }
    )


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>repomap demo</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Condensed:wght@600;700&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
<style>
  :root {
    --bg: #eef0ee; --surface: #fcfcfb; --surface-2: #f3f4f2;
    --ink: #1c1f1e; --muted: #5b6470; --border: #dde0de;
    --match: #2a78d6; --graph: #eb6834; --warn: #fab219;
    --warn-bg: #fff3d9; --code-bg: #f0f1ef; --good: #0ca30c;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #121312; --surface: #1a1a19; --surface-2: #202220;
      --ink: #e9ebe8; --muted: #9aa3ad; --border: #2c2f2c;
      --match: #3987e5; --graph: #d95926; --warn: #fab219;
      --warn-bg: #3a2f10; --code-bg: #17181a; --good: #3ecf3e;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font-family: 'IBM Plex Sans', system-ui, sans-serif; line-height: 1.5;
  }
  main { max-width: 960px; margin: 0 auto; padding: 40px 24px 80px; display: flex; flex-direction: column; gap: 28px; }
  h1 {
    font-family: 'IBM Plex Sans Condensed', sans-serif; font-weight: 700;
    font-size: 28px; margin: 0;
  }
  .sub { color: var(--muted); margin: 4px 0 0; font-size: 14.5px; }
  code, .mono { font-family: 'IBM Plex Mono', ui-monospace, monospace; }
  section {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 10px; padding: 20px 22px; display: flex; flex-direction: column; gap: 14px;
  }
  h2 { font-family: 'IBM Plex Sans Condensed', sans-serif; font-size: 18px; margin: 0; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  input[type=text] {
    flex: 1; min-width: 240px; padding: 10px 12px; border-radius: 6px;
    border: 1px solid var(--border); background: var(--surface-2); color: var(--ink);
    font-family: 'IBM Plex Mono', monospace; font-size: 13.5px;
  }
  input[type=number] { width: 70px; padding: 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--ink); }
  button {
    padding: 10px 18px; border-radius: 6px; border: none; cursor: pointer;
    background: var(--match); color: #fff; font-weight: 600; font-size: 13.5px;
    font-family: 'IBM Plex Sans', sans-serif;
  }
  button:disabled { opacity: 0.5; cursor: wait; }
  button.secondary { background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); }
  .stat-row { display: flex; gap: 20px; flex-wrap: wrap; font-size: 13.5px; }
  .stat { display: flex; flex-direction: column; gap: 2px; }
  .stat .n { font-family: 'IBM Plex Mono', monospace; font-size: 20px; font-weight: 500; }
  .stat .l { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.05em; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .badge.cache { background: var(--good); color: #fff; }
  .badge.fresh { background: var(--graph); color: #fff; }
  .result { border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; background: var(--surface-2); }
  .result-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .result-head .name { font-family: 'IBM Plex Mono', monospace; font-weight: 600; }
  .result-head .file { color: var(--muted); font-size: 12px; font-family: 'IBM Plex Mono', monospace; }
  .tag { font-family: 'IBM Plex Mono', monospace; font-size: 10.5px; padding: 1px 7px; border-radius: 4px; }
  .tag.match { background: var(--match); color: #fff; }
  .tag.graph-confirmed { background: var(--good); color: #fff; }
  .tag.graph-unconfirmed { background: var(--warn); color: #241a02; }
  pre { margin: 8px 0 0; font-size: 12px; background: var(--code-bg); padding: 8px 10px; border-radius: 6px; overflow-x: auto; }
  .empty { color: var(--muted); font-size: 13.5px; font-style: italic; }
  .timing { color: var(--muted); font-size: 12.5px; }
  .graph-scroll { overflow-x: auto; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
  .graph-scroll .mermaid { min-width: 600px; display: flex; justify-content: center; }
  .legend-row { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: var(--muted); align-items: center; }
  .swatch { width: 11px; height: 11px; border-radius: 3px; display: inline-block; margin-right: 5px; vertical-align: -1px; }
</style>
</head>
<body>
<main>
  <header>
    <div class="row" style="justify-content: space-between; align-items: baseline;">
      <h1>repomap</h1>
      <a href="/compare" class="mono" style="color:var(--match); font-size:13px;">baseline vs. treatment results &rarr;</a>
    </div>
    <p class="sub">Point it at a Python repo, build the index once (cached to disk), then search it semantically.</p>
  </header>

  <section>
    <h2>1. Build index</h2>
    <div class="row">
      <input type="text" id="repoPath" placeholder="e.g. C:/Users/koole/hackathon-aug22" value="C:/Users/koole/hackathon-aug22">
      <button id="buildBtn" onclick="buildIndex()">Build index</button>
    </div>
    <div id="buildStats"></div>
  </section>

  <section>
    <h2>2. Search</h2>
    <div class="row">
      <input type="text" id="query" placeholder="e.g. retry logic for HTTP requests">
      <input type="number" id="topK" value="5" min="1" max="20">
      <button id="searchBtn" onclick="doSearch()">Search</button>
    </div>
    <div id="searchTiming" class="timing"></div>
    <div id="graphWrap"></div>
    <div id="results"></div>
  </section>
</main>

<script>
async function buildIndex() {
  const btn = document.getElementById('buildBtn');
  const repoPath = document.getElementById('repoPath').value;
  btn.disabled = true; btn.textContent = 'Building...';
  try {
    const res = await fetch('/api/build', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({repo_path: repoPath})
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Build failed');
    document.getElementById('buildStats').innerHTML = `
      <div class="stat-row">
        <div class="stat"><span class="n">${data.symbols}</span><span class="l">Symbols</span></div>
        <div class="stat"><span class="n">${data.nodes}</span><span class="l">Graph nodes</span></div>
        <div class="stat"><span class="n">${data.edges}</span><span class="l">Graph edges</span></div>
      </div>`;
  } catch (e) {
    document.getElementById('buildStats').innerHTML = `<div class="empty">${e.message}</div>`;
  } finally {
    btn.disabled = false; btn.textContent = 'Build index';
  }
}

function confidenceTag(via, confidence) {
  if (via === 'match') return '<span class="tag match">match</span>';
  if (confidence === 'unconfirmed') return '<span class="tag graph-unconfirmed">graph \u00b7 unconfirmed</span>';
  return '<span class="tag graph-confirmed">graph \u00b7 ' + confidence + '</span>';
}

let graphSeq = 0;

async function renderGraph(results, edges) {
  const wrap = document.getElementById('graphWrap');
  if (results.length === 0) { wrap.innerHTML = ''; return; }

  const idOf = {};
  results.forEach((r, i) => { idOf[r.symbol] = 'n' + i; });

  const lines = ['graph TD'];
  results.forEach(r => {
    const label = r.symbol.replace(/"/g, '') + '<br/><span style="font-size:10px">' + r.file.split('/').pop() + '</span>';
    lines.push(`  ${idOf[r.symbol]}["${label}"]`);
  });

  const styleLines = [];
  results.forEach(r => {
    const id = idOf[r.symbol];
    if (r.via === 'match') {
      styleLines.push(`  class ${id} match;`);
    } else if (r.confidence === 'unconfirmed') {
      styleLines.push(`  class ${id} unconf;`);
    } else {
      styleLines.push(`  class ${id} conf;`);
    }
  });

  edges.forEach(e => {
    if (!(e.from in idOf) || !(e.to in idOf)) return;
    const arrow = e.confidence === 'unconfirmed' ? '-.->' : '-->';
    lines.push(`  ${idOf[e.from]} ${arrow} ${idOf[e.to]}`);
  });

  lines.push('  classDef match fill:#2a78d6,stroke:#2a78d6,color:#ffffff,font-weight:600,rx:6,ry:6;');
  lines.push('  classDef conf fill:#e7f6e7,stroke:#0ca30c,color:#0a4a0a,rx:6,ry:6;');
  lines.push('  classDef unconf fill:#fdece2,stroke:#eb6834,color:#7a2f0e,rx:6,ry:6;');
  lines.push(...styleLines);

  graphSeq += 1;
  const graphId = 'graph' + graphSeq;
  wrap.innerHTML = `
    <div class="legend-row">
      <span><span class="swatch" style="background:#2a78d6"></span>direct match</span>
      <span><span class="swatch" style="background:#0ca30c"></span>graph, confirmed</span>
      <span><span class="swatch" style="background:#eb6834"></span>graph, unconfirmed</span>
    </div>
    <div class="graph-scroll"><div class="mermaid" id="${graphId}">${lines.join('\\n')}</div></div>`;
  await mermaid.run({ nodes: [document.getElementById(graphId)] });
}

async function doSearch() {
  const btn = document.getElementById('searchBtn');
  const repoPath = document.getElementById('repoPath').value;
  const query = document.getElementById('query').value;
  const topK = document.getElementById('topK').value;
  btn.disabled = true; btn.textContent = 'Searching...';
  try {
    const res = await fetch('/api/search', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({repo_path: repoPath, query: query, top_k: parseInt(topK)})
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Search failed');

    let timing = `search: ${data.search_seconds}s`;
    if (data.embed_seconds !== null) timing = `one-time embed: ${data.embed_seconds}s, then ` + timing;
    document.getElementById('searchTiming').textContent = timing;

    const html = data.results.map(r => `
      <div class="result">
        <div class="result-head">
          <span class="name">${r.symbol}</span>
          <span class="mono" style="color:var(--muted);font-size:11.5px">score ${r.score.toFixed(3)}</span>
          ${confidenceTag(r.via, r.confidence)}
        </div>
        <div class="file">${r.kind} \u00b7 ${r.file}:${r.lines}</div>
        <pre>${r.snippet.replace(/</g, '&lt;')}</pre>
      </div>`).join('');
    document.getElementById('results').innerHTML = html || '<div class="empty">No confident match (nothing scored ≥ 0.60 against this query) — try rephrasing closer to what the code actually does.</div>';
    await renderGraph(data.results, data.edges || []);
  } catch (e) {
    document.getElementById('results').innerHTML = `<div class="empty">${e.message}</div>`;
    document.getElementById('graphWrap').innerHTML = '';
  } finally {
    btn.disabled = false; btn.textContent = 'Search';
  }
}

mermaid.initialize({ startOnLoad: false, theme: 'base', themeVariables: { fontFamily: 'IBM Plex Mono, monospace', fontSize: '13px' } });
</script>
</body>
</html>"""


@app.get("/")
def index_page():
    return PAGE


def _files_touched(diff: str) -> list[str]:
    return sorted(
        {line.split(" ")[2][2:] for line in diff.splitlines() if line.startswith("diff --git")}
    )


def _render_task_card(task_id: str, data: dict) -> str:
    meta = TASKS_META.get(task_id, {"title": task_id, "ask": "", "verdict": ""})
    base, treat = data["baseline"], data["treatment"]
    base_files = _files_touched(base["diff"])
    treat_files = _files_touched(treat["diff"])

    def side(label, tool_label, tool_calls, seconds, diff, files):
        files_html = "".join(f"<li>{html.escape(f)}</li>" for f in files) or "<li><em>none</em></li>"
        return f"""
        <div class="cmp-side">
          <div class="cmp-side-head">
            <span class="cmp-label">{label}</span>
            <span class="timing">{tool_label}: {tool_calls} &middot; {seconds:.0f}s</span>
          </div>
          <ul class="file-list">{files_html}</ul>
          <details><summary>diff ({len(diff)} chars)</summary><pre>{html.escape(diff) or '(empty)'}</pre></details>
        </div>"""

    return f"""
    <section>
      <h2>{html.escape(meta["title"])}</h2>
      <p class="sub" style="margin:0">{html.escape(meta["ask"])}</p>
      <div class="cmp-row">
        {side("Baseline (grep)", "grep_calls", base["grep_calls"], base["seconds"], base["diff"], base_files)}
        {side("Treatment (search_codebase)", "search_codebase_calls", treat["search_codebase_calls"], treat["seconds"], treat["diff"], treat_files)}
      </div>
      <div class="verdict"><strong>Verdict:</strong> {html.escape(meta["verdict"])}</div>
    </section>"""


COMPARE_PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>repomap: baseline vs treatment</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Condensed:wght@600;700&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
  :root {
    --bg: #eef0ee; --surface: #fcfcfb; --surface-2: #f3f4f2;
    --ink: #1c1f1e; --muted: #5b6470; --border: #dde0de;
    --match: #2a78d6; --graph: #eb6834; --warn-bg: #fff3d9; --code-bg: #f0f1ef;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #121312; --surface: #1a1a19; --surface-2: #202220;
      --ink: #e9ebe8; --muted: #9aa3ad; --border: #2c2f2c;
      --match: #3987e5; --graph: #d95926; --warn-bg: #3a2f10; --code-bg: #17181a;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink); font-family: 'IBM Plex Sans', sans-serif; line-height: 1.5; }
  main { max-width: 1040px; margin: 0 auto; padding: 40px 24px 80px; display: flex; flex-direction: column; gap: 24px; }
  h1 { font-family: 'IBM Plex Sans Condensed', sans-serif; font-weight: 700; font-size: 26px; margin: 0; }
  .sub { color: var(--muted); font-size: 14px; }
  a.back { color: var(--match); font-size: 13px; text-decoration: none; font-family: 'IBM Plex Mono', monospace; }
  section { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 20px 22px; display: flex; flex-direction: column; gap: 12px; }
  h2 { font-family: 'IBM Plex Sans Condensed', sans-serif; font-size: 18px; margin: 0; }
  .cmp-row { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  .cmp-side { border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; background: var(--surface-2); display: flex; flex-direction: column; gap: 8px; }
  .cmp-side-head { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 6px; }
  .cmp-label { font-weight: 600; font-size: 13.5px; }
  .timing { color: var(--muted); font-size: 12px; font-family: 'IBM Plex Mono', monospace; }
  .file-list { margin: 0; padding-left: 18px; font-family: 'IBM Plex Mono', monospace; font-size: 12px; color: var(--ink); }
  details summary { cursor: pointer; font-size: 12.5px; color: var(--muted); }
  pre { font-size: 11.5px; background: var(--code-bg); padding: 10px; border-radius: 6px; overflow-x: auto; max-height: 360px; }
  .verdict { background: var(--warn-bg); border-radius: 8px; padding: 12px 14px; font-size: 13.5px; }
  @media (max-width: 720px) { .cmp-row { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<main>
  <div>
    <a class="back" href="/">&larr; back to search demo</a>
  </div>
  <div>
    <h1>Baseline vs. treatment: real results</h1>
    <p class="sub">Same task, same model, run twice against our own hackathon-aug22 workflows &mdash; once with vibe's default grep, once with search_codebase as the only search tool available. No cherry-picking: both tasks we ran are shown here.</p>
  </div>
"""

COMPARE_PAGE_TAIL = """
</main>
</body>
</html>"""


@app.get("/compare")
def compare_page():
    cards = []
    for task_id in TASKS_META:
        path = RESULTS_DIR / f"{task_id}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        cards.append(_render_task_card(task_id, data))
    if not cards:
        cards = ["<section><p class='sub'>No results found yet.</p></section>"]
    return COMPARE_PAGE_HEAD + "\n".join(cards) + COMPARE_PAGE_TAIL


if __name__ == "__main__":
    app.run(debug=False, port=8000)
