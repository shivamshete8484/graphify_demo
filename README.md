# Graphify agent demo

A small demo of three pieces working together:

1. **`server.py`**: a local graphify **MCP server** that loads a code knowledge graph (`graph.json`) and exposes query tools.
2. **`agent.py`**: a **Google ADK** agent (Gemini) that answers questions by calling those MCP tools.
3. **`app.py`**: a minimal **Gradio UI**. Pick one of 8 codebases and chat. Changing the pick switches which `graph.json` the server uses, in the middle of the same session.

```
graphify/
├── server.py         MCP server (Streamable HTTP, port 8765)
├── agent.py          Google ADK agent + helpers to switch codebase
├── app.py            Gradio UI (port 7860); starts the server if needed
├── build_graphs.py   builds the sample graphs/<repo>/graph.json files
├── real_graphify_client.py  separate script: talks to the REAL graphify MCP server
├── graphs/           one folder per codebase, each with a graph.json
└── requirements.txt
```

## How it fits together

```
 Browser ──► app.py (Gradio)
               │  dropdown change ──► MCP call use_graph("flask") ─┐
               │  question ──► ADK agent (Gemini)                  ▼
               │                 └─ MCP calls search_nodes, ──► server.py ──► graphs/flask/graph.json
               │                    get_neighbors, ...          (one process, one active graph)
```

The server runs over **HTTP instead of stdio** on purpose. With stdio, each client starts its own copy of the server, so the UI's switch would not reach the agent's copy. Over HTTP the UI and the agent talk to the same process.

The codebase can change in two ways:

- **The user picks it in the dropdown.** The UI calls `use_graph` on the server.
- **The question names another codebase** ("tell me about the fastapi files" while click is selected). The agent calls `list_graphs` and then `use_graph` itself before answering. After each answer the UI asks the server for `current_graph` and moves the dropdown to match.

The selected codebase name is put into ADK session state each turn, so the agent's instruction always names it. The agent's query tools are `graph_summary`, `search_nodes`, `get_neighbors` and `shortest_path`.

## Run it (PowerShell)

```powershell
cd C:\Users\shete\OneDrive\Desktop\graphify
python -m venv .venv                 # once
.venv\Scripts\Activate.ps1           # every new terminal
pip install -r requirements.txt      # once
copy .env.example .env               # once, then put your Gemini key in .env
python build_graphs.py               # only if graphs/ is empty
python app.py                        # open http://127.0.0.1:7860
```

All settings live in `.env` (see `.env.example`). To use Vertex AI instead of an API key, set `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` there.

Other ways to run the pieces:

```powershell
python server.py                                   # server on its own
python agent.py flask "How does routing work?"     # one question from the terminal
```

Settings (environment variables): `GRAPHIFY_MODEL` (default `gemini-3.5-flash-lite`), `GRAPHIFY_GRAPHS_DIR` (default `./graphs`), `GRAPHIFY_PORT` (default `8765`), `GRAPHIFY_MCP_URL`, `GRAPHIFY_GRAPH` (codebase to load at server start).

## The graphs

The folder had no graphs, so `build_graphs.py` creates sample ones for 8 real Python packages already installed on this machine: flask, click, jinja2, werkzeug, requests, httpx, rich, fastapi. It uses Python's `ast` module to find modules, classes and functions, and `contains`, `imports`, `inherits` and `calls` edges. It writes graphify's node-link format (`nodes` + `links`).

To use your own repos instead:

```powershell
python build_graphs.py myrepo=C:\code\myrepo
```

Or drop a real graphify output into `graphs/<name>/graph.json`. The server reads any node-link JSON with `nodes` and `links` (or `edges`). The tools read the `label`, `kind` and `source_file` fields when they are there.

## Separate script: the real graphify MCP server

`real_graphify_client.py` is not part of the demo app. It connects to the official graphify MCP server (`graphifyy` package) using the standard MCP client pattern: `StdioServerParameters`, then `stdio_client`, then `ClientSession.initialize()`, then `list_tools` / `call_tool`. It lists the tools and runs a few example queries on one graph.json.

```powershell
pip install "graphifyy[mcp]"                     # once (already in requirements.txt)
python real_graphify_client.py                   # uses graphs/flask/graph.json
python real_graphify_client.py graphs/httpx/graph.json Client "how are requests sent"
```

Arguments: `[graph.json] [symbol to look up] [free-text question]`. The real server is started with one graph.json and stays on it. To use another codebase, run the script again with a different file.

## Commands at a glance

| What | Command |
|---|---|
| Demo app (our server + ADK agent + UI) | `python app.py` |
| Our MCP server on its own | `python server.py` |
| One agent question from the terminal | `python agent.py flask "How does routing work?"` |
| Real graphify MCP server script | `python real_graphify_client.py [graph.json] [symbol] [question]` |

## Assumptions (change these if they don't fit)

- **LLM:** Gemini via ADK's native support, model `gemini-3.5-flash-lite`. ADK can also use other models through LiteLLM.
- **How the server picks a graph:** one folder per codebase under `graphs/`, switched with the `use_graph` MCP tool.
- **One active graph per server:** every browser tab shares it. That's fine for a demo, but not for many users at once.
- **Sample graphs** come from a simple AST scan, not the real graphify extractor. `calls` and `inherits` edges are matched by name, so some are missing or wrong.
