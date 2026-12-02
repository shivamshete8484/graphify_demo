"""Minimal web UI: pick a codebase, then chat with the graphify agent about it.

Changing the dropdown calls ``use_graph`` on the running MCP server, so the
agent's next answer comes from the new codebase's graph.json while the chat
(and the agent's MCP connection) keep going. The agent can also switch by
itself when a question names another codebase; the dropdown then follows it.

Run:  python app.py      (starts server.py for you if it isn't running)
Then open http://127.0.0.1:7860
"""

from __future__ import annotations

import asyncio
import atexit
import subprocess
import sys
import time
from pathlib import Path

import gradio as gr

from agent import GraphifyChat, active_codebase, list_codebases, switch_codebase


def ensure_server() -> list[str]:
    """Start server.py in the background if needed; return the codebase names."""
    try:
        return asyncio.run(list_codebases())
    except Exception:
        server = subprocess.Popen([sys.executable, str(Path(__file__).parent / "server.py")])
        atexit.register(server.terminate)  # stop our server when the app stops
    for _ in range(30):  # wait up to ~15 s for it to come up
        time.sleep(0.5)
        try:
            return asyncio.run(list_codebases())
        except Exception:
            pass
    raise RuntimeError("Could not reach the graphify MCP server on port 8765.")


async def on_pick(codebase: str, history: list):
    """Dropdown changed: switch the MCP server's graph and note it in the chat."""
    status = await switch_codebase(codebase)
    history = history + [{"role": "assistant", "content": f"*{status}*"}]
    return history


async def on_ask(question: str, history: list, codebase: str, chat: GraphifyChat | None):
    """User sent a question: run the ADK agent and show its answer and tool calls.

    Afterwards the dropdown is set to whatever codebase the server now uses,
    because the agent may have switched to the one named in the question.
    """
    if not question.strip():
        return "", history, chat, gr.update(), gr.update()
    chat = chat or GraphifyChat()  # one agent conversation per browser tab
    history = history + [{"role": "user", "content": question}]
    try:
        answer, trace = await chat.ask(question, codebase)
    except Exception as exc:  # show errors (e.g. missing API key) in the chat
        answer, trace = f"Error: {exc}", []
    history = history + [{"role": "assistant", "content": answer or "(no answer)"}]
    tools_md = "\n".join(f"- `{t}`" for t in trace) or "_no tool calls_"
    now_active = await active_codebase() or codebase
    if now_active != codebase:  # the agent followed the question to another codebase
        history = history + [{"role": "assistant", "content": f"*Agent switched to {now_active}.*"}]
    return "", history, chat, tools_md, gr.update(value=now_active)


def build_ui(codebases: list[str]) -> gr.Blocks:
    """Lay out the page: codebase picker, chat, and a panel listing tool calls."""
    with gr.Blocks(title="Graphify agent demo") as demo:
        gr.Markdown("## Graphify agent demo\nAsk questions about a codebase; "
                    "the agent answers using the graphify MCP server's knowledge graph.")
        chat_state = gr.State(None)
        with gr.Row():
            picker = gr.Dropdown(codebases, value=codebases[0], label="Codebase", scale=1)
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(height=480, label="Chat")
                box = gr.Textbox(placeholder="e.g. What are the most important classes?",
                                 show_label=False)
        with gr.Accordion("Tool calls for the last answer", open=False):
            tools = gr.Markdown("_none yet_")

        # .input fires only when the *user* picks, not when on_ask updates the value.
        picker.input(on_pick, [picker, chatbot], chatbot)
        box.submit(on_ask, [box, chatbot, picker, chat_state],
                   [box, chatbot, chat_state, tools, picker])
        demo.load(on_pick, [picker, chatbot], chatbot)  # load the default graph
    return demo


if __name__ == "__main__":
    build_ui(ensure_server()).launch(server_name="127.0.0.1", server_port=7860)
