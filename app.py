"""TAM Agent – Streamlit app.  Run:  streamlit run app.py"""
from __future__ import annotations

import copy
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yaml

from tam import ai
from tam.model import KIND_LABELS, effective_inputs, list_templates, load_template, series_annual, summary, validate_template
from tam.report import audit_csv, one_pager_html, summary_json

st.set_page_config(page_title="TAM Agent", page_icon="📐", layout="wide")
KIND_COLORS = {"sourced": "#0f8a6c", "derived": "#3b7dd8", "estimate": "#c98a12", "assumption": "#b0475a",
               "missing": "#7a2fb5", "override": "#555555"}
ss = st.session_state
ss.setdefault("custom_templates", {})
ss.setdefault("overrides", {})
ss.setdefault("question", "What is the annual TAM for outsourced commercial office cleaning services in the USA in 2025?")
ss.setdefault("parsed", None)
ss.setdefault("tpl_edits", {})  # template_id -> edited template (accepted AI extractions / new sources)


def badge(kind: str) -> str:
    return f"<span style='background:{KIND_COLORS[kind]};color:#fff;border-radius:9px;padding:1px 8px;font-size:11px'>{KIND_LABELS[kind]}</span>"


def fmt(v, unit=""):
    if v is None:
        return "—"
    if ("share" in unit or "per year" in unit) and abs(v) <= 1.5:
        return f"{v:.1%}"
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.4g}"


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("📐 TAM Agent")
    st.caption("Transparent, reproducible Total Addressable Market sizing")
    pref = st.selectbox("AI engine", ["auto", "ollama", "openai", "manual", "offline"],
                        help="auto = local Ollama model if running, else an approved OpenAI-compatible endpoint "
                             "(env vars), else offline rules. manual = copy the prompt into Copilot Chat and paste the reply back.")
    provider = ai.get_provider(pref)
    st.caption(f"Active: **{provider.name}** {provider.model}" + ("" if provider.is_llm or provider.name == "manual" else " (rule-based fallback)"))

    st.subheader("1 · Ask")
    ss.question = st.text_area("Market question", ss.question, height=90)
    catalog = list_templates() + [{"id": k, "name": v["name"], "keywords": v.get("keywords", []), "geography": v.get("geography")}
                                  for k, v in ss.custom_templates.items()]
    manual_reply = None
    if provider.name == "manual":
        with st.expander("Prompt for your assistant"):
            st.code(ai.parse_prompt(ss.question, catalog), language="text")
            manual_reply = st.text_area("Paste JSON reply", key="mr_parse")
    if st.button("Interpret question", type="primary", width="stretch"):
        ss.parsed = ai.interpret_question(ss.question, catalog, provider, manual_reply)
        if ss.parsed.get("template_id"):
            ss.template_id = ss.parsed["template_id"]
        if ss.parsed.get("base_year"):
            ss.base_year_pick = ss.parsed["base_year"]
    if ss.parsed:
        p = ss.parsed
        st.markdown(f"**Service:** {p.get('service_category') or '—'}  \n**Geography:** {p.get('geography') or '—'}  \n"
                    f"**Segment:** {p.get('customer_segment') or '—'}  \n**Base year:** {p.get('base_year') or '—'}  \n"
                    f"**Template match:** `{p.get('template_id') or 'none – build one in New sector'}`  \n"
                    f"<span style='font-size:11px;color:#777'>via {p.get('provider', p.get('method'))}</span>", unsafe_allow_html=True)
        for a in p.get("ambiguities", []):
            st.caption("⚠️ " + a)

    st.subheader("2 · Inputs")
    ids = [c["id"] for c in catalog]
    names = {c["id"]: c["name"] for c in catalog}
    tid = st.selectbox("Sector × geography template", ids, key="template_id", format_func=lambda i: names[i])
    if tid in ss.tpl_edits:
        tpl = ss.tpl_edits[tid]
    elif tid in ss.custom_templates:
        tpl = ss.custom_templates[tid]
    else:
        tpl = load_template(tid)
    opts = tpl.get("base_year_options") or [tpl["base_year"]]
    if ss.get("base_year_pick") not in opts:
        ss.base_year_pick = tpl["base_year"] if tpl["base_year"] in opts else opts[-1]
    base_year = st.selectbox("Base year", opts, key="base_year_pick")
    st.caption(f"Segment: {tpl.get('segment')} · Currency: {tpl['currency']}")
    ov = ss.overrides.setdefault(tid, {})
    if st.button("Reset assumptions to defaults", width="stretch"):
        ss.overrides[tid] = {}
        for i in tpl["inputs"]:
            ss.pop(f"w_{tid}_{i['id']}", None)
        st.rerun()

