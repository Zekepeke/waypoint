"""The eval harness itself: scoring rules, and a full run against a scripted model (no network)."""

import asyncio

from trip_assistant.evals import run_evals
from trip_assistant.evals.cases import CASES, Case
from trip_assistant.evals.scoring import score
from trip_assistant.llm.fake import ScriptedLLMClient, reply, tool_calls


def test_cases_have_unique_names_and_something_to_check() -> None:
    assert len({c.name for c in CASES}) == len(CASES)
    assert all(c.expect or c.forbid for c in CASES)


def test_scoring_needs_every_fact_and_no_forbidden_one() -> None:
    case = Case("x", "q", expect=("Rodin", ("10:00", "10 am")), forbid=("1889",))
    assert score(case, "First is [[place:p_rodin|Musée Rodin]] at 10 am.", {"p_rodin"}).passed
    missing = score(case, "First is the Louvre at 10:00.", set())
    assert not missing.passed and missing.missing == ["Rodin"]
    assert score(case, "Rodin at 10:00, built in 1889.", set()).forbidden == ["1889"]
    assert score(case, "[[place:fake|Rodin]] at 10:00", {"p_rodin"}).bad_links == ["fake"]


def test_typography_doesnt_fail_a_right_answer() -> None:
    case = Case("x", "q", expect=(("no day 5",), ("isn't",)))
    assert score(case, "There is no Day\u202f5 \u2014 it isn\u2019t part of the trip.", set()).passed


def test_a_run_against_a_scripted_model() -> None:
    case = next(c for c in CASES if c.name == "first stop day 3")
    llm = ScriptedLLMClient([tool_calls(("get_day", '{"day": 3}')),
                             reply("Your first stop on day 3 is [[place:p_rodin|Musée Rodin]] at 10:00.")])
    [result] = asyncio.run(run_evals.run([case], llm))
    assert result.passed and result.tools == ["get_day"]
    assert run_evals.summary([result])["pass_rate"] == 1.0
