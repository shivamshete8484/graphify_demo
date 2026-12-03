"""Google ADK agent that uses the OFFICIAL graphify MCP server, run locally.

Unlike ``agent.py`` (which talks to our own ``server.py`` over HTTP), this
starts the real graphify server from the ``graphifyy`` package on this machine:

    python -m graphify.serve graphs/<codebase>/graph.json      (stdio)

Nothing goes over the network except the Gemini calls the agent makes.

The official server loads ONE graph.json when it starts and has no "switch"
tool. So switching codebase = stop that server and start a new one with the
other graph.json. The chat history is kept in a shared session service, so
the conversation carries on across switches.

LLM: Gemini through ADK, same settings as agent.py (``GOOGLE_API_KEY`` or the
Vertex AI variables in .env, optional ``GRAPHIFY_MODEL``).

Try it from a terminal:  python local_agent.py flask "How does routing work?"
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # read settings (API key, model, ...) from .env before anything uses them

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from google.genai import types
from mcp import StdioServerParameters

GRAPHS_DIR = Path(os.environ.get("GRAPHIFY_GRAPHS_DIR", Path(__file__).parent / "graphs"))
MODEL = os.environ.get("GRAPHIFY_MODEL", "gemini-3.5-flash-lite")
APP_NAME, USER_ID = "graphify_local_demo", "demo_user"

# The official server's query tools the agent may call. Its PR tools
# (list_prs, get_pr_impact, triage_prs) need GitHub, so they are left out.
AGENT_TOOLS = ["query_graph", "get_node", "get_neighbors", "shortest_path",
               "affected", "god_nodes", "graph_stats", "get_community", "import_cycles"]

INSTRUCTION = """You answer questions about the codebase "{codebase}" using ONLY the
graphify tools, which query its knowledge graph (graph.json).

How to work:
1. Start with query_graph for most questions (pass the user's question).
   Keep token_budget at 2000 or less; big graphs match thousands of nodes.
2. Use get_node for one symbol's details, get_neighbors for what it connects to,
   shortest_path to link two concepts, affected for "what breaks if X changes".
3. Use god_nodes / graph_stats for "overview" or "most important" questions.
Answer concisely, cite node names and source files, and say so when the graph
does not contain the answer."""


def list_codebases() -> list[str]:
    """Names of the codebases that have a graphs/<name>/graph.json."""
    return sorted(p.parent.name for p in GRAPHS_DIR.glob("*/graph.json"))


def named_codebase(question: str, current: str) -> str | None:
    """Return another codebase the question names as a word (e.g. "flask"), if any."""
    for name in list_codebases():
        if name != current and re.search(rf"\b{re.escape(name)}\b", question, re.IGNORECASE):
            return name
    return None


def build_toolset(codebase: str) -> McpToolset:
    """Describe how ADK should start the official graphify server for one codebase."""
    graph_json = (GRAPHS_DIR / codebase / "graph.json").resolve()
    server = StdioServerParameters(
        command=sys.executable,                          # this venv's python
        args=["-m", "graphify.serve", str(graph_json)],  # stdio is the default transport
    )
    # timeout: allow time for the server process to start (it loads the graph later).
    return McpToolset(connection_params=StdioConnectionParams(server_params=server, timeout=60),
                      tool_filter=AGENT_TOOLS)


def build_agent(toolset: McpToolset) -> LlmAgent:
    """Create the ADK agent wired to one running graphify server's tools."""
    return LlmAgent(
        name="graphify_local_agent",
        model=MODEL,
        instruction=INSTRUCTION,  # "{codebase}" is filled from session state by ADK
        tools=[toolset],
    )


class LocalGraphifyChat:
    """One chat conversation, backed by one local official graphify server at a time."""

    def __init__(self) -> None:
        self.sessions = InMemorySessionService()  # outlives the runners, so history survives switches
        self.runner: Runner | None = None
        self.codebase: str | None = None
        self.session_id: str | None = None
        self.lock = asyncio.Lock()  # one switch or question at a time (a switch stops the server)

    async def switch(self, codebase: str) -> str:
        """Stop the current server (if any) and start one on ``codebase``'s graph.json.

        Returns a short status line, e.g. "Now using flask: 398 nodes, 720 edges (0.4 s)".
        """
        async with self.lock:
            return await self._switch(codebase)

    async def _switch(self, codebase: str) -> str:
        """The work behind ``switch`` (call it with the lock held)."""
        if codebase == self.codebase and self.runner is not None:
            return f"Already using {codebase}."
        started = time.perf_counter()
        if self.runner is not None:
            await self.runner.close()  # closes the MCP connection, which stops the old server

        toolset = build_toolset(codebase)
        self.runner = Runner(agent=build_agent(toolset), app_name=APP_NAME,
                             session_service=self.sessions)
        self.codebase = codebase

        # The server loads graph.json lazily, on the first request. Read its
        # "Graph Stats" resource now, so the wait happens here (while the UI
        # shows "loading graph...") and not in the middle of the first question.
        contents = await toolset.read_resource("Graph Stats")
        stats = dict(re.findall(r"(Nodes|Edges): (\d+)", contents[0].text))
        seconds = time.perf_counter() - started
        return (f"Now using {codebase}: {stats.get('Nodes', '?')} nodes, "
                f"{stats.get('Edges', '?')} edges ({seconds:.1f} s)")

    async def ask(self, question: str) -> tuple[str, list[str]]:
        """Send one question; return (final answer, list of tool calls made)."""
        async with self.lock:
            return await self._ask(question)

    async def _ask(self, question: str) -> tuple[str, list[str]]:
        """The work behind ``ask`` (call it with the lock held)."""
        if self.runner is None:
            raise RuntimeError("Pick a codebase first (call switch).")
        if self.session_id is None:
            session = await self.sessions.create_session(app_name=APP_NAME, user_id=USER_ID)
            self.session_id = session.id

        message = types.Content(role="user", parts=[types.Part(text=question)])
        answer, trace = "", []
        async for event in self.runner.run_async(
                user_id=USER_ID, session_id=self.session_id, new_message=message,
                state_delta={"codebase": self.codebase}):  # keeps the instruction up to date
            for call in event.get_function_calls():
                trace.append(f"{call.name}({dict(call.args or {})})")
            if event.is_final_response() and event.content and event.content.parts:
                answer = "".join(p.text or "" for p in event.content.parts)
        return answer, trace

    async def close(self) -> None:
        """Stop the server and the runner."""
        if self.runner is not None:
            await self.runner.close()
            self.runner = None


async def _main(codebase: str, question: str) -> None:
    """CLI helper: start the server on ``codebase`` and ask one question."""
    chat = LocalGraphifyChat()
    print(await chat.switch(codebase))
    answer, trace = await chat.ask(question)
    print("\n".join(f"  tool: {t}" for t in trace))
    print(answer)
    await chat.close()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1], " ".join(sys.argv[2:])))
