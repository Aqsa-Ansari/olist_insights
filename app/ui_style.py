"""Visual styling for the Streamlit app: light, soft pastel, calm analytics-tool feel."""

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');
:root {
  --mist: #F4F8FB; --powder: #E3EDF5; --powder-deep: #CFE0EE; --sage: #5F9A8A; --sage-soft: #DCEBE6;
  --butter: #FBF1D3; --blush: #F8E4E0; --lilac: #E9E5F4; --ink: #263544; --ink-soft: #5C6B7A; --line: #D8E3EC;
}
html, body, [class*="css"], .stApp { font-family: 'Plus Jakarta Sans', 'Segoe UI', system-ui, sans-serif; color: var(--ink); }
.stApp { background: var(--mist); }
header[data-testid="stHeader"] { background: transparent; }
.block-container { max-width: 880px; padding-top: 2.2rem; padding-bottom: 6rem; }

/* sidebar */
[data-testid="stSidebar"] { background: var(--powder); border-right: 1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.6rem; }
.brand { font-weight: 700; font-size: 1.12rem; line-height: 1.25; color: var(--ink); margin-bottom: .15rem; }
.brand-sub { font-size: .82rem; color: var(--ink-soft); margin-bottom: 1.1rem; }
[data-testid="stSidebar"] .stButton > button {
  width: 100%; justify-content: flex-start; text-align: left; border-radius: 10px; overflow: hidden; border: 1px solid transparent;
  background: transparent; color: var(--ink); font-weight: 500; padding: .45rem .7rem;
}
[data-testid="stSidebar"] .stButton > button:hover { background: rgba(255,255,255,.7); border-color: var(--powder-deep); }
[data-testid="stSidebar"] .stButton > button[kind="primary"] {
  background: var(--sage); color: white; justify-content: center; font-weight: 600;
}
[data-testid="stSidebar"] .stButton > button[kind="primary"]:hover { background: #4E8879; }
.side-note { font-size: .78rem; color: var(--ink-soft); line-height: 1.5; margin-top: 1.2rem; }
.side-title { font-size: .86rem; font-weight: 600; color: var(--ink-soft); margin: 1.2rem 0 .35rem; }

/* hero */
.hero { padding: .2rem 0 1rem; }
.hero h1 { font-size: 1.95rem; font-weight: 700; margin: 0 0 .35rem; letter-spacing: -.01em; }
.hero p { color: var(--ink-soft); font-size: 1rem; margin: 0 0 .9rem; max-width: 40rem; line-height: 1.55; }
.pill { display: inline-block; padding: .22rem .7rem; border-radius: 999px; font-size: .78rem; font-weight: 500;
  margin: 0 .4rem .4rem 0; border: 1px solid var(--line); background: white; color: var(--ink-soft); }
.pill.sage { background: var(--sage-soft); border-color: #C5DED6; color: #3F7566; }
.pill.blue { background: var(--powder); border-color: var(--powder-deep); color: #3C6280; }

[data-testid="stButton"] { width: 100% !important; }
[data-testid="stButton"] > button { width: 100% !important; white-space: normal; }
[data-testid="stBottom"], [data-testid="stBottom"] > div { background: var(--mist) !important; }
/* example prompts */
.main .stButton > button {
  width: 100%; border-radius: 14px; border: 1px solid var(--line); background: white; color: var(--ink);
  text-align: left; padding: .8rem 1rem; font-weight: 500; min-height: 3.4rem; line-height: 1.35;
}
.main .stButton > button:hover { border-color: var(--sage); background: #FBFDFC; color: var(--ink); }

/* chat */
[data-testid="stChatMessage"] { background: transparent; padding: .35rem 0; }
[data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { font-size: .98rem; line-height: 1.6; }
.bubble-user { background: var(--powder); border-radius: 16px 16px 4px 16px; padding: .7rem 1rem; display: inline-block; }
.answer-card { background: white; border: 1px solid var(--line); border-radius: 16px; padding: 1rem 1.2rem;
  box-shadow: 0 1px 2px rgba(38,53,68,.04); }
.answer-card.clarify { background: var(--butter); border-color: #F0E0AE; }
.answer-card.refused { background: var(--blush); border-color: #F0CFC9; }
.answer-card.failed, .answer-card.error { background: var(--lilac); border-color: #D7D0EA; }
.card-tag { font-size: .8rem; font-weight: 600; color: var(--ink-soft); margin-bottom: .3rem; }
.meta { font-size: .78rem; color: var(--ink-soft); margin-top: .5rem; }
.warn { font-size: .78rem; color: #8A6D1F; background: var(--butter); border-radius: 8px; padding: .3rem .6rem; margin-top: .5rem; display: inline-block; }

/* step tracker */
.steps { display: flex; gap: .5rem; flex-wrap: wrap; margin: .3rem 0 .2rem; }
.step { display: flex; align-items: center; gap: .45rem; font-size: .84rem; color: var(--ink-soft);
  padding: .3rem .75rem; border-radius: 999px; background: white; border: 1px solid var(--line); }
.step .dot { width: .55rem; height: .55rem; border-radius: 50%; background: var(--powder-deep); }
.step.done { color: #3F7566; border-color: #C5DED6; background: var(--sage-soft); }
.step.done .dot { background: var(--sage); }
.step.active { color: var(--ink); border-color: var(--sage); font-weight: 600; }
.step.active .dot { background: var(--sage); animation: pulse 1.2s ease-in-out infinite; }
@keyframes pulse { 0%,100% { transform: scale(1); opacity: 1; } 50% { transform: scale(1.5); opacity: .45; } }
@media (prefers-reduced-motion: reduce) { .step.active .dot { animation: none; } }

/* expanders and code */
[data-testid="stExpander"] { background: white; border: 1px solid var(--line); border-radius: 12px; }
[data-testid="stExpander"] summary { font-weight: 500; color: var(--ink-soft); }
[data-testid="stChatInput"] { border-radius: 16px; border: 1px solid var(--powder-deep); background: white; }
[data-testid="stChatInput"]:focus-within { border-color: var(--sage); }
.setup-card { background: white; border: 1px solid var(--line); border-radius: 16px; padding: 1.3rem 1.5rem; }
.setup-card code { background: var(--powder); padding: .1rem .4rem; border-radius: 6px; }
</style>
"""

STEPS = ["Understanding", "Querying", "Checking", "Answering"]
_ALIAS = {"Revising": "Querying", "Analysing": "Querying"}


def stepper_html(seen: list[str], finished: bool = False) -> str:
    current = None
    for s in seen:
        current = _ALIAS.get(s, s)
    idx = STEPS.index(current) if current in STEPS else -1
    parts = []
    for i, name in enumerate(STEPS):
        cls = "done" if (finished or i < idx) else ("active" if i == idx else "")
        label = "Revising the query" if (name == "Querying" and seen and seen[-1] == "Revising" and not finished) else name
        parts.append(f'<div class="step {cls}"><span class="dot"></span>{label}</div>')
    return '<div class="steps">' + "".join(parts) + "</div>"
