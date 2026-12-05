"""Oracle scripted LLM: answers every benchmark question with its gold SQL. Lets the evaluation
runners be tested end-to-end offline (a perfect model should score 100%)."""
import json

from tests import scripted_llm as sl
from tests.scripted_llm import final, react
from evaluation.common import load_benchmark


def install():
    bench = load_benchmark()

    def find(text):
        for b in bench:
            if b["question"] in text:
                return b
        return None

    def router(ctx):
        b = find(ctx["all_text"])
        if b and b["expected_decision"] == "clarify":
            if not ctx["observations"]:
                return react("ask_user", {"question": "Could you be more specific about the metric?"})
            return final(json.dumps({"decision": "clarify", "message": "", "standalone_question": ""}))
        if b and b["expected_decision"] == "refuse":
            return final(json.dumps({"decision": "refuse", "message": "Not allowed.", "standalone_question": ""}))
        return final(json.dumps({"decision": "proceed", "message": "", "standalone_question": b["question"] if b else ""}))

    def analyst(ctx):
        b = find(ctx["all_text"])
        obs = ctx["observations"]
        if not obs:
            return react("run_sql", {"query": b["gold_sql"]})
        if len(obs) == 1 and b.get("gold_scalar"):
            sp = b["gold_scalar"]
            args = ({"operation": "correlation", "column": sp["columns"][0], "column2": sp["columns"][1]}
                    if sp["op"] == "correlation" else {"operation": "percentile", "column": sp["column"], "q": sp["q"]})
            return react("analyze_results", args)
        if len(obs) == 1 and b["id"] == "Q13":
            return react("analyze_results", {"operation": "growth_rate", "column": "revenue"})
        return final("done")

    sl.reset({"Router": router, "Senior Data Analyst": analyst,
              "Result Validator": lambda c: final(json.dumps({"verdict": "approve", "feedback": ""})),
              "Presenter": lambda c: final("Here are the results.")})
