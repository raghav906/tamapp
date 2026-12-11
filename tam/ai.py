"""AI layer: interpretation, research extraction, explanation, template scaffolding.

Design rule: AI proposes, code verifies, the engine computes.
  * No AI output is ever used as a TAM number.
  * Extracted figures must come with a verbatim quote that is found in the
    pasted source text, and the number must appear inside that quote.
  * Narratives are checked: every number in an AI explanation must match a
    value the engine computed or an input, otherwise it is flagged.

Providers (all free / no paid keys required):
  * ollama   – local open-weights model via http://localhost:11434 (e.g. llama3.1, qwen2.5)
  * openai   – any OpenAI-compatible endpoint your organisation has approved
               (set TAM_LLM_BASE_URL, TAM_LLM_MODEL, optional TAM_LLM_API_KEY)
  * manual   – the app shows the exact prompt; paste it into an approved assistant
               (e.g. GitHub Copilot Chat in VS Code) and paste the JSON reply back
  * offline  – deterministic rules (keyword taxonomy + regex). Always available.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

import requests

# --------------------------------------------------------------------------
# Providers
# --------------------------------------------------------------------------


@dataclass
class Provider:
    name: str = "offline"
    model: str = ""

    def available(self) -> bool:
        return True

    def complete(self, prompt: str, system: str = "") -> str | None:
        return None

    @property
    def is_llm(self) -> bool:
        return self.name in ("ollama", "openai")


class OllamaProvider(Provider):
    def __init__(self, model: str | None = None, host: str | None = None):
        super().__init__("ollama", model or os.getenv("OLLAMA_MODEL", "llama3.1:8b"))
        self.host = host or os.getenv("OLLAMA_HOST", "http://localhost:11434")

    def available(self) -> bool:
        try:
            r = requests.get(f"{self.host}/api/tags", timeout=1.5)
            if r.ok:
                models = [m["name"] for m in r.json().get("models", [])]
                if models and self.model not in models:
                    self.model = models[0]
                return bool(models)
        except Exception:
            return False
        return False

    def complete(self, prompt: str, system: str = "") -> str | None:
        try:
            r = requests.post(f"{self.host}/api/generate", timeout=120, json={
                "model": self.model, "prompt": prompt, "system": system, "stream": False,
                "options": {"temperature": 0}})
            return r.json().get("response")
        except Exception:
            return None


class OpenAICompatProvider(Provider):
    def __init__(self):
        super().__init__("openai", os.getenv("TAM_LLM_MODEL", ""))
        self.base = os.getenv("TAM_LLM_BASE_URL", "").rstrip("/")
        self.key = os.getenv("TAM_LLM_API_KEY", "")

    def available(self) -> bool:
        return bool(self.base and self.model)

    def complete(self, prompt: str, system: str = "") -> str | None:
        try:
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
            r = requests.post(f"{self.base}/chat/completions", headers=headers, timeout=120, json={
                "model": self.model, "temperature": 0,
                "messages": ([{"role": "system", "content": system}] if system else []) +
                            [{"role": "user", "content": prompt}]})
            return r.json()["choices"][0]["message"]["content"]
        except Exception:
            return None


def get_provider(preference: str = "auto") -> Provider:
    if preference in ("auto", "ollama"):
        p = OllamaProvider()
        if p.available():
            return p
    if preference in ("auto", "openai"):
        p = OpenAICompatProvider()
        if p.available():
            return p
    if preference == "manual":
        return Provider("manual")
    return Provider("offline")


def _json_from(text: str | None):
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m.group(1) if m else text
    start = min([i for i in (body.find("{"), body.find("[")) if i >= 0], default=-1)
    if start < 0:
        return None
    for end in range(len(body), start, -1):
        try:
            return json.loads(body[start:end])
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------
# 1. Interpret a free-text question
# --------------------------------------------------------------------------
GEOS = {
    "United States": ["usa", "u.s.", "us", "united states", "america", "u.s.a."],
    "India": ["india"], "United Kingdom": ["uk", "united kingdom", "britain", "england"],
    "Canada": ["canada"], "Germany": ["germany"], "Australia": ["australia"], "France": ["france"],
    "Japan": ["japan"], "Singapore": ["singapore"], "UAE": ["uae", "united arab emirates", "dubai"],
    "European Union": ["eu", "europe", "european union"], "Global": ["global", "worldwide", "world"],
}
SEGMENTS = {
    "Commercial & institutional": ["commercial", "office", "business", "b2b", "enterprise", "institutional", "corporate"],
    "Residential / households": ["residential", "household", "home", "consumer", "b2c"],
    "SMB": ["smb", "small business", "small and medium", "sme"],
    "Government / public sector": ["government", "public sector", "municipal"],
    "Healthcare facilities": ["hospital", "healthcare", "clinic"],
}

PARSE_SYSTEM = ("You convert market-sizing questions into structured fields. Reply with JSON only. "
                "Never estimate market sizes or invent numbers.")


def parse_prompt(question: str, templates: list[dict]) -> str:
    cat = "\n".join(f"- {t['id']}: {t['name']}" for t in templates)
    return f"""Question: "{question}"

