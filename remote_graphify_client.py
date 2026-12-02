"""Connect to Graphify's hosted MCP server through OAuth.

Prerequisites:
    pip install mcp
    Node.js 18+ with npx available

Run:
    python remote_graphify_client.py
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

GRAPHIFY_MCP_URL = "https://api.graphify.com/mcp"


def require_npx() -> str:
    """Return the npx path, or raise a clear setup error."""
    executable = shutil.which("npx")
    if executable:
        return executable

    raise RuntimeError(
        "npx was not found. Install Node.js 18 or newer, reopen PowerShell, "
        "and verify installation with: npx --version"
    )


def render_content(result: Any) -> str:
    """Convert an MCP tool result to readable terminal text."""
    output: list[str] = []

    for item in getattr(result, "content", []):
        text = getattr(item, "text", None)
        if text is not None:
            output.append(text)
            continue

        try:
            output.append(json.dumps(item.model_dump(), indent=2))
        except (AttributeError, TypeError):
            output.append(str(item))

    return "\n".join(output) or "(no content returned)"


async def connect() -> None:
    """Connect, authenticate, list tools, and open an interactive CLI."""
    server = StdioServerParameters(
        command=require_npx(),
        args=[
            "-y",
            "mcp-remote@latest",
            GRAPHIFY_MCP_URL,
        ],
    )

    print(f"Connecting to {GRAPHIFY_MCP_URL} ...")
    print("On first use, complete Graphify sign-in in the browser.\n")

    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools_result = await session.list_tools()
            tools = {tool.name: tool for tool in tools_result.tools}

            print(f"Connected successfully. Available tools: {len(tools)}")
            for tool in tools.values():
                description = (tool.description or "").splitlines()[0]
                print(f"  - {tool.name}: {description}")

            if "list_repositories" in tools:
                print("\n=== Accessible Graphify repositories ===")
                result = await session.call_tool("list_repositories", {})
                print(render_content(result))

            print("\nCommands:")
            print("  list")
            print("  call <tool_name> <JSON arguments>")
            print('  Example: call list_repositories {}')
            print("  quit")

            while True:
                command = (await asyncio.to_thread(input, "\ngraphify> ")).strip()

                if not command:
                    continue

                if command.lower() in {"quit", "exit"}:
                    break

                if command.lower() == "list":
                    for tool in tools.values():
                        print(f"- {tool.name}: {tool.description or ''}")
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

                print("Unknown command. Use: list, call <tool> <JSON>, or quit")


if __name__ == "__main__":
    try:
        asyncio.run(connect())
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as exc:
        print(f"\nConnection failed: {type(exc).__name__}: {exc}")
        sys.exit(1)
