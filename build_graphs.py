"""Build sample ``graph.json`` files so the demo has codebases to switch between.

This is a tiny, dependency-free stand-in for the real graphify extractor. It
walks a Python codebase with the standard-library ``ast`` module and writes a
knowledge graph in the same *node-link* JSON layout graphify uses
(``{"nodes": [...], "links": [...]}``), so a real ``graphify-out/graph.json``
can be dropped into ``graphs/<name>/graph.json`` in its place.

Usage::

    python build_graphs.py                      # 8 default repos (installed packages)
    python build_graphs.py myrepo=C:/code/myrepo  # any local folder(s)

Node kinds:   module, class, function
Edge kinds:   contains, imports, inherits, calls
Confidence:   EXTRACTED (read straight from the code) or INFERRED (name match)
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

GRAPHS_DIR = Path(__file__).parent / "graphs"

# Default demo "repos": popular packages that are already installed locally,
# so the demo works without cloning anything.
DEFAULT_PACKAGES = ["flask", "click", "jinja2", "werkzeug", "requests", "httpx", "rich", "fastapi"]


def find_package_dir(name: str) -> Path | None:
    """Return the source folder of an installed package, or None if missing."""
    spec = importlib.util.find_spec(name)
    if spec and spec.submodule_search_locations:
        return Path(list(spec.submodule_search_locations)[0])
    return None


def build_graph(repo_name: str, root: Path) -> dict:
    """Parse every ``.py`` file under ``root`` and return a node-link graph dict."""
    nodes: dict[str, dict] = {}
    links: list[dict] = []
    pending_calls: list[tuple[str, str]] = []     # (caller_id, called simple name)
    pending_bases: list[tuple[str, str]] = []     # (class_id, base simple name)
    pending_imports: list[tuple[str, str]] = []   # (module_id, imported dotted name)

    def add_node(node_id: str, label: str, kind: str, file: str, line: int) -> None:
        nodes[node_id] = {"id": node_id, "label": label, "kind": kind,
                          "source_file": file, "line": line}

    def add_link(src: str, dst: str, relation: str, confidence: str = "EXTRACTED") -> None:
        links.append({"source": src, "target": dst, "relation": relation,
                      "confidence": confidence})

    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        # Module id like "flask.app" (package __init__ becomes just "flask").
        parts = [repo_name, *path.relative_to(root).with_suffix("").parts]
        if parts[-1] == "__init__":
            parts = parts[:-1]
        mod_id = ".".join(parts)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        add_node(mod_id, mod_id, "module", rel, 1)

        for stmt in ast.walk(tree):
            if isinstance(stmt, ast.Import):
                pending_imports += [(mod_id, a.name) for a in stmt.names]
            elif isinstance(stmt, ast.ImportFrom) and stmt.module:
                # Resolve relative imports ("from .app import x") against this module.
                base = parts[: len(parts) - stmt.level] if stmt.level else []
                pending_imports.append((mod_id, ".".join([*base, stmt.module])))

        def visit(body: list[ast.stmt], parent_id: str) -> None:
            """Record classes/functions in ``body`` as children of ``parent_id``."""
            for item in body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    is_class = isinstance(item, ast.ClassDef)
                    node_id = f"{parent_id}.{item.name}"
                    add_node(node_id, item.name, "class" if is_class else "function", rel, item.lineno)
                    add_link(parent_id, node_id, "contains")
                    if is_class:
                        for b in item.bases:
                            name = b.attr if isinstance(b, ast.Attribute) else getattr(b, "id", None)
                            if name:
                                pending_bases.append((node_id, name))
                        visit(item.body, node_id)
                    else:
                        for call in ast.walk(item):
                            if isinstance(call, ast.Call):
                                f = call.func
                                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                                if name:
                                    pending_calls.append((node_id, name))

        visit(tree.body, mod_id)

    # Second pass: resolve names to node ids now that every node is known.
    by_name: dict[str, list[str]] = {}
    for n in nodes.values():
        if n["kind"] != "module":
            by_name.setdefault(n["label"], []).append(n["id"])

    for mod_id, target in pending_imports:
        # "flask.app.Flask" -> try "flask.app.Flask", then "flask.app", ...
        cand = target.split(".")
        while cand and ".".join(cand) not in nodes:
            cand.pop()
        if cand and ".".join(cand) != mod_id:
            add_link(mod_id, ".".join(cand), "imports")

    for cls_id, base in pending_bases:
        for target in by_name.get(base, [])[:1]:
            add_link(cls_id, target, "inherits", "INFERRED")

    seen = set()
    for caller, name in pending_calls:
        targets = by_name.get(name, [])
        # Only link unambiguous names; skip common names like "get" with many matches.
        if len(targets) == 1 and (caller, targets[0]) not in seen and targets[0] != caller:
            seen.add((caller, targets[0]))
            add_link(caller, targets[0], "calls", "INFERRED")

    return {"directed": True, "multigraph": False,
            "graph": {"name": repo_name, "source": str(root)},
            "nodes": list(nodes.values()), "links": links}


def main(argv: list[str]) -> None:
    """Build one graph per repo and write it to ``graphs/<name>/graph.json``."""
    if argv:
        repos = {a.split("=", 1)[0]: Path(a.split("=", 1)[1]) for a in argv}
    else:
        repos = {name: find_package_dir(name) for name in DEFAULT_PACKAGES}

    for name, root in repos.items():
        if root is None or not root.exists():
            print(f"skip {name}: not found")
            continue
        graph = build_graph(name, root)
        out = GRAPHS_DIR / name / "graph.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(graph, indent=1), encoding="utf-8")
        print(f"{name:10s} {len(graph['nodes']):5d} nodes {len(graph['links']):6d} links -> {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
