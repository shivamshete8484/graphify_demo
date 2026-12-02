"""Google ADK agent that answers questions about a codebase via the graphify MCP server.

The agent never reads source code. It only sees the knowledge graph through the
MCP server's query tools (graph_summary, search_nodes, get_neighbors,
shortest_path). Which codebase that graph describes is decided by the UI,
which calls ``use_graph`` on the same server (see ``switch_codebase`` below),
or by the agent itself when a question names another codebase.

LLM (ASSUMPTION): Gemini through ADK's native integration. Set
``GOOGLE_API_KEY`` (Google AI Studio) or the Vertex AI variables, and
optionally ``GRAPHIFY_MODEL`` to pick another model.

Try it from a terminal (server must be running):  python agent.py flask "How is routing done?"
"""

from __future__ import annotations

import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()  # read settings (API key, model, ...) from .env before anything uses them

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.genai import types
from mcp import Client

MCP_URL = os.environ.get("GRAPHIFY_MCP_URL", "http://127.0.0.1:8765/mcp")
MODEL = os.environ.get("GRAPHIFY_MODEL", "gemini-3.5-flash-lite") 
APP_NAME, USER_ID = "graphify_demo", "demo_user"

# Tools the agent may call: switching tools (so it can follow a question to
# another codebase) plus the query tools. ``current_graph`` is for the UI.
AGENT_TOOLS = ["list_graphs", "use_graph",
               "graph_summary", "search_nodes", "get_neighbors", "shortest_path"]

INSTRUCTION = """You answer questions about codebases using ONLY the graphify tools,
which query a knowledge graph (graph.json) of ONE codebase at a time.
The codebase currently selected in the UI is "{codebase}".

Choosing the codebase (do this first, every turn):
- If the question names a different codebase (e.g. "fastapi", "the requests
  repo"), call list_graphs, then use_graph with the matching name BEFORE any
  other tool, and say in your answer that you switched to it.
- If it names a codebase that list_graphs does not have, say so and stop.
- Otherwise keep using "{codebase}".

Graph model: nodes are modules, classes and functions (ids look like
"package.module.Class.method"). Edges are contains, imports, inherits and calls.
"calls" and "inherits" edges are INFERRED from names, so they can be incomplete.

How to work:
1. Use search_nodes to turn names in the question into exact node ids.
2. Use get_neighbors / shortest_path to follow relationships.
3. Use graph_summary for "overview" or "most important" questions.
Answer concisely, cite node ids and source files, and say so when the graph
does not contain the answer."""


def build_agent() -> LlmAgent:
    """Create the ADK agent wired to the graphify MCP server's tools."""
    return LlmAgent(
        name="graphify_agent",
        model=MODEL,
        instruction=INSTRUCTION,  # "{codebase}" is filled from session state by ADK
        tools=[McpToolset(connection_params=StreamableHTTPConnectionParams(url=MCP_URL),
                          tool_filter=AGENT_TOOLS)],
    )


async def list_codebases() -> list[str]:
    """Ask the MCP server which codebases have a graph.json."""
    async with Client(MCP_URL) as client:
        result = await client.call_tool("list_graphs", {})
    return list(result.structured_content["result"])


async def active_codebase() -> str | None:
    """Ask the MCP server which codebase is active (the agent may have switched it)."""
    async with Client(MCP_URL) as client:
        result = await client.call_tool("current_graph", {})
    return result.structured_content["result"]


async def switch_codebase(name: str) -> str:
    """Point the (already running) MCP server at another codebase's graph.json."""
    async with Client(MCP_URL) as client:
        result = await client.call_tool("use_graph", {"name": name})
    return result.content[0].text


class GraphifyChat:
    """One chat conversation: an ADK runner plus a session that remembers history."""

    def __init__(self, agent: LlmAgent | None = None) -> None:
        self.runner = InMemoryRunner(agent=agent or build_agent(), app_name=APP_NAME)
        self.session_id: str | None = None

    async def ask(self, question: str, codebase: str) -> tuple[str, list[str]]:
        """Send one question; return (final answer, list of tool calls made).

        ``codebase`` is written into session state on every turn, so after a
        switch the agent's instruction names the new codebase while the
        conversation history (and MCP connection) carry on.
        """
        if self.session_id is None:
            session = await self.runner.session_service.create_session(
                app_name=APP_NAME, user_id=USER_ID, state={"codebase": codebase})
            self.session_id = session.id

        message = types.Content(role="user", parts=[types.Part(text=question)])
        answer, trace = "", []
        async for event in self.runner.run_async(
                user_id=USER_ID, session_id=self.session_id, new_message=message,
                state_delta={"codebase": codebase}):
            for call in event.get_function_calls():
                trace.append(f"{call.name}({dict(call.args or {})})")
            if event.is_final_response() and event.content and event.content.parts:
                answer = "".join(p.text or "" for p in event.content.parts)
        return answer, trace

    async def close(self) -> None:
        """Shut down the runner (closes the MCP connection)."""
        await self.runner.close()


async def _main(codebase: str, question: str) -> None:
    """CLI helper: switch the server to ``codebase`` and ask one question."""
    print(await switch_codebase(codebase))
    chat = GraphifyChat()
    answer, trace = await chat.ask(question, codebase)
    print("\n".join(f"  tool: {t}" for t in trace))
    print(answer)
    await chat.close()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1], " ".join(sys.argv[2:])))
