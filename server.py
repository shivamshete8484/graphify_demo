"""Graphify MCP server: exposes a code knowledge graph (graph.json) as MCP tools.

One server process holds one *active* graph in memory. The UI switches the
active graph mid-session by calling the ``use_graph`` tool, so the agent keeps
the same MCP connection while the codebase underneath it changes.

It runs over Streamable HTTP (not stdio) so that two clients can share the
same process and therefore the same active graph: the ADK agent (queries) and
the UI (switching). With stdio each client would spawn its own copy.

How the server finds graphs (ASSUMPTION, adjust to taste):
  * ``GRAPHIFY_GRAPHS_DIR`` (default: ./graphs) contains one folder per repo,
    each holding a ``graph.json`` in graphify's node-link format.
  * ``GRAPHIFY_GRAPH`` optionally names the repo to load at start-up.
  * ``GRAPHIFY_PORT`` (default 8765) -> http://127.0.0.1:8765/mcp

Run with:  python server.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import networkx as nx
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer  # mcp>=2 (was FastMCP in 1.x)
from mcp.server.mcpserver.exceptions import ToolError  # message is shown to the model

load_dotenv()  # read GRAPHIFY_* settings from .env if present

GRAPHS_DIR = Path(os.environ.get("GRAPHIFY_GRAPHS_DIR", Path(__file__).parent / "graphs"))
PORT = int(os.environ.get("GRAPHIFY_PORT", "8765"))

mcp = MCPServer("graphify")

# Server state: the name and contents of the graph currently in use.
state: dict = {"name": None, "graph": nx.DiGraph()}


def available_graphs() -> dict[str, Path]:
    """Map repo name -> graph.json path for every repo folder in GRAPHS_DIR."""
    return {p.parent.name: p for p in sorted(GRAPHS_DIR.glob("*/graph.json"))}


def load_graph(name: str) -> nx.DiGraph:
    """Read ``graphs/<name>/graph.json`` into a networkx DiGraph.

    Accepts both ``links`` (networkx/graphify default) and ``edges`` keys.
    """
    data = json.loads(available_graphs()[name].read_text(encoding="utf-8"))
    g = nx.DiGraph()
    for n in data["nodes"]:
        g.add_node(n["id"], **{k: v for k, v in n.items() if k != "id"})
    for e in data.get("links", data.get("edges", [])):
        g.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
    return g


def require_graph() -> nx.DiGraph:
    """Return the active graph, or raise a readable error if none is loaded."""
    if state["name"] is None:
        raise ToolError("No graph loaded. Pick a codebase first.")
    return state["graph"]


def describe(node_id: str) -> dict:
    """Small JSON-friendly summary of one node."""
    return {"id": node_id, **state["graph"].nodes[node_id]}


# --------------------------------------------------------------------------- #
# Graph management tools (used by both the UI dropdown and the agent)        #
# --------------------------------------------------------------------------- #

@mcp.tool()
def list_graphs() -> list[str]:
    """List the codebases that have a graph.json available."""
    return list(available_graphs())


@mcp.tool()
def current_graph() -> str | None:
    """Name of the codebase whose graph.json is active (None if none yet)."""
    return state["name"]


@mcp.tool()
def use_graph(name: str) -> str:
    """Switch the server to the graph.json of codebase ``name`` (case-insensitive)."""
    # Accept "FastAPI" / "fastapi": map to the exact folder name.
    name = next((n for n in available_graphs() if n.lower() == name.lower()), name)
    if name not in available_graphs():
        raise ToolError(f"Unknown codebase {name!r}. Available: {list(available_graphs())}")
    state["graph"], state["name"] = load_graph(name), name
    g = state["graph"]
    return f"Now using {name}: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges."


# --------------------------------------------------------------------------- #
# Query tools (what the agent uses to answer questions)                        #
# --------------------------------------------------------------------------- #

@mcp.tool()
def graph_summary(top_n: int = 10) -> dict:
    """Overview of the active codebase: counts by node kind and the most connected nodes."""
    g = require_graph()
    kinds: dict[str, int] = {}
    for _, d in g.nodes(data=True):
        kinds[d.get("kind", "?")] = kinds.get(d.get("kind", "?"), 0) + 1
    hubs = sorted(g.degree, key=lambda x: x[1], reverse=True)[:top_n]
    return {"codebase": state["name"], "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
            "kinds": kinds, "most_connected": [{"id": n, "degree": d} for n, d in hubs]}


@mcp.tool()
def search_nodes(query: str, kind: str | None = None, limit: int = 20) -> list[dict]:
    """Find nodes whose id or label contains ``query`` (case-insensitive).

    Optionally filter by ``kind`` (module, class, function).
    """
    g, q = require_graph(), query.lower()
    hits = [n for n, d in g.nodes(data=True)
            if q in n.lower() and (kind is None or d.get("kind") == kind)]
    # Exact label matches first, then shorter ids (usually the "main" definition).
    hits.sort(key=lambda n: (g.nodes[n].get("label", "").lower() != q, len(n)))
    return [describe(n) for n in hits[:limit]]


@mcp.tool()
def get_neighbors(node_id: str, relation: str | None = None,
                  direction: str = "both", limit: int = 50) -> dict:
    """Edges around ``node_id``.

    ``relation`` filters by edge type (contains, imports, inherits, calls).
    ``direction`` is "out" (node -> X), "in" (X -> node) or "both".
    """
    g = require_graph()
    if node_id not in g:
        raise ToolError(f"No node {node_id!r}. Use search_nodes to find the exact id.")
    result: dict = {"node": describe(node_id)}
    if direction in ("out", "both"):
        result["outgoing"] = [{"target": t, **d} for _, t, d in g.out_edges(node_id, data=True)
                              if relation in (None, d.get("relation"))][:limit]
    if direction in ("in", "both"):
        result["incoming"] = [{"source": s, **d} for s, _, d in g.in_edges(node_id, data=True)
                              if relation in (None, d.get("relation"))][:limit]
    return result


@mcp.tool()
def shortest_path(source: str, target: str) -> list[dict]:
    """Shortest chain of edges connecting two nodes (ignoring edge direction)."""
    g = require_graph()
    try:
        path = nx.shortest_path(g.to_undirected(as_view=True), source, target)
    except (nx.NodeNotFound, nx.NetworkXNoPath) as exc:
        raise ToolError(f"{exc}. Use search_nodes to find exact ids.") from exc
    return [{"from": a, "to": b, "relation": (g.get_edge_data(a, b) or g.get_edge_data(b, a))["relation"]}
            for a, b in zip(path, path[1:])]


if __name__ == "__main__":
    if os.environ.get("GRAPHIFY_GRAPH"):
        use_graph(os.environ["GRAPHIFY_GRAPH"])
    mcp.run(transport="streamable-http", host="127.0.0.1", port=PORT)
