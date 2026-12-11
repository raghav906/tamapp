import json
import math

import pytest

from tam import ai
from tam.model import (FormulaError, calculate, list_templates, load_template, safe_eval, scenario_range,
                       series_annual, series_value, summary)


@pytest.fixture
def jan():
    return load_template("janitorial_us")


def test_all_templates_valid():
    assert {t["id"] for t in list_templates()} >= {"janitorial_us", "landscaping_us"}


def test_ppi_annual_means(jan):
    ann = series_annual(jan["series"]["ppi"])
    assert ann[2022]["value"] == pytest.approx(158.68008, abs=1e-4)
    assert ann[2025]["value"] == pytest.approx(175.83242, abs=1e-4)
    assert ann[2026]["months"] == 10


def test_top_down_hand_calc(jan):
    r = calculate(jan, base_year=2025)["top_down"]
    ppi = series_annual(jan["series"]["ppi"])
    expected = 72795 * 0.65 * (ppi[2025]["value"] / ppi[2022]["value"]) * 1.02 ** 3 / 1000
    assert r.value == pytest.approx(expected, rel=1e-12)
    assert r.value == pytest.approx(55.64, abs=0.01)


def test_bottom_up_hand_calc(jan):
    r = calculate(jan, base_year=2025)["bottom_up"]
    ppi = series_annual(jan["series"]["ppi"])
    expected = 96423 * 1.0175 ** 7 * 0.115 * 12 * ppi[2025]["value"] / ppi[2011]["value"] * 0.6 * 0.5 / 1000
    assert r.value == pytest.approx(expected, rel=1e-12)


def test_override_changes_result_and_kind(jan):
    base = calculate(jan)["bottom_up"].value
    new = calculate(jan, {"outsourced_share": 0.6})["bottom_up"].value
    assert new == pytest.approx(base * 0.6 / 0.5)
    s = summary(jan, {"sas_revenue_2022": 70000}, mc_n=50)
    assert any("User override" in f["message"] for f in s["flags"])


def test_missing_year_interpolated_and_flagged(jan):
    v, flag = series_value(jan["series"]["ppi"], 2023)
    assert 158.68 < v < 166.9 and "interpolation" in flag


def test_range_brackets_base(jan):
    for m in ("top_down", "bottom_up"):
        r = scenario_range(jan, m)
        assert r["low"] < r["base"] < r["high"]


def test_monte_carlo_reproducible(jan):
    a = summary(jan, mc_n=300)["methods"]["top_down"]["mc"]
    b = summary(jan, mc_n=300)["methods"]["top_down"]["mc"]
    assert a["p50"] == b["p50"] and a["p10"] < a["p50"] < a["p90"]


def test_missing_data_flagged():
    s = summary(load_template("landscaping_us"))
    assert s["methods"]["top_down"]["result"].value is None
    assert any(f["level"] == "high" and "MISSING" in f["message"] for f in s["flags"])


def test_formula_whitelist():
    with pytest.raises(FormulaError):
        safe_eval("__import__('os').system('echo hi')", {})
    assert safe_eval("max(a, 2) ** 2", {"a": 3}) == 9


# ---------------- AI guardrails ----------------
SRC = ("The Census Bureau reports that janitorial firms earned $72.8 billion in 2022. "
       "Commercial cleaning services account for nearly two-thirds of janitorial companies' revenue.")


class FakeLLM(ai.Provider):
    def __init__(self, reply):
        super().__init__("ollama", "fake")
        self.reply = reply

    def complete(self, prompt, system=""):
        return self.reply


def test_extraction_verified_and_converted(jan):
    reply = json.dumps([{"input_id": "sas_revenue_2022", "number_as_written": "$72.8", "unit_as_written": "billion",
                         "quote": "janitorial firms earned $72.8 billion in 2022", "confidence": "high"}])
    c = ai.extract_candidates(SRC, jan["inputs"], FakeLLM(reply))[0]
    assert c["verified"] and c["value"] == pytest.approx(72800)