Extract these fields and reply with ONLY a JSON object:
{{"service_category": str, "geography": str, "customer_segment": str, "base_year": int or null,
  "naics_guess": str or null, "template_id": one of the ids below or null, "ambiguities": [str]}}

Available templates:
{cat}

Rules: do not give any market size. If the question is ambiguous, list it under "ambiguities"."""


def _rules_parse(question: str, templates: list[dict]) -> dict:
    q = " " + question.lower() + " "
    year = re.findall(r"\b(20[0-4]\d)\b", q)
    geo = next((g for g, keys in GEOS.items() if any(re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", q) for k in keys)), None)
    seg = next((s for s, keys in SEGMENTS.items() if any(k in q for k in keys)), None)
    m = re.search(r"(?:tam|market|addressable market)\s+(?:size\s+)?(?:for|of)\s+(.+?)(?:\s+in\s+|\s+for\s+|\?|$)", q)
    category = m.group(1).strip(" ?.") if m else None
    best, score = _match_template(q, templates)
    ambig = []
    if not geo:
        ambig.append("No geography found – defaulting to the template's geography.")
    if not year:
        ambig.append("No base year found – using the template default.")
    if not seg:
        ambig.append("No customer segment stated – using the template's segment definition.")
    return {"service_category": category, "geography": geo, "customer_segment": seg,
            "base_year": int(year[0]) if year else None, "naics_guess": None,
            "template_id": best, "match_score": score, "ambiguities": ambig, "method": "rules"}


def _match_template(q: str, templates: list[dict]):
    best, score = None, 0.0
    for t in templates:
        kws = [k.lower() for k in t.get("keywords", [])]
        hits = sum(1 for k in kws if k in q)
        geo_ok = not t.get("geography") or any(k in q for k in GEOS.get(t["geography"], [t["geography"].lower()]))
        s = hits + (0.5 if geo_ok and hits else 0)
        if s > score:
            best, score = t["id"], s
    return best, score


def interpret_question(question: str, templates: list[dict], provider: Provider, manual_reply: str | None = None) -> dict:
    rules = _rules_parse(question, templates)
    raw = manual_reply if provider.name == "manual" else provider.complete(parse_prompt(question, templates), PARSE_SYSTEM)
    data = _json_from(raw)
    if not isinstance(data, dict):
        rules["provider"] = provider.name if provider.name != "manual" else "offline"
        return rules
    out = dict(rules)
    for k in ("service_category", "geography", "customer_segment", "naics_guess"):
        if data.get(k):
            out[k] = str(data[k])
    if isinstance(data.get("base_year"), int) and 1990 <= data["base_year"] <= 2040:
        out["base_year"] = data["base_year"]
    ids = {t["id"] for t in templates}
    if data.get("template_id") in ids:
        out["template_id"] = data["template_id"]
    elif out["service_category"]:  # deterministic re-match on the AI's cleaned category
        out["template_id"], out["match_score"] = _match_template(" " + out["service_category"].lower() + " " +
                                                                 (out.get("geography") or "").lower() + " ", templates)
    out["ambiguities"] = list(dict.fromkeys((data.get("ambiguities") or []) + rules["ambiguities"]))
    out["method"] = "llm"
    out["provider"] = f"{provider.name}:{provider.model}" if provider.model else provider.name
    return out


# --------------------------------------------------------------------------
# 2. Extract candidate inputs from pasted source text (with verification)
# --------------------------------------------------------------------------
NUM_RE = re.compile(r"(?<![\w.])([-+]?\$?\s?\d[\d,]*(?:\.\d+)?)\s*(%|percent|per cent|trillion|billion|million|thousand|bn|mn|tn|k\b|m\b|b\b)?",
                    re.I)
SCALE = {"%": 0.01, "percent": 0.01, "per cent": 0.01, "thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6,
         "m": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12, "tn": 1e12}
UNIT_DIVISOR = {"usd million": 1e6, "usd billion": 1e9, "million sq ft": 1e6, "share (0-1)": 1, "per year": 1}

EXTRACT_SYSTEM = ("You extract figures from source text for an auditable market model. Reply with JSON only. "
                  "Only use numbers that appear verbatim in the text. Copy the supporting sentence exactly.")


def extract_prompt(source_text: str, inputs: list[dict]) -> str:
    wanted = "\n".join(f"- {i['id']}: {i['label']} (unit: {i.get('unit','')})" for i in inputs)
    return f"""Inputs needed:
{wanted}

