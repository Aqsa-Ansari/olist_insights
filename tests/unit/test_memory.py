import pandas as pd

from app import config, memory
from app.charts import build_figure
from app.pipeline import Result, has_state, run_question
from tests.helpers import scripted_llm as sl


def test_chat_roundtrip():
    cid = memory.new_chat()
    memory.add_message(cid, "user", "hello")
    df = pd.DataFrame({"a": ["x", "y"], "n": [1.5, 2]})
    r = Result(status="answered", answer="ok", sql="SELECT 1", df=df, figure=build_figure(df, "bar", "a", "n"), trace=["t"])
    memory.add_message(cid, "assistant", "ok", memory.result_to_payload(r))
    msgs = memory.get_messages(cid)
    assert msgs[1]["sql"] == "SELECT 1" and msgs[1]["trace"] == ["t"]
    assert memory.payload_table(msgs[1]).equals(df)
    memory.rename_chat(cid, "My chat")
    assert memory.list_chats()[0]["title"] == "My chat"


def test_deleting_a_chat_also_deletes_its_flow_state():
    sl.script()
    cid = memory.new_chat()
    run_question("orders by status", chat_id=cid)
    assert has_state(cid)
    memory.delete_chat(cid)
    assert memory.list_chats() == [] and not has_state(cid)


def test_hosted_visitors_only_see_their_own_chats():
    memory.new_chat("mine", owner="a")
    memory.new_chat("theirs", owner="b")
    assert [c["title"] for c in memory.list_chats(owner="a")] == ["mine"]


def test_the_required_key_follows_the_model():
    assert config.api_key_name("gemini/gemini-3.5-flash-lite") == "GEMINI_API_KEY"
    assert config.api_key_name("gpt-4o-mini") == "OPENAI_API_KEY"
