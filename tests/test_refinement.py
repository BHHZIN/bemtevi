import json

from bemtevi.core.refinement import RefinementBudget, VisualReceipt, refinement_prompt


def metrics(score, passed=False, digest="original"):
    return {"similarity": score, "passed": passed, "reference_digest": digest}


def test_refinement_requires_authoritative_success_and_same_reference():
    budget = RefinementBudget()
    assert budget.next(metrics(0.25), elapsed=5, safe=True) == "continue"
    assert budget.next(metrics(0.83, True, "changed"), elapsed=10, safe=True) == "reference_changed"
    assert budget.next(metrics(0.81, True), elapsed=15, safe=True) == "passed"


def test_refinement_stops_on_unsafe_stall_and_limits():
    assert RefinementBudget().next(metrics(0.05), elapsed=5, safe=False) == "unverified"
    assert RefinementBudget().next({}, elapsed=5, safe=True) == "unverified"
    budget = RefinementBudget()
    assert budget.next(metrics(0.2), elapsed=5, safe=True) == "continue"
    assert budget.next(metrics(0.201), elapsed=5, safe=True) == "continue"
    assert budget.next(metrics(0.202), elapsed=5, safe=True) == "stalled"
    assert RefinementBudget(max_attempts=1).next(metrics(0.2), elapsed=5, safe=True) == "budget_exhausted"
    assert RefinementBudget(max_seconds=3).next(metrics(0.2), elapsed=4, safe=True) == "budget_exhausted"


def test_material_detail_progress_can_continue_without_claiming_completion():
    budget = RefinementBudget(max_attempts=6)
    def detail(edge, color):
        return {**metrics(0.37), "edge_coverage": edge, "foreground_color_match": color}

    assert budget.next(detail(0.20, 0.5), elapsed=5, safe=True) == "continue"
    assert budget.next(detail(0.20, 0.5), elapsed=10, safe=True) == "continue"
    assert budget.stagnant == 1
    assert budget.next(detail(0.30, 0.5), elapsed=15, safe=True) == "continue"
    assert budget.stagnant == 0
    assert budget.next(detail(0.40, 0.2), elapsed=20, safe=True) == "continue"
    assert budget.stagnant == 1
    assert budget.next(detail(0.50, 0.2), elapsed=25, safe=True) == "stalled"


def test_refinement_rejects_invalid_elapsed_time():
    for elapsed in (float("nan"), float("inf"), True, -1):
        assert RefinementBudget().next(metrics(0.2), elapsed=elapsed, safe=True) == "unverified"


def test_continuation_retains_goal_without_replaying_actions():
    prompt = refinement_prompt("draw an owl")
    assert "draw an owl" in prompt
    assert "Do not replay uncertain or denied actions" in prompt


def test_receipt_accepts_only_gate_proof_without_other_failures():
    receipt = VisualReceipt()
    proof = "VISUAL COMPARISON: " + json.dumps(metrics(0.3))
    receipt.record({"content": [{"type": "text", "text": "- DENIED: VISUAL VERIFICATION PENDING\n" + proof}]})
    assert receipt.safe and receipt.metrics["similarity"] == 0.3
    receipt.record({"content": [{"type": "text", "text": "- DENIED: Operator intervened\n" + proof}]})
    assert not receipt.safe
    receipt.record({"content": [{"type": "text", "text": "No gate proof"}]})
    assert not receipt.safe and not receipt.metrics