# ---------------------------------------------------------------- assumptions (editable)
st.markdown(f"## {tpl['name']}")
st.caption(f"**TAM definition:** {(tpl.get('tam_definition') or '').strip()}")

kpi_box = st.container(border=True)
with st.expander("🎚️ Change assumptions (results update instantly)", expanded=True):
    editable = [i for i in tpl["inputs"] if i.get("editable")]
    cols = st.columns(3)
    for n, i in enumerate(editable):
        with cols[n % 3]:
            key = f"w_{tid}_{i['id']}"
            is_pct = ("share" in i.get("unit", "") or "per year" in i.get("unit", "")) and (i.get("max") or 0) <= 1.5
            default = i.get("value")
            cur = ov.get(i["id"], default)
            st.markdown(f"**{i['label']}** {badge(i['kind'])}", unsafe_allow_html=True)
            if cur is None:
                val = st.number_input(f"value ({i.get('unit','')}) – missing, enter to test", value=None, key=key,
                                      label_visibility="visible", format="%.6g")
            elif is_pct:
                val = st.slider("%", float(i["min"]) * 100, float(i["max"]) * 100, float(cur) * 100, float(i["step"]) * 100,
                                key=key, label_visibility="collapsed", format="%.2f%%") / 100
            else:
                val = st.slider(i.get("unit", ""), float(i["min"]), float(i["max"]), float(cur), float(i["step"]), key=key,
                                format="%.3f" if float(i["step"]) < 0.01 else "%.2f")
            rng = f" · range {fmt(i.get('low'), i['unit'])}–{fmt(i.get('high'), i['unit'])}" if i.get("low") is not None else ""
            st.caption(f"default {fmt(default, i['unit'])}{rng}")
            if val is not None and (default is None or abs(val - default) > 1e-12):
                ov[i["id"]] = val
            else:
                ov.pop(i["id"], None)

S = summary(tpl, ov, base_year, mc_n=2000)
prim = S["primary_method"]
with kpi_box:
    kc = st.columns(len(S["methods"]) + 1)
    for c, (mid, e) in zip(kc, S["methods"].items()):
        r = e["result"]
        c.metric(r.name + (" · primary" if mid == prim else ""), "missing data" if r.value is None else f"{r.value:,.1f} bn {tpl['currency']}",
                 help=None if r.value is None else f"P10–P90 {e['mc']['p10']:,.1f} – {e['mc']['p90']:,.1f}")
        if e.get("usd") is not None:
            c.caption(f"≈ USD {e['usd']:,.1f} bn at {S['fx']['rate']:.4f} {tpl['currency']}/USD")
    n_hi = sum(f["level"] == "high" for f in S["flags"])
    kc[-1].metric("Data-quality flags", f"{len(S['flags'])}", f"{n_hi} high" if n_hi else "0 high", delta_color="inverse" if n_hi else "off")
    if ov:
        st.caption("Changed assumptions: " + ", ".join(f"`{k}` = {fmt(v, next(x['unit'] for x in tpl['inputs'] if x['id']==k))}" for k, v in ov.items()))

tabs = st.tabs(["📊 Result", "🧮 Calculation trail", "📚 Inputs & sources", "🌪️ Sensitivity", "🚩 Gaps & uncertainty",
                "🤖 AI research", "🧩 New sector", "🗂️ All sectors", "📤 Export"])

