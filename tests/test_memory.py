import pandas as pd

from app import memory
from app.pipeline import Result
from app.charts import build_figure


def test_chat_roundtrip_and_delete():
    cid = memory.new_chat()
    memory.add_message(cid, "user", "hello")
    df = pd.DataFrame({"a": ["x", "y"], "n": [1.5, 2]})
    r = Result(status="answered", answer="ok", sql="SELECT 1", df=df, figure=build_figure(df, "bar", "a", "n", "T"))
    memory.add_message(cid, "assistant", "ok", memory.result_to_payload(r))
    msgs = memory.get_messages(cid)
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["sql"] == "SELECT 1"
    assert memory.payload_table(msgs[1]).equals(df)
    assert "data" in msgs[1]["figure"]
    memory.rename_chat(cid, "My chat")
    assert memory.list_chats()[0]["title"] == "My chat"
    memory.delete_chat(cid)
    assert memory.list_chats() == [] and memory.get_messages(cid) == []