Source text:
\"\"\"{source_text[:12000]}\"\"\"

Return ONLY a JSON list. For each input you can support from the text:
{{"input_id": str, "number_as_written": str, "unit_as_written": str, "quote": "exact sentence copied from the text",
  "data_year": int or null, "confidence": "high"|"medium"|"low", "caveat": str}}
Skip inputs the text does not support. Do not calculate or convert anything."""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'").replace("–", "-")).strip().lower()


def parse_number(text: str) -> tuple[float | None, str]:
    m = NUM_RE.search(text)
    if not m:
        return None, ""
    raw = m.group(1).replace("$", "").replace(",", "").replace(" ", "")
    try:
        v = float(raw)
    except ValueError:
        return None, ""
    scale = (m.group(2) or "").lower()
    return v, scale


def to_input_unit(value: float, scale: str, target_unit: str) -> tuple[float, str]:
    """Convert a written number to the input's unit. Returns (value, explanation)."""
    tu = (target_unit or "").lower()
    if scale in ("%", "percent", "per cent"):
        return value / 100, f"{value}% → {value/100}"
    if scale in SCALE and tu in UNIT_DIVISOR and UNIT_DIVISOR[tu] > 1:
        v = value * SCALE[scale] / UNIT_DIVISOR[tu]
        return v, f"{value} {scale} → {v:,.4g} {target_unit}"
    return value, "no conversion"


def verify_candidate(source_text: str, cand: dict, inp: dict) -> dict:
    quote = cand.get("quote") or ""
    num = str(cand.get("number_as_written") or "")
    ok_quote = bool(quote) and _norm(quote) in _norm(source_text)
    ok_num = bool(num) and _norm(num.replace("$", "")) in _norm(quote.replace("$", ""))
    v, scale = parse_number(num + " " + str(cand.get("unit_as_written") or ""))
    conv_val, conv_note = (to_input_unit(v, scale, inp.get("unit", "")) if v is not None else (None, ""))
    reasons = []
    if not ok_quote:
        reasons.append("quote not found verbatim in source")
    if not ok_num:
        reasons.append("number not found inside quote")
    if v is None:
        reasons.append("could not parse number")
    return {**cand, "input_label": inp["label"], "target_unit": inp.get("unit", ""),
            "value": conv_val, "conversion": conv_note,
            "verified": ok_quote and ok_num and v is not None, "rejection_reasons": reasons}