# ---------------------------------------------------------------- result
with tabs[0]:
    cols = st.columns(len(S["methods"]))
    for c, (mid, e) in zip(cols, S["methods"].items()):
        r = e["result"]
        with c:
            st.markdown(f"**{r.name}**" + (" · *primary*" if mid == prim else ""))
            if r.value is None:
                st.error(f"Cannot compute – missing: {', '.join(r.missing)}")
            else:
                st.metric(f"TAM {base_year} ({r.unit})", f"{r.value:,.1f}")
                st.caption(f"Low / base / high: **{e['range']['low']:,.1f} / {r.value:,.1f} / {e['range']['high']:,.1f}**  \n"
                           f"Monte Carlo P10–P90: **{e['mc']['p10']:,.1f} – {e['mc']['p90']:,.1f}** (n={e['mc']['n']}, seed {e['mc']['seed']})")
                mix = e["evidence_mix"]
                st.caption("Where the uncertainty comes from: " + " · ".join(f"{KIND_LABELS[k]} {v:.0%}" for k, v in mix.items()))
    valid = [(e["result"], e) for e in S["methods"].values() if e["result"].value is not None]
    if valid:
        fig = go.Figure()
        for r, e in valid:
            fig.add_trace(go.Box(name=r.name, x=e["mc"]["samples"], boxpoints=False, orientation="h"))
            fig.add_trace(go.Scatter(x=[r.value], y=[r.name], mode="markers", marker=dict(size=14, symbol="diamond", color="black"),
                                     showlegend=False, hovertemplate="base %{x:.1f}"))
        fig.update_layout(height=230, margin=dict(l=10, r=10, t=10, b=30), showlegend=False,
                          xaxis_title=f"TAM, {tpl.get('output_unit','')}")
        st.plotly_chart(fig, width="stretch")
        st.caption("Boxes: Monte Carlo spread (triangular low–base–high on every ranged input). Diamond: base case.")
    with st.container(border=True):
        st.markdown("**Analyst explanation**")
        mr = None
        if provider.name == "manual":
            with st.expander("Prompt for your assistant"):
                st.code(ai.explain_prompt(tpl, S), language="text")
                mr = st.text_area("Paste reply", key="mr_expl")
        if st.button("Generate explanation"):
            ss[f"expl_{tid}"] = ai.explain(tpl, S, provider, mr or None)
        ex = ss.get(f"expl_{tid}") or ai.explain(tpl, S, ai.Provider("offline"))
        st.markdown(ex["text"])
        st.caption(f"Written by: {ex['method']}. " + ("✅ every number matches the engine." if not ex["unverified_numbers"]
                                                      else f"⚠️ numbers not found in engine output: {', '.join(ex['unverified_numbers'])}"))

# ---------------------------------------------------------------- trail
with tabs[1]:
    st.caption("Every number is reproducible: formula → substituted values → result. The same formulas run in `cli.py` and in the exported HTML.")
    for mid, e in S["methods"].items():
        r = e["result"]
        st.markdown(f"#### {r.name}")
        m = next(x for x in tpl["methods"] if x["id"] == mid)
        st.caption(m.get("rationale", ""))
        st.dataframe(pd.DataFrame([{"Step": s["label"], "Formula": s["formula"], "With values": s["substituted"],
                                    "Result": s["value"], "Unit": s["unit"]} for s in r.steps]),
                     hide_index=True, width="stretch", column_config={"Result": st.column_config.NumberColumn(format="%.4f")})
        for f in r.flags:
            st.caption("ℹ️ " + f)