def test_hallucinated_quote_rejected(jan):
    reply = json.dumps([{"input_id": "outsourced_share", "number_as_written": "55%", "unit_as_written": "%",
                         "quote": "55% of buildings outsource cleaning", "confidence": "high"}])
    c = ai.extract_candidates(SRC, jan["inputs"], FakeLLM(reply))[0]
    assert not c["verified"] and "quote not found verbatim in source" in c["rejection_reasons"]


def test_rules_parse_question():
    p = ai.interpret_question("What is the annual TAM for outsourced office cleaning in the USA in 2024?",
                              list_templates(), ai.Provider("offline"))
    assert p["template_id"] == "janitorial_us" and p["base_year"] == 2024 and p["geography"] == "United States"


def test_explanation_number_check(jan):
    s = summary(jan, mc_n=100)
    bad = ai.explain(jan, s, FakeLLM("The market is worth 55.6 USD billion, or maybe 91.3 billion."))
    assert "91.3 billion" in " ".join(bad["unverified_numbers"]) and not any("55.6" in x for x in bad["unverified_numbers"])


def test_scaffold_has_no_numbers():
    t, how = ai.scaffold_template({"service_category": "pest control", "geography": "India", "base_year": 2025},
                                  ai.Provider("offline"))
    assert all(i["value"] is None and i["kind"] == "missing" for i in t["inputs"])
    s = summary(t)
    assert all(e["result"].value is None for e in s["methods"].values())


def test_offline_extraction_maps_units(jan):
    src = ("The Census Bureau reports that janitorial firms earned $72.8 billion in 2022 in janitorial services revenue.\n"
           "Commercial cleaning services account for 64% of janitorial revenue. "
           "Total commercial building floorspace was 96.4 billion square feet in 2018.")
    got = {c["input_id"]: c["value"] for c in ai.extract_candidates(src, jan["inputs"], ai.Provider("offline")) if c["verified"]}
    assert got == {"sas_revenue_2022": pytest.approx(72800), "nonresidential_share": pytest.approx(0.64),
                   "floorspace_2018": pytest.approx(96400)}


# ---------------- additional sectors ----------------
def test_security_hand_calc():
    t = load_template("security_guards_us")
    r = calculate(t, base_year=2025)
    ppi = series_annual(t["series"]["ppi"])
    a = 32222 * ppi[2025]["value"] / ppi[2022]["value"] / 1000
    b = 735430 * 18.64 * 1800 / 0.60 * ppi[2025]["value"] / ppi[2023]["value"] / 1e9
    assert r["top_down"].value == pytest.approx(a, rel=1e-12)
    assert r["bottom_up"].value == pytest.approx(b, rel=1e-12)


def test_staffing_canada_hand_calc_and_fx():
    t = load_template("staffing_canada")
    s = summary(t, base_year=2025, mc_n=50)
    a = 24300 * 0.909 * (1 - 0.013) / 1000
    emp = 26400 / 0.124 - 26400
    b = emp * 28.28 * 1742 * 1.12 / 1e6 / (0.537 * 23200 / 24300) * 0.909 * (1 - 0.013) / 1000
    assert s["methods"]["top_down"]["result"].value == pytest.approx(a, rel=1e-12)
    assert s["methods"]["bottom_up"]["result"].value == pytest.approx(b, rel=1e-12)
    assert s["methods"]["top_down"]["usd"] == pytest.approx(a / 1.3973, rel=1e-12)
    s26 = summary(t, base_year=2026, mc_n=50)
    assert s26["fx"]["rate"] == 1.3973 and any("[FX]" in f["message"] for f in s26["flags"])


@pytest.mark.parametrize("q,tid", [
    ("What is the TAM for temporary staffing in Canada in 2025?", "staffing_canada"),
    ("US contract security guard services market 2024", "security_guards_us"),
    ("annual TAM for outsourced office cleaning in the USA", "janitorial_us"),
])
def test_question_routing(q, tid):
    assert ai.interpret_question(q, list_templates(), ai.Provider("offline"))["template_id"] == tid


def test_every_sourced_input_has_url_and_date():
    for t in list_templates():
        tpl = load_template(t["id"])
        for i in tpl["inputs"]:
            if i["kind"] in ("sourced", "derived", "estimate"):
                assert i["source"]["url"].startswith("https://") and i["source"].get("accessed"), (t["id"], i["id"])
