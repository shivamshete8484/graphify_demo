"""Run the graphify MCP server LOCALLY and use its tools.

Use this instead of remote_graphify_client.py when the hosted endpoint
(https://api.graphify.com/mcp) is blocked. Nothing goes over the network:
the official graphify server (the ``graphifyy`` package) is started on this
machine as a child process, and we talk to it over stdin/stdout (stdio).

Steps (the standard MCP client pattern):
    1. describe how to start the server   (StdioServerParameters)
    2. start it and connect over stdio     (stdio_client)
    3. MCP handshake                       (ClientSession.initialize)
    4. list the tools, then call them      (list_tools / call_tool)

Prerequisites:
    pip install "graphifyy[mcp]"

Run:
    python local_graphify_client.py                   # graphs/BillingCenter/graph.json
    python local_graphify_client.py flask             # a codebase name from graphs/
    python local_graphify_client.py C:\\path\\to\\graph.json
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

GRAPHS_DIR = Path(__file__).parent / "graphs"
DEFAULT_CODEBASE = "BillingCenter"


def resolve_graph(arg: str) -> Path:
    """Turn a codebase name (e.g. "flask") or a file path into a graph.json path."""
    path = Path(arg)
    if path.suffix != ".json":                    # a name, not a file
        path = GRAPHS_DIR / arg / "graph.json"
    if not path.exists():
        names = ", ".join(p.parent.name for p in GRAPHS_DIR.glob("*/graph.json"))
        raise FileNotFoundError(f"{path} not found. Codebases in graphs/: {names}")
    return path.resolve()


def render_content(result: Any) -> str:
    """Convert an MCP tool result to readable terminal text."""
    output: list[str] = []
    for item in getattr(result, "content", []):
        text = getattr(item, "text", None)
        output.append(text if text is not None else str(item))
    return "\n".join(output) or "(no content returned)"


async def connect(graph_path: Path) -> None:
    """Start the local server, list its tools, and open an interactive CLI."""
    # 1. The same command you could type yourself:  python -m graphify.serve <graph.json>
    #    sys.executable = this venv's python, so the server uses the same packages.
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "graphify.serve", str(graph_path)],   # stdio is the default transport
    )

    print(f"Starting the local graphify MCP server on {graph_path} ...")
    print("(a big graph like BillingCenter can take a few seconds to load)\n")

    # 2. + 3. Launch it, connect over stdin/stdout, and do the MCP handshake.
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # 4a. Which tools does the server offer?
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            print(f"Connected. Available tools: {len(tools)}")
            for tool in tools.values():
                description = (tool.description or "").splitlines()[0][:90]
                print(f"  - {tool.name}: {description}")

            # A first call so you can see it works: the size of the graph.
            if "graph_stats" in tools:
                print("\n=== graph_stats ===")
                print(render_content(await session.call_tool("graph_stats", {})))

            print("\nCommands:")
            print("  list                         show all tools")
            print("  schema <tool_name>           show a tool's arguments")
            print("  call <tool_name> <JSON>      run a tool")
            print('  Example: call query_graph {"question": "how are invoices created"}')
            print("  quit")

            # 4b. Simple read-eval-print loop. input() runs in a thread so the
            #     MCP connection keeps working while we wait for the user.
            while True:
                try:
                    command = (await asyncio.to_thread(input, "\ngraphify> ")).strip()
                except EOFError:                   # end of piped input
                    break

                if not command:
                    continue
                if command.lower() in {"quit", "exit"}:
                    break

                if command.lower() == "list":
                    for tool in tools.values():
                        print(f"- {tool.name}: {(tool.description or '').splitlines()[0]}")
                    continue

                if command.startswith("schema "):
                    tool = tools.get(command.split(maxsplit=1)[1])
                    if tool is None:
                        print("Unknown tool")
                        continue
                    # mcp 2.x calls it input_schema (older versions: inputSchema).
                    schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", {})
                    print(json.dumps(schema, indent=2))
                    continue

                if command.startswith("call "):
                    parts = command.split(maxsplit=2)
                    tool_name = parts[1] if len(parts) > 1 else ""
                    raw_arguments = parts[2] if len(parts) > 2 else "{}"

                    if tool_name not in tools:
                        print(f"Unknown tool: {tool_name}")
                        continue
                    try:
                        arguments = json.loads(raw_arguments)
                    except json.JSONDecodeError as exc:
                        print(f"Invalid JSON arguments: {exc}")
                        continue
                    if not isinstance(arguments, dict):
                        print("Tool arguments must be a JSON object.")
                        continue

                    try:
                        result = await session.call_tool(tool_name, arguments)
                        print(render_content(result))
                    except Exception as exc:
                        print(f"Tool call failed: {type(exc).__name__}: {exc}")
                    continue

                print("Unknown command. Use: list, schema <tool>, call <tool> <JSON>, or quit")


if __name__ == "__main__":
    try:
        graph = resolve_graph(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CODEBASE)
        asyncio.run(connect(graph))
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as exc:
        print(f"\nFailed: {type(exc).__name__}: {exc}")
        sys.exit(1)