# ---------------------------------------------------------------- inputs
with tabs[2]:
    eff = effective_inputs(tpl, ov)
    rows = []
    for iid, i in eff.items():
        s = i.get("source") or {}
        rows.append({"Type": KIND_LABELS[i["kind"]], "Input": i["label"], "Value": fmt(i.get("value"), i.get("unit", "")),
                     "Unit": i.get("unit"), "Low": fmt(i.get("low"), i.get("unit", "")), "High": fmt(i.get("high"), i.get("unit", "")),
                     "Source": s.get("url", ""), "Publisher": s.get("publisher", ""), "Data date": s.get("data_date", ""),
                     "Accessed": s.get("accessed", ""), "Quote / basis": s.get("quote") or (i.get("notes") or "").strip()})
    for sid, ser in (tpl.get("series") or {}).items():
        ann = series_annual(ser)
        rows.append({"Type": KIND_LABELS["sourced"], "Input": ser["label"],
                     "Value": "; ".join(f"{y}: {a['value']:.2f}" + (f" ({a['months']} mo)" if a['months'] < 12 else "") for y, a in sorted(ann.items())),
                     "Unit": ser.get("unit"), "Low": "", "High": "", "Source": ser["source"]["url"], "Publisher": ser["source"]["publisher"],
                     "Data date": ser["source"].get("data_date"), "Accessed": ser["source"].get("accessed"), "Quote / basis": "annual mean of monthly index"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Source": st.column_config.LinkColumn("Source", display_text="open ↗")})
    st.markdown(" ".join(badge(k) for k in KIND_LABELS), unsafe_allow_html=True)
    st.caption("Sourced = published figure with link · Derived = arithmetic on sourced figures · Estimate = secondary source or proxy · "
               "Assumption = analyst judgement with a range · Missing = not yet sourced · User override = changed in this session.")
    if tpl.get("research_note"):
        st.info(tpl["research_note"])

# ---------------------------------------------------------------- sensitivity
with tabs[3]:
    mids = [m for m, e in S["methods"].items() if e["result"].value is not None]
    if not mids:
        st.warning("No method can be computed yet.")
    else:
        mid = st.radio("Method", mids, horizontal=True, format_func=lambda m: S["methods"][m]["result"].name)
        e = S["methods"][mid]
        tr = e["tornado"]
        base = e["result"].value
        fig = go.Figure()
        for r in reversed(tr):
            lo, hi = sorted([r["tam_at_low"], r["tam_at_high"]])
            fig.add_trace(go.Bar(y=[r["label"]], x=[hi - lo], base=[lo], orientation="h", marker_color=KIND_COLORS[r["kind"]],
                                 hovertemplate=f"{r['label']}<br>input {fmt(r['low_input'], '')} → {fmt(r['high_input'], '')}<br>TAM %{{base:.1f}} – {hi:.1f}<extra></extra>",
                                 showlegend=False))
        fig.add_vline(x=base, line_dash="dash", annotation_text=f"base {base:,.1f}")
        fig.update_layout(height=80 + 45 * len(tr), margin=dict(l=10, r=10, t=30, b=30), xaxis_title=e["result"].unit)
        st.plotly_chart(fig, width="stretch")
        st.dataframe(pd.DataFrame([{"Input": r["label"], "Type": KIND_LABELS[r["kind"]], "Low input": r["low_input"],
                                    "High input": r["high_input"], "TAM at low": r["tam_at_low"], "TAM at high": r["tam_at_high"],
                                    "Swing": r["swing"]} for r in tr]), hide_index=True, width="stretch")
        # two-way grid on top-2 drivers
        if len(tr) >= 2:
            st.markdown("**Two-way sensitivity – top two drivers**")
            a, b = tr[0], tr[1]
            import numpy as np
            from tam.model import calculate
            xa = np.linspace(a["low_input"], a["high_input"], 5)
            xb = np.linspace(b["low_input"], b["high_input"], 5)
            grid = [[calculate(tpl, {**ov, a["input"]: va, b["input"]: vb}, base_year)[mid].value for va in xa] for vb in xb]
            df = pd.DataFrame(grid, index=[fmt(v, eff[b['input']]['unit']) for v in xb], columns=[fmt(v, eff[a['input']]['unit']) for v in xa])
            st.caption(f"Rows: {b['label']} · Columns: {a['label']}")
            st.dataframe(df.style.format("{:,.1f}").background_gradient(cmap="RdYlGn", axis=None), width="stretch")

# ---------------------------------------------------------------- gaps
with tabs[4]:
    if not S["flags"]:
        st.success("No data-quality flags.")
    for f in S["flags"]:
        {"high": st.error, "medium": st.warning, "low": st.info}[f["level"]](f["message"])

# ---------------------------------------------------------------- AI research
with tabs[5]:
    st.markdown("Paste text from a public source (statistical table, report summary, press release). The AI proposes values "
                "for this template's inputs; **each proposal is accepted only if its quote is found word-for-word in your text "
                "and the number is inside the quote.** You decide what to apply, and the source link and date are recorded.")
    c1, c2 = st.columns([3, 1])
    src_text = c1.text_area("Source text", height=200, key="src_text")
    src_url = c2.text_input("Source URL", key="src_url")
    src_pub = c2.text_input("Publisher", key="src_pub")
    src_date = c2.text_input("Data / publication date", key="src_date")
    targets = st.multiselect("Inputs to look for", [i["id"] for i in tpl["inputs"]],
                             default=[i["id"] for i in tpl["inputs"] if i.get("kind") in ("missing", "assumption", "estimate")],
                             format_func=lambda i: next(x["label"] for x in tpl["inputs"] if x["id"] == i))
    mr = None
    if provider.name == "manual" and src_text:
        with st.expander("Prompt for your assistant"):
            st.code(ai.extract_prompt(src_text, [i for i in tpl["inputs"] if i["id"] in targets]), language="text")
            mr = st.text_area("Paste JSON reply", key="mr_ext")
    if st.button("Extract candidates", disabled=not src_text):
        ss.cands = ai.extract_candidates(src_text, [i for i in tpl["inputs"] if i["id"] in targets], provider, mr or None)
    for n, c in enumerate(ss.get("cands") or []):
        with st.container(border=True):
            ok = c["verified"]
            st.markdown(f"{'✅' if ok else '❌'} **{c['input_label']}** → **{fmt(c['value'], c['target_unit'])}** {c['target_unit']} "
                        f"<span style='color:#777'>({c.get('method')}, confidence {c.get('confidence','?')})</span>", unsafe_allow_html=True)
            st.caption(f"“{c.get('quote','')}”  \nAs written: {c.get('number_as_written')} {c.get('unit_as_written','')} · conversion: {c['conversion']}"
                       + (f"  \nCaveat: {c['caveat']}" if c.get("caveat") else ""))
            if not ok:
                st.caption("Rejected: " + "; ".join(c["rejection_reasons"]))
            elif st.button("Apply to model with this source", key=f"apply_{n}", disabled=not src_url):
                t2 = copy.deepcopy(tpl)
                for i in t2["inputs"]:
                    if i["id"] == c["input_id"]:
                        i["value"] = c["value"]
                        i["kind"] = "sourced" if c.get("confidence") == "high" else "estimate"
                        if i.get("low") is None or not (min(i["low"], i["high"]) <= c["value"] <= max(i["low"], i["high"])):
                            i["low"], i["high"] = c["value"] * 0.85, c["value"] * 1.15
                        i["source"] = {"title": src_pub or src_url, "publisher": src_pub or src_url, "url": src_url,
                                       "data_date": src_date, "accessed": date.today().isoformat(), "quote": c.get("quote")}
                        i["gap"] = None
                        i["notes"] = ((i.get("notes") or "") + f" Value extracted by AI ({c.get('method')}) and verified against quote.").strip()
                validate_template(t2)
                ss.tpl_edits[tid] = t2
                ov.pop(c["input_id"], None)
                ss.pop(f"w_{tid}_{c['input_id']}", None)
                st.rerun()
            if ok and not src_url:
                st.caption("Add the source URL to apply.")

# ---------------------------------------------------------------- new sector
with tabs[6]:
    st.markdown("Start a model for any service × geography. The AI drafts the driver tree (inputs, units, where to find data, "
                "top-down and bottom-up formulas); **all values start empty** and are flagged as missing until sourced.")
    p = ss.parsed or ai.interpret_question(ss.question, catalog, ai.Provider("offline"))
    c1, c2, c3, c4 = st.columns(4)
    cat = c1.text_input("Service category", p.get("service_category") or "")
    geo = c2.text_input("Geography", p.get("geography") or "")
    seg = c3.text_input("Customer segment", p.get("customer_segment") or "")
    yr = c4.number_input("Base year", 2000, 2040, int(p.get("base_year") or 2025))
    parsed_new = {"service_category": cat, "geography": geo, "customer_segment": seg, "base_year": int(yr)}
    mr = None
    if provider.name == "manual":
        with st.expander("Prompt for your assistant"):
            st.code(ai.scaffold_prompt(parsed_new), language="text")
            mr = st.text_area("Paste JSON reply", key="mr_scaf")
    if st.button("Draft template", disabled=not cat):
        t_new, how = ai.scaffold_template(parsed_new, provider, mr or None)
        ss.custom_templates[t_new["id"]] = t_new
        st.success(f"Drafted `{t_new['id']}` via {how}. Select it in the sidebar, then fill inputs via AI research or the YAML below.")
    up = st.file_uploader("…or load a template YAML", type=["yaml", "yml"])
    if up:
        t_up = yaml.safe_load(up.read())
        validate_template(t_up)
        ss.custom_templates[t_up["id"]] = t_up
        st.success(f"Loaded `{t_up['id']}` – select it in the sidebar.")
    st.markdown("**Current template (YAML)** – edit offline and re-upload; this is the reusable unit for new sectors.")
    st.code(yaml.safe_dump(tpl, sort_keys=False, allow_unicode=True), language="yaml")

# ---------------------------------------------------------------- all sectors
with tabs[7]:
    st.markdown("Every template in the library, run through the same engine at its default assumptions "
                "(your slider changes apply to the selected template only). Non-USD markets are converted at the "
                "template's sourced annual exchange rate.")
    rows = []
    for c in catalog:
        try:
            t2 = ss.tpl_edits.get(c["id"]) or ss.custom_templates.get(c["id"]) or load_template(c["id"])
            by2 = t2["base_year"]
            s2 = summary(t2, ss.overrides.get(c["id"], {}) if c["id"] == tid else {}, by2, mc_n=400)
            ms = list(s2["methods"].values())
            vals = [m["result"].value for m in ms]
            fxr = s2.get("fx", {}).get("rate", 1.0)
            pm = s2["methods"][s2["primary_method"]]
            ok = [v for v in vals if v is not None]
            rows.append({"Template": t2["name"], "Geography": t2.get("geography"), "Base year": by2, "Currency": t2["currency"],
                         "Primary TAM (local, bn)": pm["result"].value,
                         "Primary TAM (USD bn)": None if pm["result"].value is None else pm["result"].value / fxr,
                         "Method A": vals[0], "Method B": vals[1] if len(vals) > 1 else None,
                         "Divergence": (max(ok) - min(ok)) / (sum(ok) / len(ok)) if len(ok) > 1 else None,
                         "High flags": sum(f["level"] == "high" for f in s2["flags"]),
                         "Sourced inputs": sum(i.get("kind") in ("sourced", "derived") for i in t2["inputs"]),
                         "Inputs": len(t2["inputs"])})
        except Exception as ex:  # keep the table usable if one draft template is broken
            rows.append({"Template": c["name"], "Geography": f"error: {ex}"})
    df = pd.DataFrame(rows)
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "Primary TAM (local, bn)": st.column_config.NumberColumn(format="%.1f"),
        "Primary TAM (USD bn)": st.column_config.NumberColumn(format="%.1f"),
        "Method A": st.column_config.NumberColumn(format="%.1f"), "Method B": st.column_config.NumberColumn(format="%.1f"),
        "Divergence": st.column_config.NumberColumn(format="percent")})
    ok_rows = df.dropna(subset=["Primary TAM (USD bn)"]) if "Primary TAM (USD bn)" in df else df.iloc[0:0]
    if len(ok_rows):
        fig = go.Figure(go.Bar(x=ok_rows["Primary TAM (USD bn)"], y=ok_rows["Template"], orientation="h",
                               text=[f"{v:,.1f}" for v in ok_rows["Primary TAM (USD bn)"]], textposition="outside"))
        fig.update_layout(height=90 + 50 * len(ok_rows), margin=dict(l=10, r=40, t=10, b=30), xaxis_title="Primary TAM, USD bn")
        st.plotly_chart(fig, width="stretch")
    st.caption("Templates with missing data show blanks rather than a guessed number.")

