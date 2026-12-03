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
├── local_agent.py    ADK agent on the OFFICIAL graphify server, run locally (stdio)
├── local_app.py      Gradio UI for local_agent.py (port 7861)
├── local_graphify_client.py  terminal client for the official server, run locally
├── remote_graphify_client.py terminal client for the hosted Graphify MCP (OAuth)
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
cd folder
python -m venv .venv                 # once
.venv\Scripts\Activate.ps1           # every new terminal
pip install -r requirements.txt      # once
copy .env.example .env               # once, then put your Gemini key in .env
python app.py                        # open http://127.0.0.1:7860
```

All settings live in `.env` (see `.env.example`). To use Vertex AI instead of an API key, set `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` there.

Other ways to run the pieces:

```powershell
python server.py                                   # server on its own
python agent.py flask "How does routing work?"     # one question from the terminal
```

Settings (environment variables): `GRAPHIFY_MODEL` (default `gemini-3.5-flash-lite`), `GRAPHIFY_GRAPHS_DIR` (default `./graphs`), `GRAPHIFY_PORT` (default `8765`), `GRAPHIFY_MCP_URL`, `GRAPHIFY_GRAPH` (codebase to load at server start).

## Using the official graphify MCP server locally

Use these when the hosted endpoint (`https://api.graphify.com/mcp`) is blocked. They start the official server from the `graphifyy` package on your machine (`python -m graphify.serve graphs/<name>/graph.json`, over stdio), so nothing goes over the network except the Gemini calls.

- **`local_app.py`**: the same UI as `app.py`, but its agent (`local_agent.py`) uses the official server's tools (`query_graph`, `get_node`, `get_neighbors`, `shortest_path`, `affected`, `god_nodes`, ...).
- The official server loads one graph.json when it starts and has no switch tool. So **changing the dropdown restarts the server** with the chosen graph.json, and the chat shows "Loading graph..." meanwhile. That takes a few seconds for BillingCenter and about a second for small graphs. Questions after that are fast.
- A question that names another codebase switches to it first, and the dropdown follows. The chat history is kept across switches.
- Each browser tab gets its own server process.

```powershell
pip install -r requirements.txt                  # includes graphifyy[mcp]
python local_app.py                              # open http://127.0.0.1:7861
python local_agent.py flask "How does routing work?"   # one question from the terminal
python local_graphify_client.py BillingCenter    # call the tools yourself: list / schema / call
```

## Commands at a glance

| What | Command |
|---|---|
| Demo app (our server + ADK agent + UI) | `python app.py` |
| Our MCP server on its own | `python server.py` |
| One agent question from the terminal | `python agent.py flask "How does routing work?"` |
| Demo app on the official graphify server (local) | `python local_app.py` |
| One question, official server | `python local_agent.py flask "How does routing work?"` |
| Official server tools by hand | `python local_graphify_client.py [codebase or graph.json]` |
| Hosted Graphify MCP (OAuth) | `python remote_graphify_client.py` |

## Assumptions (change these if they don't fit)

- **LLM:** Gemini via ADK's native support, model `gemini-3.5-flash-lite`. ADK can also use other models through LiteLLM.
- **How the server picks a graph:** one folder per codebase under `graphs/`, switched with the `use_graph` MCP tool.
- **One active graph per server:** every browser tab shares it. That's fine for a demo, but not for many users at once.
- **Sample graphs** come from a simple AST scan, not the real graphify extractor. `calls` and `inherits` edges are matched by name, so some are missing or wrong.
