"""Disk cache for the repo index (symbols + graph + embedding vectors).

Cache key = repo path + current git HEAD commit hash, so the cache is
invalidated automatically whenever the repo's checked-out commit changes.
The key is computed once per process (in load_or_build_index) and stored on
the Index, rather than recomputed on every save - recomputing would re-run
`git rev-parse HEAD` as a subprocess each time, and under load that call can
occasionally exceed its timeout, silently falling back to a different key
and splitting the cache across two directories.
"""

from __future__ import annotations

import hashlib
import pickle
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import networkx as nx
import numpy as np

from repomap.graph import build_graph
from repomap.parse import Symbol, extract_symbols

CACHE_DIRNAME = ".repomap_cache"


@dataclass
class Index:
    repo_path: Path
    cache_key: str
    symbols: list[Symbol]
    graph: nx.DiGraph
    vectors: np.ndarray | None = None
    vector_names: list[str] | None = None


def _git_head(repo_path: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "no-git"


def _compute_cache_key(repo_path: Path) -> str:
    raw = f"{repo_path.resolve().as_posix()}::{_git_head(repo_path)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _cache_paths(repo_path: Path, cache_key: str) -> dict[str, Path]:
    base = repo_path / CACHE_DIRNAME / cache_key
    return {
        "base": base,
        "symbols": base / "symbols.pkl",
        "graph": base / "graph.pkl",
        "vectors": base / "vectors.npy",
        "vector_names": base / "vector_names.pkl",
    }


def load_or_build_index(repo_path: str | Path) -> Index:
    repo_path = Path(repo_path).resolve()
    cache_key = _compute_cache_key(repo_path)
    paths = _cache_paths(repo_path, cache_key)

    if paths["symbols"].exists() and paths["graph"].exists():
        try:
            with open(paths["symbols"], "rb") as f:
                symbols = pickle.load(f)
            with open(paths["graph"], "rb") as f:
                graph = pickle.load(f)
            vectors = None
            vector_names = None
            if paths["vectors"].exists() and paths["vector_names"].exists():
                vectors = np.load(paths["vectors"])
                with open(paths["vector_names"], "rb") as f:
                    vector_names = pickle.load(f)
            print(
                f"[repomap] loaded cached index ({len(symbols)} symbols) from {paths['base']}",
                file=sys.stderr,
            )
            return Index(repo_path, cache_key, symbols, graph, vectors, vector_names)
        except Exception as exc:  # noqa: BLE001 - fall back to a fresh build
            print(f"[repomap] cache load failed ({exc!r}), rebuilding", file=sys.stderr)

    print(f"[repomap] building index for {repo_path} ...", file=sys.stderr)
    symbols = extract_symbols(repo_path)
    graph = build_graph(symbols)
    index = Index(repo_path, cache_key, symbols, graph)
    save_index(index)
    print(f"[repomap] indexed {len(symbols)} symbols", file=sys.stderr)
    return index


def save_index(index: Index) -> None:
    paths = _cache_paths(index.repo_path, index.cache_key)
    paths["base"].mkdir(parents=True, exist_ok=True)

    with open(paths["symbols"], "wb") as f:
        pickle.dump(index.symbols, f)
    with open(paths["graph"], "wb") as f:
        pickle.dump(index.graph, f)

    if index.vectors is not None and index.vector_names is not None:
        np.save(paths["vectors"], index.vectors)
        with open(paths["vector_names"], "wb") as f:
            pickle.dump(index.vector_names, f)