# ---------------------------------------------------------------- export
with tabs[8]:
    ex = ss.get(f"expl_{tid}") or ai.explain(tpl, S, ai.Provider("offline"))
    html_doc = one_pager_html(tpl, S, ov, ss.question, ex["text"])
    c1, c2, c3, c4 = st.columns(4)
    c1.download_button("One-page summary (HTML)", html_doc, f"TAM_{tid}_{base_year}.html", "text/html", width="stretch")
    c2.download_button("Audit trail (CSV)", audit_csv(tpl, S, ov), f"TAM_{tid}_{base_year}_audit.csv", "text/csv", width="stretch")
    c3.download_button("Full result (JSON)", summary_json(tpl, S, ov), f"TAM_{tid}_{base_year}.json", "application/json", width="stretch")
    c4.download_button("Template (YAML)", yaml.safe_dump(tpl, sort_keys=False, allow_unicode=True), f"{tid}.yaml", width="stretch")
    st.caption("The HTML one-pager is self-contained and interactive: it carries the template, replays the formulas in the browser "
               "when sliders move, and checks that the browser result matches the Python engine. Print it to PDF for a static copy.")
    if hasattr(st, "iframe"):
        st.iframe(html_doc, height=900)
    else:  # older Streamlit
        st.components.v1.html(html_doc, height=900, scrolling=True)