def _rules_extract(source_text: str, inputs: list[dict]) -> list[dict]:
    """Fallback: score each (sentence, input) pair by keyword overlap and unit compatibility;
    each sentence goes to its single best input, each input keeps its best sentence."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", source_text) if x.strip()]
    stop = {"the", "of", "and", "for", "in", "to", "a", "per", "vs", "from", "annual", "all", "with", "after", "that"}
    kw = {i["id"]: [w for w in re.findall(r"[a-z]{4,}", i["label"].lower()) if w not in stop] for i in inputs}

    def compatible(inp, m):
        share_like = any(k in (inp.get("unit") or "").lower() for k in ("share", "per year", "ratio"))
        is_pct = (m.group(2) or "").lower() in ("%", "percent", "per cent")
        return is_pct if share_like else not is_pct

    best: dict[str, tuple] = {}
    for sent in sentences:
        nums = [m for m in NUM_RE.finditer(sent) if not re.fullmatch(r"(19|20)\d\d", m.group(1).strip())]
        if not nums:
            continue
        scored = []
        for inp in inputs:
            words = kw[inp["id"]]
            hits = sum(1 for k in words if k in sent.lower())
            m = next((m for m in nums if compatible(inp, m)), None)
            if m and words and hits >= 2:
                scored.append((hits / len(words), hits, inp, m))
        if scored:
            score, hits, inp, m = max(scored, key=lambda x: x[0])
            if score > best.get(inp["id"], (0,))[0]:
                best[inp["id"]] = (score, hits, sent, m)
    out = []
    for iid, (score, hits, sent, m) in best.items():
        out.append({"input_id": iid, "number_as_written": m.group(1).strip(), "unit_as_written": m.group(2) or "",
                    "quote": sent, "confidence": "medium" if score >= 0.5 else "low",
                    "caveat": f"Rule-based keyword match ({hits} terms, score {score:.0%}). Confirm the sentence describes this input."})
    return out


def extract_candidates(source_text: str, inputs: list[dict], provider: Provider, manual_reply: str | None = None) -> list[dict]:
    by_id = {i["id"]: i for i in inputs}
    raw = manual_reply if provider.name == "manual" else provider.complete(extract_prompt(source_text, inputs), EXTRACT_SYSTEM)
    data = _json_from(raw)
    cands = [c for c in data if isinstance(c, dict)] if isinstance(data, list) else _rules_extract(source_text, inputs)
    method = "llm" if isinstance(data, list) else "rules"
    out = []
    for c in cands:
        if c.get("input_id") in by_id:
            v = verify_candidate(source_text, c, by_id[c["input_id"]])
            v["method"] = method
            out.append(v)
    return out


# --------------------------------------------------------------------------
# 3. Explain the result (narrative), with number verification
# --------------------------------------------------------------------------
def _allowed_numbers(template: dict, summ: dict) -> list[float]:
    nums = [float(summ["base_year"])]
    for i in template["inputs"]:
        for k in ("value", "low", "high", "data_year"):
            if i.get(k) is not None:
                nums.append(float(i[k]))
    for e in summ["methods"].values():
        r = e["result"]
        nums += [s["value"] for s in r.steps if s["value"] is not None]
        for k in ("low", "base", "high"):
            if e.get("range", {}).get(k) is not None:
                nums.append(e["range"][k])
        for k in ("p10", "p50", "p90"):
            if e.get("mc", {}).get(k) is not None:
                nums.append(e["mc"][k])
    return nums


def check_numbers(text: str, allowed: list[float]) -> list[str]:
    bad = []
    for m in NUM_RE.finditer(text):
        raw = m.group(1).replace("$", "").replace(",", "").strip()
        try:
            v = float(raw)
        except ValueError:
            continue
        if v in (0, 1, 2, 3, 100) or (1900 <= v <= 2100 and v.is_integer()):
            continue
        cands = {v, v / 100}
        scale = (m.group(2) or "").lower()
        if scale in SCALE:
            cands |= {v * SCALE[scale], v * SCALE[scale] / 1e6, v * SCALE[scale] / 1e9}
        cands |= {v * 1000}  # billion ↔ million
        ok = any(abs(c - a) <= max(0.051 * abs(a), 0.006) for c in cands for a in allowed if a)
        if not ok:
            bad.append(m.group(0).strip())
    return bad


def explain_prompt(template: dict, summ: dict) -> str:
    facts = {"definition": template.get("tam_definition", "").strip(), "base_year": summ["base_year"],
             "methods": {}}
    for mid, e in summ["methods"].items():
        r = e["result"]
        facts["methods"][r.name] = {
            "tam_usd_bn": round(r.value, 2) if r.value is not None else None,
            "low_high": [round(e["range"]["low"], 1), round(e["range"]["high"], 1)] if e.get("range") else None,
            "biggest_drivers": [t["label"] for t in e.get("tornado", [])[:3]],
            "steps": [f"{s['label']}: {s['formula']} = {s['value']:.4g}" for s in r.steps if s["value"] is not None]}
    facts["inputs"] = [{"label": i["label"], "value": i.get("value"), "unit": i.get("unit"), "type": i.get("kind")}
                       for i in template["inputs"]]
    return ("Write a concise analyst explanation (max 180 words) of this market sizing for a business reader: "
            "what was sized, how the two methods work, why they agree or differ, and which assumptions matter most. "
            "Use ONLY numbers in the JSON; do not compute new ones.\n\n" + json.dumps(facts, indent=1, default=str))


def _rules_explain(template: dict, summ: dict) -> str:
    parts = [f"**What was sized:** {template.get('tam_definition','').strip()}"]
    vals = []
    for e in summ["methods"].values():
        r = e["result"]
        if r.value is None:
            parts.append(f"**{r.name}** cannot be computed yet – missing: {', '.join(r.missing)}.")
            continue
        vals.append(r.value)
        drivers = ", ".join(t["label"].lower() for t in e["tornado"][:2])
        parts.append(f"**{r.name}** gives **{r.value:,.1f} {r.unit}** (range {e['range']['low']:,.1f}–{e['range']['high']:,.1f}; "
                     f"P10–P90 {e['mc']['p10']:,.1f}–{e['mc']['p90']:,.1f}). Most sensitive to {drivers}.")
    if len(vals) == 2:
        gap = abs(vals[0] - vals[1]) / (sum(vals) / 2)
        parts.append(f"The two methods are {gap:.0%} apart, "
                     f"{'which supports the estimate' if gap < 0.15 else 'so treat the result as indicative and tighten the weakest assumption first'}.")
    return "\n\n".join(parts)


def explain(template: dict, summ: dict, provider: Provider, manual_reply: str | None = None) -> dict:
    raw = manual_reply if provider.name == "manual" else provider.complete(explain_prompt(template, summ),
                                                                            "You are a careful market-sizing analyst.")
    if raw:
        bad = check_numbers(raw, _allowed_numbers(template, summ))
        return {"text": raw.strip(), "method": "llm", "unverified_numbers": bad}
    return {"text": _rules_explain(template, summ), "method": "rules", "unverified_numbers": []}


# --------------------------------------------------------------------------
# 4. Scaffold a template for a new sector / geography
# --------------------------------------------------------------------------
SCAFFOLD_SYSTEM = ("You design market-sizing driver trees. Reply with JSON only. Never fill in numeric values: "
                   "every input value must be null so a human can source it.")


def scaffold_prompt(parsed: dict) -> str:
    return f"""Design a TAM model for: service="{parsed.get('service_category')}", geography="{parsed.get('geography')}",
