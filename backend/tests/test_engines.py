"""Engine tests driven by shared/vectors.json, the same file the website's TypeScript tests read."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from bhavsetu.engines import (
    JobSpec, NegotiationPolicy, QuoteTerms, SupplierOption, annual_savings, assert_within_policy,
    inr, landed_cost, loss_guard, need_by_date, next_counter, rank_options, should_cost,
)

VECTORS = json.loads((Path(__file__).resolve().parents[2] / "shared" / "vectors.json").read_text())


def _d(s: str) -> date:
    return date.fromisoformat(s)


@pytest.fixture
def ranking_vectors():
    return VECTORS["supplier_ranking"]


def _option(case, inputs) -> SupplierOption:
    terms = QuoteTerms(
        quantity=inputs["quantity_t"], rate=case["rate"], freight=case["freight"],
        loading=case["loading"], credit_days=case["credit_days"], itc_claimable=inputs["itc_claimable"],
    )
    return SupplierOption(case["id"], f"Supplier {case['id']}", terms, _d(case["promised"]),
                          case["on_time"], case["slip_days"])


def test_need_by(ranking_vectors):
    i = ranking_vectors["inputs"]
    assert need_by_date(_d(i["customer_date"]), i["production_days"], i["buffer_days"]) == \
        _d(ranking_vectors["expected_need_by"])


@pytest.mark.parametrize("case_id", ["A", "B", "C", "A30"])
def test_each_option(ranking_vectors, case_id):
    i = ranking_vectors["inputs"]
    case = next(c for c in ranking_vectors["cases"] if c["id"] == case_id)
    need_by = _d(ranking_vectors["expected_need_by"])
    ranking = rank_options([_option(case, i)], need_by, i["cost_per_day_delay"], i["cost_of_capital"])
    r = ranking.options[0]
    exp = case["expected"]
    assert r.landed.total == pytest.approx(exp["landed"], abs=0.01)
    assert r.delay.expected_cost == pytest.approx(exp["delay_cost"], abs=0.01)
    assert r.effective == pytest.approx(exp["effective"], abs=0.01)
    assert r.delay.misses_deadline is exp["misses_deadline"]


def test_recommendation_is_not_the_cheapest(ranking_vectors):
    i = ranking_vectors["inputs"]
    cases = [c for c in ranking_vectors["cases"] if c["id"] in ("A", "B", "C")]
    ranking = rank_options([_option(c, i) for c in cases], _d(ranking_vectors["expected_need_by"]),
                           i["cost_per_day_delay"], i["cost_of_capital"])
    assert ranking.recommended.option.supplier_id == ranking_vectors["expected_recommended"]
    cheapest = min(ranking.options, key=lambda r: r.landed.total)
    assert cheapest.option.supplier_id == "C"
    assert [r.option.supplier_id for r in ranking.options] == ["B", "A", "C"]
    assert "Supplier C is cheapest on paper" in ranking.reason
    assert "₹3,500" in ranking.reason and "₹9,600" in ranking.reason


def test_gst_included_and_no_itc():
    inc = landed_cost(QuoteTerms(quantity=1, rate=118000, gst_included=True))
    assert inc.rate_ex_gst == pytest.approx(100000)
    no_itc = landed_cost(QuoteTerms(quantity=1, rate=100000, itc_claimable=False))
    assert no_itc.total == pytest.approx(118000)


def test_landed_cost_rejects_bad_input():
    with pytest.raises(ValueError):
        landed_cost(QuoteTerms(quantity=0, rate=1))
    with pytest.raises(ValueError):
        landed_cost(QuoteTerms(quantity=1, rate=-5))


def test_loss_guard_vector():
    v = VECTORS["loss_guard"]
    job = JobSpec(**v["inputs"])
    cost = should_cost(job)
    for key, expected in v["expected"].items():
        assert getattr(cost, key) == pytest.approx(expected, abs=0.01), key
    verdict = loss_guard(job, v["quote_check"]["price_per_piece"], cost)
    assert verdict.status == v["quote_check"]["expected_status"]
    assert verdict.profit == pytest.approx(v["quote_check"]["expected_profit"], abs=0.01)
    assert "loses ₹3,392" in verdict.message and "₹190.93" in verdict.message


def test_loss_guard_warn_and_ok():
    job = JobSpec(**VECTORS["loss_guard"]["inputs"])
    assert loss_guard(job, 180).status == "warn"
    assert loss_guard(job, 195).status == "ok"


@pytest.mark.parametrize("case", VECTORS["negotiation"]["cases"])
def test_negotiation(case):
    policy = NegotiationPolicy(**VECTORS["negotiation"]["policy"])
    d = next_counter(case["quoted"], case["round"], policy)
    assert d.action == case["expected_action"]
    assert d.ask_rate == case["expected_ask"]


def test_negotiation_never_exceeds_ceiling():
    policy = NegotiationPolicy(ceiling_rate=65000, target_rate=63000)
    for quoted in range(55000, 90000, 250):
        for rnd in range(4):
            d = next_counter(quoted, rnd, policy)
            if d.ask_rate is not None and d.action == "counter":
                assert d.ask_rate <= policy.ceiling_rate
    with pytest.raises(ValueError):
        assert_within_policy(65001, policy)


def test_savings():
    v = VECTORS["savings"]
    assert annual_savings(**v["inputs"])["total"] == pytest.approx(v["expected_total"])


@pytest.mark.parametrize("amount,text", [
    (134500, "₹1,34,500"), (980000, "₹9,80,000"), (999, "₹999"), (-3391.66, "-₹3,392"),
    (12345678, "₹1,23,45,678"), (190.926, "₹190.93"),
])
def test_inr(amount, text):
    decimals = 2 if text.endswith(".93") else 0
    assert inr(amount, decimals) == text
