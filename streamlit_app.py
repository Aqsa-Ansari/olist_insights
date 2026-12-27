"""Olist Insights Assistant - Streamlit chat UI.   Run:  streamlit run streamlit_app.py"""
from __future__ import annotations

import gzip
import hmac
import html
import os
import shutil
import threading
import time
import uuid

import plotly.io as pio
import streamlit as st

# On a hosted deployment the settings come from the host's "secrets"; app.config reads environment variables.
try:
    os.environ.update({k: str(v) for k, v in st.secrets.items() if isinstance(v, (str, int, float))})
except Exception:  # noqa: BLE001  (no secrets file when running locally)
    pass

from app import config, memory
from app.pipeline import has_state, run_question
from app.ui_style import CSS, stepper_html

st.set_page_config(page_title="Olist Insights Assistant", page_icon="📊", layout="centered",
                   initial_sidebar_state="expanded")
st.markdown(CSS, unsafe_allow_html=True)

EXAMPLES = [
    "What are the 5 product categories with the most items sold?",
    "What percentage of delivered orders arrived late?",
    "Show 2017 monthly revenue and its growth",
    "Which customer states have the lowest average review score?",
]
TAGS = {"clarify": "I need a little more detail", "refused": "I can't do that one",
        "failed": "I couldn't verify an answer", "error": "Something got in the way"}


# ----------------------------------------------------------------------------- helpers
def safe(text: str) -> str:
    """Escape for the HTML cards; '$' would otherwise start a LaTeX formula in Streamlit markdown."""
    return html.escape(text, quote=False).replace("$", "&#36;").replace("\n", "<br>")


@st.cache_resource(show_spinner="Preparing the database...")
def unpack_database() -> None:
    """The repository ships data/olist.db.gz because the database is too large for GitHub as it is."""
    packed = config.DB_PATH.with_name(config.DB_PATH.name + ".gz")
    if packed.exists() and not config.DB_PATH.exists():
        partial = config.DB_PATH.with_name(config.DB_PATH.name + ".part")
        with gzip.open(packed, "rb") as src, partial.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        partial.replace(config.DB_PATH)


def require_password() -> None:
    """Optional: set APP_PASSWORD so that strangers cannot use up the model quota."""
    expected = os.getenv("APP_PASSWORD", "")
    if not expected or st.session_state.get("unlocked"):
        return
    given = st.text_input("Access code", type="password")
    if given and hmac.compare_digest(given.encode(), expected.encode()):
        st.session_state.unlocked = True
        st.rerun()
    if given:
        st.error("That code is not correct.")
    st.stop()


def owner() -> str:
    """Hosted apps (OLIST_PUBLIC=1) show each browser session only its own chats."""
    if os.getenv("OLIST_PUBLIC", "0") != "1":
        return ""
    return st.session_state.setdefault("owner", uuid.uuid4().hex)


def setup_problem() -> tuple[str, str] | None:
    if not config.DB_PATH.exists():
        return ("db", f"The Olist database was not found at <code>{config.DB_PATH}</code>.")
    name = config.api_key_name()
    if not os.getenv(name):
        return ("key", f"No <code>{name}</code> was found. Add it to the <code>.env</code> file or the app secrets.")
    return None


def ensure_chat() -> None:
    if "chat_id" not in st.session_state:
        st.session_state.chat_id = None
        st.session_state.messages = []
    st.session_state.setdefault("pending", None)


def load_chat(chat_id: str) -> None:
    st.session_state.chat_id = chat_id
    st.session_state.messages = memory.get_messages(chat_id)
    st.session_state.pending = None


def new_chat() -> None:
    st.session_state.chat_id = None
    st.session_state.messages = []
    st.session_state.pending = None


def render_assistant(msg: dict, key: str) -> None:
    status = msg.get("status", "answered")
    cls = status if status in TAGS else ""
    tag = f'<div class="card-tag">{TAGS[status]}</div>' if status in TAGS else ""
    body = safe(msg["content"])
    st.markdown(f'<div class="answer-card {cls}">{tag}{body}</div>', unsafe_allow_html=True)
    fig_json = msg.get("figure")
    if fig_json:
        try:
            st.plotly_chart(pio.from_json(fig_json), key=f"fig-{key}")
        except Exception:
            pass
    table = memory.payload_table(msg)
    if table is not None and len(table):
        with st.expander(f"Data table ({len(table)} rows)"):
            st.dataframe(table, hide_index=True)
    if msg.get("sql"):
        with st.expander("The SQL that ran (read-only)"):
            st.code(msg["sql"], language="sql")
    if msg.get("trace"):
        with st.expander("Agent steps (what happened behind the scenes)"):
            for line in msg["trace"]:
                st.markdown(f"- {safe(line)}")
    for w in msg.get("warnings", []):
        if w.startswith("unverified numbers"):
            st.markdown('<div class="warn">Some figures in this summary could not be matched to the data table. '
                        'Please check the table above.</div>', unsafe_allow_html=True)
        elif w.startswith("review inconclusive"):
            st.markdown('<div class="warn">The reviewer agent could not confirm this result. '
                        'Please check the SQL below.</div>', unsafe_allow_html=True)
    if msg.get("meta"):
        st.markdown(f'<div class="meta">{msg["meta"]}</div>', unsafe_allow_html=True)


