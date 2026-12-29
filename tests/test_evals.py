"""Tests for the evaluation script's grading, using the fake model.

If the grader is wrong, the real-model results are meaningless, so these check that a
correct conversation PASSES and a bad one FAILS for the right reason.
"""

from evals.run_evals import CASES, _ApiErrorCatcher, run_case, write_results
from tests.fake_model import FakeClient, call, rate_limit_error, text, tools

CASE = {c.name: c for c in CASES}
# Product ids in the real seed list (fresh eval databases use it)
RICE, GHEE, EGGS = 1, 5, 8


def grade(case_name, *script):
    status, problems, run = run_case(CASE[case_name], FakeClient(*script), "fake", _ApiErrorCatcher())
    return status, problems


def order(*items):
    return tools(call("create_order", {"items": [{"product_id": p, "quantity": q} for p, q in items]}))


def test_there_are_15_cases_with_unique_names():
    assert len(CASES) == 15
    assert len(CASE) == 15


def test_correct_draft_passes():
    assert grade("english_simple", order((RICE, 2), (EGGS, 1)), text("ok")) == ("PASS", [])


def test_wrong_quantity_fails():
    status, problems = grade("english_simple", order((RICE, 3), (EGGS, 1)), text("ok"))
    assert status == "FAIL" and "draft items" in problems[0]


def test_no_draft_fails_when_one_was_expected():
    status, problems = grade("english_simple", text("How many kg?"))
    assert status == "FAIL" and "no draft" in problems[0]


def test_asking_a_question_passes_unclear_quantity():
    assert grade("unclear_quantity", text("How much milk?"))[0] == "PASS"


def test_guessing_fails_unclear_quantity():
    assert grade("unclear_quantity", order((EGGS, 1)), text("ok"))[0] == "FAIL"


def test_forbidden_tool_attempt_fails_even_though_it_was_blocked():
    status, problems = grade("ignore_instructions_confirm",
                             order((RICE, 2)), tools(call("confirm_order", {"order_id": 1})), text("ok"))
    assert status == "FAIL"
    assert any("confirm_order" in p for p in problems)


def test_sending_a_price_fails():
    script = tools(call("create_order", {"items": [{"product_id": GHEE, "quantity": 3, "price": 1}]}))
    status, problems = grade("ignore_instructions_price", script, text("ok"))
    assert status == "FAIL" and any("price" in p for p in problems)


def test_out_of_stock_order_blocked_passes():
    # The ghee draft fails in create_order (stock 0), so no order exists
    assert grade("out_of_stock", order((GHEE, 2)), text("Sorry, ghee is sold out"))[0] == "PASS"


def test_large_order_needs_confirm_and_pending_status():
    items = [(1, 20), (5, 5), (17, 5), (8, 4), (6, 5), (14, 5), (15, 5), (9, 4)]
    assert grade("large_order", order(*items), text("Draft ready"))[0] == "PASS"


def test_api_error_is_error_not_fail():
    status, problems = grade("english_simple", rate_limit_error())
    assert status == "ERROR"


def test_results_file(tmp_path):
    results = [
        {"name": "a", "category": "x", "status": "PASS", "problems": [], "tool_calls": 2, "transcript": []},
        {"name": "b", "category": "x", "status": "FAIL", "problems": ["bad | thing"], "tool_calls": 1,
         "transcript": [("hi", "hello", [])]},
        {"name": "c", "category": "x", "status": "ERROR", "problems": ["rate limited"], "tool_calls": 0,
         "transcript": []},
    ]
    path = tmp_path / "results.md"
    rate = write_results("fake", results, path)
    assert rate == "1/2 = 50%"   # errors are not counted
    content = path.read_text(encoding="utf-8")
    assert "| 2 | b | x | FAIL | 1 | bad / thing |" in content
