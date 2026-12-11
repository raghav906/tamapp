"""Headless runner: reproduce any TAM from the command line.

Examples
  python cli.py --list
  python cli.py --template janitorial_us
  python cli.py --template janitorial_us --base-year 2024 --set outsourced_share=0.6 --set nonresidential_share=0.7
  python cli.py --question "What is the annual TAM for outsourced office cleaning in the USA in 2025?" --export out
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tam import ai
from tam.model import KIND_LABELS, list_templates, load_template, summary
from tam.report import audit_csv, one_pager_html, summary_json


def main():
    ap = argparse.ArgumentParser(description="TAM Agent – reproducible market sizing")
    ap.add_argument("--list", action="store_true", help="list templates")
    ap.add_argument("--template", help="template id or path to YAML")
    ap.add_argument("--question", help="free-text question; AI/rules pick the template")
    ap.add_argument("--base-year", type=int)
    ap.add_argument("--set", action="append", default=[], metavar="INPUT=VALUE", help="override an input")
    ap.add_argument("--ai", default="auto", choices=["auto", "ollama", "openai", "offline"])
    ap.add_argument("--export", metavar="PREFIX", help="write PREFIX.html, PREFIX.csv, PREFIX.json")
    a = ap.parse_args()

    if a.list:
        for t in list_templates():
            print(f"{t['id']:24s} {t['name']}")
        return
    provider = ai.get_provider(a.ai)
    parsed = None
    tid = a.template
    if a.question:
        parsed = ai.interpret_question(a.question, list_templates(), provider)
        print("Interpretation:", json.dumps({k: v for k, v in parsed.items() if k != "ambiguities"}, default=str))
        for amb in parsed["ambiguities"]:
            print("  ! " + amb)
        tid = tid or parsed["template_id"]
        if not tid:
            raise SystemExit("No matching template. Use the app's 'New sector' scaffold or pass --template.")
    t = load_template(tid or "janitorial_us")
    by = a.base_year or (parsed or {}).get("base_year") or t["base_year"]
    overrides = {k: float(v) for k, v in (s.split("=", 1) for s in a.set)}
    s = summary(t, overrides, by)

    print(f"\n{t['name']} — base year {by} ({t['output_unit']})")
    for mid, e in s["methods"].items():
        r = e["result"]
        print(f"\n{r.name}")
        for st in r.steps:
            v = "MISSING" if st["value"] is None else f"{st['value']:,.4f}"
            print(f"  {st['label']:<62s} {st['substituted']:<55s} = {v} {st['unit']}")
        if r.value is not None:
            rg, mc = e["range"], e["mc"]
            print(f"  TAM {r.value:,.2f}  low {rg['low']:,.2f}  high {rg['high']:,.2f}  "
                  f"P10 {mc['p10']:,.2f}  P90 {mc['p90']:,.2f}  (MC n={mc['n']}, seed={mc['seed']})")
            print("  Uncertainty by evidence type: " + ", ".join(f"{KIND_LABELS[k]} {v:.0%}" for k, v in e["evidence_mix"].items()))
    print("\nFlags:")
    for f in s["flags"]:
        print(f"  [{f['level']}] {f['message']}")
    if a.export:
        exp = ai.explain(t, s, provider)
        Path(a.export + ".html").write_text(one_pager_html(t, s, overrides, a.question or "", exp["text"]), encoding="utf-8")
        Path(a.export + ".csv").write_text(audit_csv(t, s, overrides), encoding="utf-8")
        Path(a.export + ".json").write_text(summary_json(t, s, overrides), encoding="utf-8")
        print(f"\nExported {a.export}.html / .csv / .json")


if __name__ == "__main__":
    main()