def process(question: str) -> None:
    """Run the pipeline in a worker thread so the step tracker can update live."""
    is_new = st.session_state.chat_id is None
    # the Flow restores its own conversation state by chat id; messages are only handed over for chats
    # saved before that state existed
    history = None if is_new or has_state(st.session_state.chat_id) else [
        {"role": m["role"], "content": m["content"], "sql": m.get("sql", ""), "status": m.get("status", "")}
        for m in st.session_state.messages]
    if is_new:
        st.session_state.chat_id = memory.new_chat(question[:48] + ("..." if len(question) > 48 else ""), owner=owner())
    cid = st.session_state.chat_id
    memory.add_message(cid, "user", question)
    st.session_state.messages.append({"role": "user", "content": question})

    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(f'<div class="bubble-user">{safe(question)}</div>', unsafe_allow_html=True)
    with st.chat_message("assistant", avatar=":material/query_stats:"):
        slot = st.empty()
        steps: list[str] = []
        holder: dict = {}

        def worker():
            holder["r"] = run_question(question, history=history, chat_id=cid, on_step=steps.append)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        while t.is_alive():
            slot.markdown(stepper_html(list(steps)), unsafe_allow_html=True)
            time.sleep(0.2)
        t.join()
        r = holder["r"]
        slot.empty()

    payload = memory.result_to_payload(r)
    meta = ""
    if r.status == "answered":
        meta = (f"Answered in {r.latency_s:.1f}s" + (f", after {r.failures} self-correction(s)" if r.failures else "")
                + (f". About {r.total_tokens:,} tokens (${r.cost_usd:.4f})." if r.total_tokens else "."))
    if r.truncated:
        meta += " The result was capped at 1,000 rows."
    payload["meta"] = meta
    memory.add_message(cid, "assistant", r.answer, payload)
    st.session_state.messages.append({"role": "assistant", "content": r.answer, **payload})
    st.rerun()


# ----------------------------------------------------------------------------- page
require_password()
unpack_database()
ensure_chat()

with st.sidebar:
    st.markdown('<div class="brand">Olist Insights Assistant</div>'
                '<div class="brand-sub">Ask your sales data anything, in plain English.</div>', unsafe_allow_html=True)
    if st.button("New chat", type="primary", width="stretch"):
        new_chat()
        st.rerun()
    chats = memory.list_chats(owner=owner())
    if chats:
        st.markdown('<div class="side-title">Saved chats</div>', unsafe_allow_html=True)
    for c in chats:
        col1, col2 = st.columns([5, 1])
        if col1.button(c["title"] or "Chat", key=f"open-{c['id']}", width="stretch"):
            load_chat(c["id"])
            st.rerun()
        if col2.button(":material/close:", key=f"del-{c['id']}", help="Delete this chat"):
            memory.delete_chat(c["id"])
            if st.session_state.chat_id == c["id"]:
                new_chat()
            st.rerun()
    st.markdown(f'<div class="side-note">Model: {config.MODEL}<br>The database is opened read-only. '
                'Customer identifiers are masked and exact locations are never shown.</div>', unsafe_allow_html=True)

problem = setup_problem()
if problem:
    kind, text = problem
    steps_txt = ("Put the nine Olist CSV files (or the Kaggle zip) in the <code>data</code> folder, then run "
                 "<code>python scripts/load_data.py</code>." if kind == "db" else
                 f"Copy <code>.env.example</code> to <code>.env</code> and paste your key after <code>{config.api_key_name()}=</code>.")
    st.markdown(f'<div class="hero"><h1>Almost ready</h1></div><div class="setup-card">{text}<br><br>{steps_txt}</div>',
                unsafe_allow_html=True)
    st.stop()

if not st.session_state.messages and not st.session_state.pending:
    st.markdown(
        '<div class="hero"><h1>What would you like to know about your orders?</h1>'
        '<p>Ask about sales, delivery, payments, reviews, products or sellers. I write and check the database query for you, '
        'then explain the result with a chart.</p>'
        '<span class="pill sage">Read-only access</span><span class="pill blue">Customer data masked</span>'
        '<span class="pill">Every answer shows its SQL</span></div>', unsafe_allow_html=True)
    cols = st.columns(2)
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 2].button(ex, key=f"ex-{i}", width="stretch"):
            st.session_state.pending = ex
            st.rerun()

for i, m in enumerate(st.session_state.messages):
    if m["role"] == "user":
        with st.chat_message("user", avatar=":material/person:"):
            st.markdown(f'<div class="bubble-user">{safe(m["content"])}</div>', unsafe_allow_html=True)
    else:
        with st.chat_message("assistant", avatar=":material/query_stats:"):
            render_assistant(m, key=f"{st.session_state.chat_id}-{i}")

typed = st.chat_input("Ask a question about the Olist data")
question = st.session_state.pending or typed
if question:
    st.session_state.pending = None
    process(question.strip())
