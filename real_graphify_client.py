"""Use the REAL graphify MCP server (the official ``graphifyy`` package).

This script is separate from the demo app. It uses the standard MCP client
pattern:

    1. describe how to launch the server   (StdioServerParameters)
    2. open a stdio connection to it       (stdio_client)
    3. start an MCP session and handshake  (ClientSession.initialize)
    4. list the tools, then call some      (list_tools / call_tool)

The real server is started with one graph.json, given on the command line.

    python real_graphify_client.py                             # graphs/flask/graph.json
    python real_graphify_client.py graphs/httpx/graph.json Client "how are requests sent"

Arguments: [graph.json] [a symbol name to look up] [a free-text question]
Install the server once with:  pip install "graphifyy[mcp]"
"""

from __future__ import annotations

import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def show(title: str, result) -> None:
    """Print a tool result (the real server returns plain text)."""
    print(f"\n=== {title} ===")
    for item in result.content:
        print(getattr(item, "text", item))


async def main(graph_path: str, symbol: str, question: str) -> None:
    """Connect to the real graphify MCP server and run a few example queries."""
    # 1. How to start the server: the same command you would type in a terminal.
    server = StdioServerParameters(
        command=sys.executable,                      # this venv's python
        args=["-m", "graphify.serve", graph_path],   # stdio is the default transport
    )

    # 2. + 3. Launch it, connect over stdin/stdout, and do the MCP handshake.
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 4a. Which tools does the server offer?
            tools = (await session.list_tools()).tools
            print(f"Connected to the real graphify MCP server ({len(tools)} tools):")
            for tool in tools:
                print(f"  - {tool.name}: {tool.description.splitlines()[0][:90]}")

            # 4b. Call a few of them.
            show("graph_stats: size of the graph",
                 await session.call_tool("graph_stats", {}))
            show("god_nodes: most connected nodes",
                 await session.call_tool("god_nodes", {"top_n": 5}))
            show(f"get_node: details of '{symbol}'",
                 await session.call_tool("get_node", {"label": symbol}))
            show(f"get_neighbors: what '{symbol}' connects to",
                 await session.call_tool("get_neighbors", {"label": symbol, "token_budget": 400}))
            show(f"query_graph: '{question}'",
                 await session.call_tool("query_graph", {"question": question, "token_budget": 600}))


if __name__ == "__main__":
    defaults = ["graphs/flask/graph.json", "Flask", "how does routing work"]
    args = sys.argv[1:] + defaults[len(sys.argv) - 1:]
    asyncio.run(main(*args[:3]))
