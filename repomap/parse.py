"""Tree-sitter based symbol extraction for Python source files."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

SKIP_DIRS = {".venv", "venv", ".git", "node_modules", "tests", "__pycache__"}

_LANGUAGE = Language(tspython.language())


@dataclass
class Symbol:
    name: str
    kind: str  # "function" | "method" | "class"
    file: str  # repo-relative, posix-style
    start_line: int
    end_line: int
    source: str
    calls: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)


def _make_parser() -> Parser:
    return Parser(_LANGUAGE)


def _node_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _call_root_name(node: Node, source: bytes) -> str | None:
    """Given a `call` node's function child, return the last path component."""
    func = node.child_by_field_name("function")
    if func is None:
        return None
    if func.type == "identifier":
        return _node_text(func, source)
    if func.type == "attribute":
        attr = func.child_by_field_name("attribute")
        if attr is not None:
            return _node_text(attr, source)
    return None


def _collect_calls(node: Node, source: bytes, out: list[str]) -> None:
    if node.type == "call":
        name = _call_root_name(node, source)
        if name:
            out.append(name)
    for child in node.children:
        _collect_calls(child, source, out)


def _collect_imports(tree_root: Node, source: bytes) -> list[str]:
    """Recurses through the whole file, not just top-level statements - an
    import nested inside `with`/`try`/`if` (conditional imports, TYPE_CHECKING
    guards, sandboxed imports) is just as real as a top-level one, and only
    checking top-level children made confirmed imports look "unconfirmed"."""
    imports: list[str] = []

    def visit(node: Node) -> None:
        if node.type in ("import_statement", "import_from_statement"):
            imports.append(_node_text(node, source).strip())
            return  # import statements have no nested imports worth descending into
        for child in node.children:
            visit(child)

    visit(tree_root)
    return imports


def _walk(
    node: Node,
    source: bytes,
    rel_path: str,
    scope_names: list[str],
    in_class: bool,
    imports: list[str],
    out: list[Symbol],
) -> None:
    for child in node.children:
        if child.type in ("function_definition", "class_definition"):
            name_node = child.child_by_field_name("name")
            simple_name = _node_text(name_node, source) if name_node else "<anonymous>"
            qualified = ".".join(scope_names + [simple_name])

            # Refined to "method" in a post-pass once all classes are known.
            kind = "class" if child.type == "class_definition" else "function"

            calls: list[str] = []
            body = child.child_by_field_name("body")
            if body is not None:
                _collect_calls(body, source, calls)

            out.append(
                Symbol(
                    name=qualified,
                    kind=kind,
                    file=rel_path,
                    start_line=child.start_point[0] + 1,
                    end_line=child.end_point[0] + 1,
                    source=_node_text(child, source),
                    calls=calls,
                    imports=list(imports),
                )
            )

            _walk(
                child,
                source,
                rel_path,
                scope_names + [simple_name],
                in_class=(child.type == "class_definition"),
                imports=imports,
                out=out,
            )
        else:
            _walk(child, source, rel_path, scope_names, in_class, imports, out)


def parse_file(path: Path, rel_path: str) -> list[Symbol]:
    source = path.read_bytes()
    parser = _make_parser()
    tree = parser.parse(source)
    imports = _collect_imports(tree.root_node, source)
    out: list[Symbol] = []
    _walk(tree.root_node, source, rel_path, [], False, imports, out)

    # Fix up "method" vs "function": a symbol is a method only if its
    # immediate parent (one level up in the qualified name) is a class
    # defined in this same file.
    class_names = {s.name for s in out if s.kind == "class"}
    for s in out:
        if s.kind == "function":
            parent = s.name.rsplit(".", 1)[0] if "." in s.name else None
            if parent in class_names:
                s.kind = "method"
    return out


def extract_symbols(repo_path: str | Path) -> list[Symbol]:
    repo_path = Path(repo_path).resolve()
    symbols: list[Symbol] = []

    for path in repo_path.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.relative_to(repo_path).parts[:-1]):
            continue
        rel_path = path.relative_to(repo_path).as_posix()
        try:
            symbols.extend(parse_file(path, rel_path))
        except Exception as exc:  # noqa: BLE001 - keep indexing on any parse failure
            print(f"[repomap] skipping {rel_path}: {exc}", file=sys.stderr)
            continue

    return symbols