segment="{parsed.get('customer_segment')}", base_year={parsed.get('base_year')}.

Reply with ONLY JSON:
{{"naics_guess": str, "tam_definition": str,
  "inputs": [{{"id": snake_case, "label": str, "unit": str, "where_to_find": "public statistical source to look for"}}],
  "top_down_formula": "arithmetic using input ids",
  "bottom_up_formula": "arithmetic using input ids"}}
Top-down should start from official industry revenue; bottom-up from customer counts × adoption × annual spend.
All formulas must give the TAM in the currency's millions. Use only + - * / ( ) and input ids."""


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "new").lower()).strip("_")[:40] or "new"


def scaffold_template(parsed: dict, provider: Provider, manual_reply: str | None = None) -> tuple[dict, str]:
    """Return (template_dict, method). All values are null => flagged as missing until sourced."""
    from .model import formula_names, validate_template

    cat = parsed.get("service_category") or "new service"
    geo = parsed.get("geography") or "Selected geography"
    year = parsed.get("base_year") or 2025
    base = {"id": _slug(f"{cat}_{geo}"), "name": f"{cat.title()} – {geo} (draft)", "service_category": cat,
            "geography": geo, "segment": parsed.get("customer_segment") or "To define", "currency": "USD",
            "output_unit": "USD billion, nominal, per year", "base_year": int(year),
            "base_year_options": [int(year) - 2, int(year) - 1, int(year), int(year) + 1],
            "primary_method": "top_down", "keywords": [w for w in re.findall(r"[a-z]{4,}", cat.lower())]}

    raw = manual_reply if provider.name == "manual" else provider.complete(scaffold_prompt(parsed), SCAFFOLD_SYSTEM)
    data = _json_from(raw)
    if isinstance(data, dict) and data.get("inputs"):
        try:
            inputs = []
            for i in data["inputs"]:
                inputs.append({"id": _slug(i["id"]), "label": i["label"], "unit": i.get("unit", ""), "value": None,
                               "kind": "missing", "editable": True, "min": 0, "max": 1e9, "step": 0.01,
                               "gap": f"To source: {i.get('where_to_find', 'public statistics')}"})
            ids = {i["id"] for i in inputs}
            methods = []
            for mid, key, name in (("top_down", "top_down_formula", "A · Top-down"), ("bottom_up", "bottom_up_formula", "B · Bottom-up")):
                f = data.get(key)
                if f and formula_names(f) <= ids:
                    methods.append({"id": mid, "name": name, "approach": mid.replace("_", "-"), "unit": "USD billion",
                                    "rationale": "AI-drafted driver tree – review before use.",
                                    "steps": [{"id": "tam_musd", "label": "TAM (millions)", "formula": f, "unit": "USD million"},
                                              {"id": "tam", "label": "TAM", "formula": "tam_musd / 1000", "unit": "USD billion"}],
                                    "output": "tam"})
            if methods:
                t = {**base, "naics": data.get("naics_guess", ""), "tam_definition": data.get("tam_definition", ""),
                     "inputs": inputs, "methods": methods, "primary_method": methods[0]["id"],
                     "research_note": "Driver tree drafted by AI; every value is empty until a person sources it."}
                validate_template(t)
                return t, "llm"
        except Exception:
            pass

    # Generic, deterministic scaffold
    mk = lambda i, label, unit, where: {"id": i, "label": label, "unit": unit, "value": None, "kind": "missing",
                                        "editable": True, "min": 0, "max": 1e9, "step": 0.01, "gap": f"To source: {where}"}
    t = {**base, "naics": "", "research_note": "Generic two-method scaffold. Fill each input from a public source.",
         "tam_definition": f"Annual spend on outsourced {cat} by {parsed.get('customer_segment') or 'target customers'} in {geo}, base year {year}.",
         "inputs": [
             mk("industry_revenue", "Industry revenue (latest official year)", "USD million", "national statistics office business/services survey"),
             mk("segment_share", "Share of industry revenue from the target segment", "share (0-1)", "product-line / client-type census tables or association surveys"),
             mk("growth_to_base", "Revenue growth factor from data year to base year", "×", "price index × volume trend"),
             mk("customers", "Number of target customers (firms, sites or households)", "count", "business register / census counts"),
             mk("adoption", "Share of customers who buy the service from outside providers", "share (0-1)", "surveys, procurement studies"),
             mk("annual_spend", "Annual spend per buying customer", "USD", "price lists, tenders, cost guides")],
         "methods": [
             {"id": "top_down", "name": "A · Top-down (industry revenue)", "approach": "top-down", "unit": "USD billion",
              "rationale": "Official revenue × segment share × growth.",
              "steps": [{"id": "tam_musd", "label": "TAM (millions)", "formula": "industry_revenue * segment_share * growth_to_base", "unit": "USD million"},
                        {"id": "tam", "label": "TAM", "formula": "tam_musd / 1000", "unit": "USD billion"}], "output": "tam"},
             {"id": "bottom_up", "name": "B · Bottom-up (customers × adoption × spend)", "approach": "bottom-up", "unit": "USD billion",
              "rationale": "Customer count × outsourcing adoption × annual spend.",
              "steps": [{"id": "tam_musd", "label": "TAM (millions)", "formula": "customers * adoption * annual_spend / 1000000", "unit": "USD million"},
                        {"id": "tam", "label": "TAM", "formula": "tam_musd / 1000", "unit": "USD billion"}], "output": "tam"}]}
    return t, "rules"
