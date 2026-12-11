"""Deterministic TAM calculation engine.

All arithmetic happens here, in plain Python, from formulas stored in a YAML
template. The AI layer never produces a TAM number: it only proposes inputs
(with a verbatim quote that is checked against the source text) and explains
results that this module has already computed.
"""
from __future__ import annotations

import ast
import copy
import math
import operator
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

KIND_LABELS = {
    "sourced": "Sourced fact",
    "derived": "Derived from sourced data",
    "estimate": "Estimate (secondary source / proxy)",
    "assumption": "Assumption",
    "missing": "Missing data",
    "override": "User override",
}

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_FUNCS = {"min": min, "max": max, "abs": abs, "sqrt": math.sqrt}


# --------------------------------------------------------------------------
# Safe formula evaluation
# --------------------------------------------------------------------------
class FormulaError(ValueError):
    pass


def formula_names(expr: str) -> set[str]:
    """Variable names a formula depends on (excluding function names)."""
    tree = ast.parse(expr, mode="eval")
    funcs = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return names - funcs


def safe_eval(expr: str, ctx: dict[str, float], series_lookup=None) -> float:
    """Evaluate an arithmetic formula with a strict whitelist.

    Supports + - * / **, parentheses, numbers, variables from ctx,
    min/max/abs/sqrt, and idx(series_id, year) for index series lookups.
    """
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Syntax error in formula '{expr}': {e}") from e

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id not in ctx:
                raise FormulaError(f"Unknown variable '{n.id}' in formula: {expr}")
            v = ctx[n.id]
            if v is None:
                raise MissingInput(n.id)
            return float(v)
        if isinstance(n, ast.BinOp) and type(n.op) in _BINOPS:
            return _BINOPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            if n.func.id == "idx":
                if series_lookup is None or len(n.args) != 2 or not isinstance(n.args[0], ast.Name):
                    raise FormulaError(f"idx() must be called as idx(series_id, year) in: {expr}")
                return series_lookup(n.args[0].id, int(round(ev(n.args[1]))))
            if n.func.id in _FUNCS:
                return float(_FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise FormulaError(f"Disallowed element '{type(n).__name__}' in formula: {expr}")

    return ev(tree)


class MissingInput(Exception):
    def __init__(self, name):
        super().__init__(name)
        self.name = name


# --------------------------------------------------------------------------
# Template handling
# --------------------------------------------------------------------------
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


def load_template(path_or_id: str | Path) -> dict:
    p = Path(path_or_id)
    if not p.exists():
        p = TEMPLATE_DIR / f"{path_or_id}.yaml"
    with open(p, encoding="utf-8") as f:
        t = yaml.safe_load(f)
    validate_template(t)
    return t


def list_templates() -> list[dict]:
    out = []
    for p in sorted(TEMPLATE_DIR.glob("*.yaml")):
        if p.name.startswith("_"):
            continue
        try:
            t = load_template(p)
            out.append({"id": t["id"], "name": t["name"], "path": str(p), "keywords": t.get("keywords", []),
                        "geography": t.get("geography"), "segment": t.get("segment")})
        except Exception as e:  # pragma: no cover - surfaced in UI
            out.append({"id": p.stem, "name": f"{p.stem} (invalid: {e})", "path": str(p), "keywords": []})
    return out


def validate_template(t: dict) -> None:
    for key in ("id", "name", "currency", "base_year", "inputs", "methods"):
        if key not in t:
            raise ValueError(f"Template missing required key '{key}'")
    ids = {i["id"] for i in t["inputs"]}
    if len(ids) != len(t["inputs"]):
        raise ValueError("Duplicate input ids in template")
    for inp in t["inputs"]:
        if inp.get("kind", "assumption") not in KIND_LABELS:
            raise ValueError(f"Input {inp['id']}: unknown kind {inp.get('kind')}")
        if inp.get("kind") in ("sourced", "derived", "estimate") and not (inp.get("source") or {}).get("url"):
            raise ValueError(f"Input {inp['id']} is '{inp['kind']}' but has no source url")
    series = set((t.get("series") or {}).keys())
    if t.get("fx_series") and t["fx_series"] not in series:
        raise ValueError(f"fx_series '{t['fx_series']}' is not a defined series")
    for m in t["methods"]:
        known = ids | series | {"base_year"}
        for s in m["steps"]:
            missing = formula_names(s["formula"]) - known
            if missing:
                raise ValueError(f"Method {m['id']} step {s['id']}: unknown names {missing}")
            known.add(s["id"])
        if m["output"] not in known:
            raise ValueError(f"Method {m['id']}: output step '{m['output']}' not defined")


# --------------------------------------------------------------------------
# Index series (e.g. producer price index) with transparent gap handling
# --------------------------------------------------------------------------
def series_annual(series: dict) -> dict[int, dict]:
    """Annual values from monthly data (mean) or explicit annual values."""
    out = {}
    for y, vals in (series.get("monthly") or {}).items():
        vals = [float(v) for v in vals]
        out[int(y)] = {"value": sum(vals) / len(vals), "months": len(vals), "how": f"mean of {len(vals)} monthly values"}
    for y, v in (series.get("annual") or {}).items():
        out[int(y)] = {"value": float(v), "months": 12, "how": "published annual value"}
    return out


def series_value(series: dict, year: int) -> tuple[float, str | None]:
    """Return (value, flag). Flag is None when the year is fully observed."""
    ann = series_annual(series)
    if year in ann:
        a = ann[year]
        if a["months"] < 12:
            return a["value"], f"{series['label']}: {year} is a partial year ({a['months']} months averaged)."
        return a["value"], None
    years = sorted(ann)
    lo = [y for y in years if y < year]
    hi = [y for y in years if y > year]
    if lo and hi:
        y0, y1 = lo[-1], hi[0]
        v0, v1 = ann[y0]["value"], ann[y1]["value"]
        v = v0 * (v1 / v0) ** ((year - y0) / (y1 - y0))
        return v, f"{series['label']}: no data for {year}; geometric interpolation between {y0} and {y1} (estimate)."
    if lo:
        y0 = lo[-1]
        y_prev = lo[-2] if len(lo) > 1 else None
        v0 = ann[y0]["value"]
        if series.get("extrapolate") == "flat":
            return v0, f"{series['label']}: {year} is beyond the data; held flat at the {y0} value (assumption)."
        g = (v0 / ann[y_prev]["value"]) ** (1 / (y0 - y_prev)) - 1 if y_prev else 0.0
        v = v0 * (1 + g) ** (year - y0)
        return v, f"{series['label']}: {year} is beyond the data; extrapolated from {y0} at {g:.1%}/yr (assumption)."
    raise ValueError(f"Series {series['label']} has no data at or before {year}")


# --------------------------------------------------------------------------
# Calculation
# --------------------------------------------------------------------------
@dataclass
class MethodResult:
    id: str
    name: str
    approach: str
    value: float | None
    unit: str
    steps: list[dict] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    used_inputs: list[str] = field(default_factory=list)


def effective_inputs(template: dict, overrides: dict[str, float] | None = None) -> dict[str, dict]:
    """Input records after applying user overrides (kind becomes 'override' for sourced facts)."""
    overrides = overrides or {}
    out = {}
    for inp in template["inputs"]:
        rec = copy.deepcopy(inp)
        rec.setdefault("kind", "assumption")
        rec["original_value"] = inp.get("value")
        if inp["id"] in overrides and overrides[inp["id"]] is not None:
            new = float(overrides[inp["id"]])
            if inp.get("value") is None or abs(new - float(inp["value"])) > 1e-12:
                rec["value"] = new
                if rec["kind"] in ("sourced", "derived", "missing"):
                    rec["kind_before_override"] = rec["kind"]
                    rec["kind"] = "override"
                rec["overridden"] = True
        out[inp["id"]] = rec
    return out


def _fmt(v: float) -> str:
    if v is None:
        return "?"
    a = abs(v)
    if float(v).is_integer() and 1900 <= a <= 2100:
        return str(int(v))  # years
    if a >= 1000:
        return f"{v:,.0f}"
    if a >= 1:
        return f"{v:,.4g}"
    return f"{v:.4g}"


def run_method(template: dict, method: dict, inputs: dict[str, dict], base_year: int) -> MethodResult:
    ctx: dict[str, Any] = {k: v.get("value") for k, v in inputs.items()}
    ctx["base_year"] = base_year
    series = template.get("series") or {}
    flags: list[str] = []

    def lookup(sid, year):
        if sid not in series:
            raise FormulaError(f"Unknown series '{sid}'")
        v, flag = series_value(series[sid], year)
        if flag and flag not in flags:
            flags.append(flag)
        return v

    res = MethodResult(method["id"], method["name"], method.get("approach", ""), None,
                       method.get("unit", template.get("output_unit", "")))
    used = set()
    for s in method["steps"]:
        names = formula_names(s["formula"])
        used |= names & set(inputs)
        subst = re.sub(r"\b([A-Za-z_]\w*)\b",
                       lambda m: _fmt(ctx[m.group(1)]) if m.group(1) in ctx and m.group(1) not in series
                       and not isinstance(ctx[m.group(1)], str) else m.group(1), s["formula"])
        try:
            val = safe_eval(s["formula"], ctx, lookup)
        except MissingInput as e:
            res.missing += [n for n in names if n in inputs and inputs[n].get("value") is None]
            val = None
        ctx[s["id"]] = val
        res.steps.append({"id": s["id"], "label": s.get("label", s["id"]), "formula": s["formula"],
                          "substituted": subst, "value": val, "unit": s.get("unit", ""), "note": s.get("note", "")})
    res.value = ctx.get(method["output"])
    res.used_inputs = sorted(used)
    res.missing = sorted(set(res.missing))
    res.flags = flags
    return res


def calculate(template: dict, overrides: dict | None = None, base_year: int | None = None) -> dict[str, MethodResult]:
    base_year = int(base_year or template["base_year"])
    inputs = effective_inputs(template, overrides)
    return {m["id"]: run_method(template, m, inputs, base_year) for m in template["methods"]}


# --------------------------------------------------------------------------
# Uncertainty: tornado, low/base/high, Monte Carlo
# --------------------------------------------------------------------------
def _has_range(inp: dict) -> bool:
    return inp.get("low") is not None and inp.get("high") is not None and inp.get("value") is not None


def tornado(template: dict, method_id: str, overrides: dict | None = None, base_year: int | None = None) -> list[dict]:
    overrides = dict(overrides or {})
    method = next(m for m in template["methods"] if m["id"] == method_id)
    base = calculate(template, overrides, base_year)[method_id].value
    inputs = effective_inputs(template, overrides)
    rows = []
    for iid in calculate(template, overrides, base_year)[method_id].used_inputs:
        inp = inputs[iid]
        if not _has_range(inp) or base is None:
            continue
        lo = run_method(template, method, effective_inputs(template, {**overrides, iid: inp["low"]}), int(base_year or template["base_year"])).value
        hi = run_method(template, method, effective_inputs(template, {**overrides, iid: inp["high"]}), int(base_year or template["base_year"])).value
        rows.append({"input": iid, "label": inp["label"], "kind": inp["kind"], "low_input": inp["low"],
                     "high_input": inp["high"], "tam_at_low": lo, "tam_at_high": hi,
                     "swing": abs(hi - lo), "base": base})
    rows.sort(key=lambda r: r["swing"], reverse=True)
    return rows


def scenario_range(template: dict, method_id: str, overrides: dict | None = None, base_year: int | None = None) -> dict:
    """Low/base/high where every ranged input is set to its TAM-minimising / maximising end."""
    overrides = dict(overrides or {})
    rows = tornado(template, method_id, overrides, base_year)
    lo_over, hi_over = dict(overrides), dict(overrides)
    for r in rows:
        if r["tam_at_low"] <= r["tam_at_high"]:
            lo_over[r["input"]], hi_over[r["input"]] = r["low_input"], r["high_input"]
        else:
            lo_over[r["input"]], hi_over[r["input"]] = r["high_input"], r["low_input"]
    return {
        "low": calculate(template, lo_over, base_year)[method_id].value,
        "base": calculate(template, overrides, base_year)[method_id].value,
        "high": calculate(template, hi_over, base_year)[method_id].value,
    }


def monte_carlo(template: dict, method_id: str, overrides: dict | None = None, base_year: int | None = None,
                n: int = 3000, seed: int = 42) -> dict:
    """Triangular(low, base, high) draws for every ranged input. Seeded => reproducible."""
    overrides = dict(overrides or {})
    rng = random.Random(seed)
    inputs = effective_inputs(template, overrides)
    method = next(m for m in template["methods"] if m["id"] == method_id)
    by = int(base_year or template["base_year"])
    used = run_method(template, method, inputs, by).used_inputs
    ranged = [i for i in used if _has_range(inputs[i])]
    vals = []
    for _ in range(n):
        draw = dict(overrides)
        for i in ranged:
            r = inputs[i]
            lo, md, hi = float(r["low"]), float(r["value"]), float(r["high"])
            lo, hi = min(lo, hi), max(lo, hi)
            md = min(max(md, lo), hi)
            draw[i] = rng.triangular(lo, hi, md) if hi > lo else md
        v = run_method(template, method, effective_inputs(template, draw), by).value
        if v is not None:
            vals.append(v)
    vals.sort()
    if not vals:
        return {"n": 0}

    def pct(p):
        return vals[min(len(vals) - 1, int(p * len(vals)))]

    return {"n": len(vals), "p10": pct(0.10), "p50": pct(0.50), "p90": pct(0.90),
            "mean": sum(vals) / len(vals), "samples": vals, "seed": seed, "ranged_inputs": ranged}


# --------------------------------------------------------------------------
# Data-quality flags
# --------------------------------------------------------------------------
def quality_flags(template: dict, results: dict[str, MethodResult], overrides: dict | None = None,
                  base_year: int | None = None) -> list[dict]:
    by = int(base_year or template["base_year"])
    inputs = effective_inputs(template, overrides)
    used_any = set().union(*[set(r.used_inputs) for r in results.values()]) if results else set()
    flags = []
    for iid, inp in inputs.items():
        if iid not in used_any:
            continue
        if inp.get("value") is None or inp["kind"] == "missing":
            flags.append({"level": "high", "input": iid,
                          "message": f"MISSING DATA – {inp['label']}: {(inp.get('gap') or 'no sourced value; placeholder only.').strip()}"})
        elif inp.get("gap"):
            flags.append({"level": "medium", "input": iid, "message": f"Data gap – {inp['label']}: {inp['gap'].strip()}"})
        if inp["kind"] == "override":
            flags.append({"level": "medium", "input": iid,
                          "message": f"User override – {inp['label']} changed from sourced value {_fmt(inp['original_value'])} to {_fmt(inp['value'])}."})
        dy = inp.get("data_year")
        if dy and by - int(dy) >= 4:
            flags.append({"level": "medium", "input": iid,
                          "message": f"Stale data – {inp['label']} is from {dy}, {by - int(dy)} years before base year {by}; it is rolled forward in the formula."})
        if inp["kind"] == "assumption" and not _has_range(inp):
            flags.append({"level": "medium", "input": iid, "message": f"Assumption without a range – {inp['label']}."})
    for r in results.values():
        for f in r.flags:
            flags.append({"level": "low", "input": None, "message": f"[{r.name}] {f}"})
        if r.missing:
            flags.append({"level": "high", "input": None,
                          "message": f"[{r.name}] cannot be computed – missing inputs: {', '.join(r.missing)}."})
    vals = [r.value for r in results.values() if r.value]
    if len(vals) >= 2:
        div = (max(vals) - min(vals)) / (sum(vals) / len(vals))
        lvl = "high" if div > 0.35 else "medium" if div > 0.15 else "low"
        flags.append({"level": lvl, "input": None,
                      "message": f"Method divergence: methods differ by {div:.0%} of their mean "
                                 f"({'good triangulation' if div <= 0.15 else 'review the weakest assumptions'})."})
    order = {"high": 0, "medium": 1, "low": 2}
    flags.sort(key=lambda f: order[f["level"]])
    return flags


def evidence_mix(template: dict, method_id: str, overrides=None, base_year=None) -> dict[str, float]:
    """Share of tornado swing attributable to each evidence kind – where the uncertainty comes from."""
    rows = tornado(template, method_id, overrides, base_year)
    total = sum(r["swing"] for r in rows) or 1.0
    mix: dict[str, float] = {}
    for r in rows:
        if r["swing"] > 0:
            mix[r["kind"]] = mix.get(r["kind"], 0) + r["swing"] / total
    return mix


def summary(template: dict, overrides=None, base_year=None, mc_n: int = 3000) -> dict:
    """Everything the UI / exporters need, computed once."""
    by = int(base_year or template["base_year"])
    results = calculate(template, overrides, by)
    out = {"template_id": template["id"], "base_year": by, "currency": template["currency"],
           "output_unit": template.get("output_unit", ""), "methods": {}, "flags": [],
           "primary_method": template.get("primary_method", template["methods"][0]["id"])}
    for mid, r in results.items():
        entry = {"result": r}
        if r.value is not None:
            entry["range"] = scenario_range(template, mid, overrides, by)
            entry["tornado"] = tornado(template, mid, overrides, by)
            entry["mc"] = monte_carlo(template, mid, overrides, by, n=mc_n)
            entry["evidence_mix"] = evidence_mix(template, mid, overrides, by)
        out["methods"][mid] = entry
    out["flags"] = quality_flags(template, results, overrides, by)
    fx_id = template.get("fx_series")
    if fx_id and template["currency"] != "USD":
        rate, flag = series_value(template["series"][fx_id], by)
        out["fx"] = {"rate": rate, "label": template["series"][fx_id]["label"], "flag": flag}
        if flag:
            out["flags"].append({"level": "low", "input": None, "message": f"[FX] {flag}"})
        for e in out["methods"].values():
            r = e["result"]
            e["usd"] = None if r.value is None else r.value / rate
    return out
