"""Web UI for the OFFICIAL graphify MCP server, run locally (no hosted endpoint).

Same layout as app.py, but the agent comes from local_agent.py, so the
answers come from the real graphify server (``python -m graphify.serve``)
instead of our own server.py.

Switching codebase restarts that server with the chosen graph.json. The chat
shows "Loading graph..." while it restarts: a few seconds for a big graph
like BillingCenter, under a second for small ones. Questions are fast after that.
A question that names another codebase ("how does flask do routing?")
switches to it first, and the dropdown follows.

Each browser tab gets its own chat and its own server process.

Run:  python local_app.py
Then open http://127.0.0.1:7861
"""

from __future__ import annotations

import gradio as gr

from local_agent import LocalGraphifyChat, list_codebases, named_codebase


def note(text: str) -> dict:
    """A small italic status line in the chat."""
    return {"role": "assistant", "content": f"*{text}*"}


async def on_pick(codebase: str, history: list, chat: LocalGraphifyChat | None):
    """Dropdown changed (or page loaded): restart the server on the new graph.json.

    This is a generator: Gradio shows each ``yield`` right away, so the user
    sees "Loading graph..." first and the result when the server is ready.
    """
    chat = chat or LocalGraphifyChat()  # one chat (and one server) per browser tab
    if codebase == chat.codebase:  # already loaded (the dropdown can fire twice)
        yield history, chat
        return
    history = history + [note(f"Loading graph for {codebase}...")]
    yield history, chat
    try:
        status = await chat.switch(codebase)
    except Exception as exc:  # e.g. graphifyy not installed
        status = f"Could not start the graphify server: {exc}"
    yield history[:-1] + [note(status)], chat  # replace the loading line with the result


async def on_ask(question: str, history: list, codebase: str, chat: LocalGraphifyChat | None):
    """User sent a question: switch first if it names another codebase, then ask the agent."""
    if not question.strip() or chat is None:
        yield "", history, chat, gr.update(), gr.update()
        return
    history = history + [{"role": "user", "content": question}]

    other = named_codebase(question, codebase)
    if other:  # follow the question to the codebase it names
        yield "", history + [note(f"Loading graph for {other}...")], chat, gr.update(), gr.update()
        history = history + [note(await chat.switch(other))]
        codebase = other

    yield "", history + [note("Thinking...")], chat, gr.update(), gr.update(value=codebase)
    try:
        answer, trace = await chat.ask(question)
    except Exception as exc:  # show errors (e.g. missing API key) in the chat
        answer, trace = f"Error: {exc}", []
    history = history + [{"role": "assistant", "content": answer or "(no answer)"}]
    tools_md = "\n".join(f"- `{t}`" for t in trace) or "_no tool calls_"
    yield "", history, chat, tools_md, gr.update(value=codebase)


def build_ui(codebases: list[str]) -> gr.Blocks:
    """Lay out the page: codebase picker, chat, and a panel listing tool calls."""
    with gr.Blocks(title="Graphify (official server) demo") as demo:
        gr.Markdown("## Graphify agent demo: official graphify server, run locally\n"
                    "Ask questions about a codebase. The agent answers with the tools of the "
                    "official graphify MCP server, started on this machine.")
        chat_state = gr.State(None)
        with gr.Row():
            picker = gr.Dropdown(codebases, value=codebases[0], label="Codebase", scale=1)
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(height=480, label="Chat")
                box = gr.Textbox(placeholder="e.g. What are the most important classes?",
                                 show_label=False)
        with gr.Accordion("Tool calls for the last answer", open=False):
            tools = gr.Markdown("_none yet_")

        # .select fires only when the *user* picks, not when on_ask updates the value.
        picker.select(on_pick, [picker, chatbot, chat_state], [chatbot, chat_state])
        box.submit(on_ask, [box, chatbot, picker, chat_state],
                   [box, chatbot, chat_state, tools, picker])
        demo.load(on_pick, [picker, chatbot, chat_state], [chatbot, chat_state])  # start the default graph
    return demo


if __name__ == "__main__":
    names = list_codebases()
    if not names:
        raise SystemExit("No graphs found: put graph.json files in graphs/<name>/graph.json")
    build_ui(names).launch(server_name="127.0.0.1", server_port=7861)  # 7861: app.py uses 7860
