"""The architecture itself: one crew, four agents, guardrails attached to tasks."""
from crewai.tasks.conditional_task import ConditionalTask

from app.agents import build_agents
from app.crew import build_crew
from app.state import AnalyticsState, RunContext


def make(include_router=True):
    ctx = RunContext(lambda: AnalyticsState())
    agents = build_agents(ctx)
    return build_crew(ctx, agents, include_router=include_router), agents


def test_one_crew_with_four_agents_and_guarded_tasks():
    crew, _ = make()
    assert [a.role for a in crew.agents] == ["Router", "Senior Data Analyst", "Result Validator", "Presenter"]
    assert [t.name for t in crew.tasks] == ["route", "analyse", "validate", "present"]
    assert all(callable(t.guardrail) for t in crew.tasks)
    assert all(isinstance(t, ConditionalTask) for t in crew.tasks[1:])


def test_revision_reuses_the_same_agents_without_routing_again():
    crew, agents = make(include_router=False)
    assert [t.name for t in crew.tasks] == ["analyse", "validate", "present"]
    assert len(crew.agents) == 4 and crew.agents[1] is agents["Senior Data Analyst"]
