"""Exports: interactive one-page HTML summary, CSV audit trail, JSON."""
from __future__ import annotations

import csv
import html
import io
import json
from datetime import date

from .model import KIND_LABELS, effective_inputs, series_annual


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if k != "samples"}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if hasattr(o, "__dict__"):
        return _clean(o.__dict__)
    return o


def summary_json(template: dict, summ: dict, overrides: dict | None = None) -> str:
    return json.dumps({"template": template, "overrides": overrides or {}, "summary": _clean(summ)}, indent=1, default=str)


def audit_csv(template: dict, summ: dict, overrides: dict | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "method", "id", "label", "value", "unit", "type", "low", "high", "formula / source", "source date", "accessed", "quote / note"])
    for iid, i in effective_inputs(template, overrides).items():
        s = i.get("source") or {}
        w.writerow(["input", "", iid, i["label"], i.get("value"), i.get("unit"), KIND_LABELS[i["kind"]], i.get("low"), i.get("high"),
                    s.get("url", ""), s.get("data_date", ""), s.get("accessed", ""), s.get("quote") or (i.get("notes") or "").strip()])
    for sid, ser in (template.get("series") or {}).items():
        for y, a in sorted(series_annual(ser).items()):
            w.writerow(["series", "", f"{sid}[{y}]", ser["label"], round(a["value"], 4), ser.get("unit"), "Sourced fact", "", "",
                        ser["source"]["url"], ser["source"].get("data_date"), ser["source"].get("accessed"), a["how"]])
    for mid, e in summ["methods"].items():
        r = e["result"]
        for s in r.steps:
            w.writerow(["step", r.name, s["id"], s["label"], s["value"], s["unit"], "Calculated", "", "", s["formula"], "", "", s["substituted"]])
        if e.get("range"):
            w.writerow(["result", r.name, "tam", "TAM low/base/high", f"{e['range']['low']:.3f} / {e['range']['base']:.3f} / {e['range']['high']:.3f}",
                        r.unit, "Calculated", "", "", "", "", "", f"Monte Carlo P10/P50/P90 = {e['mc']['p10']:.2f}/{e['mc']['p50']:.2f}/{e['mc']['p90']:.2f} (seed {e['mc']['seed']}, n={e['mc']['n']})"])
    for f in summ["flags"]:
        w.writerow(["flag", "", f.get("input") or "", f["level"], "", "", "", "", "", "", "", "", f["message"]])
    return buf.getvalue()


def one_pager_html(template: dict, summ: dict, overrides: dict | None = None, question: str = "",
                   explanation: str = "") -> str:
    """Self-contained interactive page. Python results are embedded; the page re-runs the same
    template formulas in JavaScript when sliders move and shows whether JS matches Python at load."""
    py = {}
    for mid, e in summ["methods"].items():
        r = e["result"]
        py[mid] = {"value": r.value, "range": e.get("range"), "mc": {k: e["mc"][k] for k in ("p10", "p50", "p90", "n", "seed")} if e.get("mc", {}).get("n") else None,
                   "evidence_mix": e.get("evidence_mix")}
    payload = {"template": template, "overrides": overrides or {}, "base_year": summ["base_year"], "python": py,
               "flags": summ["flags"], "question": question, "explanation": explanation,
               "kinds": KIND_LABELS, "generated": date.today().isoformat()}
    data = json.dumps(payload, default=str).replace("</", "<\\/")
    return _HTML.replace("__DATA__", data).replace("__TITLE__", html.escape(template["name"]))


_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TAM summary – __TITLE__</title>
<meta name="claude:search" content="One-page interactive market-sizing summary. Shows a total addressable market estimate from two methods with low/base/high ranges, assumption sliders that recalculate instantly, a sensitivity tornado chart, a calculation trail and a sources table with evidence-type badges. Also called a TAM report or market sizing one-pager.">
<style>
:root{--ink:#1d2330;--mute:#5d6678;--line:#e3e6ec;--bg:#fbfbfc;--card:#fff;--acc:#2b59c3;--acc2:#0f8a6c;
--src:#0f8a6c;--der:#3b7dd8;--est:#c98a12;--asm:#b0475a;--mis:#7a2fb5;--ovr:#555}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg)}
.wrap{max-width:1180px;margin:0 auto;padding:24px 20px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:15px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute)}
.sub{color:var(--mute);margin:0 0 18px}.grid{display:grid;gap:16px}.g2{grid-template-columns:1.25fr 1fr}.g3{grid-template-columns:repeat(3,1fr)}
@media(max-width:900px){.g2,.g3{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.kpi{font-size:34px;font-weight:700;letter-spacing:-.02em}.kpi small{font-size:14px;color:var(--mute);font-weight:500}
.rng{color:var(--mute)}.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:11px;font-weight:600;color:#fff;white-space:nowrap}
.k-sourced{background:var(--src)}.k-derived{background:var(--der)}.k-estimate{background:var(--est)}.k-assumption{background:var(--asm)}.k-missing{background:var(--mis)}.k-override{background:var(--ovr)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600;font-size:12px}td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
code{font:12px ui-monospace,Menlo,Consolas,monospace;background:#f2f4f7;padding:1px 4px;border-radius:4px}
.slider{margin:10px 0 14px}.slider label{display:flex;justify-content:space-between;gap:8px;font-size:13px}
.slider input{width:100%}.slider .v{font-weight:700;font-variant-numeric:tabular-nums}
.flag{padding:6px 10px;border-left:3px solid;margin:6px 0;background:#fafafa;font-size:13px}
.f-high{border-color:#c0392b}.f-medium{border-color:#d68910}.f-low{border-color:#95a5a6}
.ok{color:var(--acc2);font-weight:600}.bad{color:#c0392b;font-weight:600}
button{font:inherit;border:1px solid var(--line);background:#fff;border-radius:6px;padding:4px 10px;cursor:pointer}
a{color:var(--acc)}.muted{color:var(--mute)}.small{font-size:12px}
@media print{.noprint{display:none}.card{break-inside:avoid}body{background:#fff}}
</style></head><body><div class="wrap">
<div id="hdr"></div>
<div class="grid g2">
 <div class="card"><h2>Total addressable market</h2><div id="kpis"></div><div id="bars" style="margin-top:10px"></div><div id="check" class="small" style="margin-top:8px"></div></div>
 <div class="card noprint"><h2>Change assumptions <button id="reset" style="float:right;text-transform:none;letter-spacing:0">Reset</button></h2><div id="sliders"></div></div>
</div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>Sensitivity – <span id="tmeth"></span></h2><div id="tornado"></div><p class="small muted">Each bar: TAM when one input moves from its low to high value, all others at current settings.</p></div>
 <div class="card"><h2>Uncertainty &amp; data gaps</h2><div id="flags"></div></div>
</div>
<div class="card" style="margin-top:16px"><h2>Calculation trail</h2><div id="steps"></div></div>
<div class="card" style="margin-top:16px"><h2>Inputs, evidence type &amp; sources</h2><div id="inputs"></div></div>
<div class="card" style="margin-top:16px" id="explcard"><h2>Method &amp; explanation</h2><div id="expl"></div></div>
<p class="small muted" id="foot"></p>
</div>
<script>
const D=__DATA__;const T=D.template;const by=D.base_year;
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt=(v,d)=>v==null||isNaN(v)?"–":Math.abs(v)>=1000?v.toLocaleString("en-US",{maximumFractionDigits:0}):Number(v).toLocaleString("en-US",{maximumSignificantDigits:d||4});
const pct=v=>(v*100).toFixed(v*100%1?1:0)+"%";
const isShare=u=>/share|per year|ratio/.test(u||"");
const show=(v,u)=>v==null?"<i>missing</i>":(/share|per year/.test(u||"")&&Math.abs(v)<=1.5?pct(v):fmt(v));
// ---- series (same rules as Python) ----
function annual(s){const o={};for(const[y,vs]of Object.entries(s.monthly||{})){o[+y]={v:vs.reduce((a,b)=>a+b,0)/vs.length,m:vs.length}}for(const[y,v]of Object.entries(s.annual||{}))o[+y]={v:+v,m:12};return o}
function sval(s,y){const a=annual(s);if(a[y])return a[y].v;const ys=Object.keys(a).map(Number).sort((p,q)=>p-q);const lo=ys.filter(x=>x<y),hi=ys.filter(x=>x>y);
 if(lo.length&&hi.length){const y0=lo[lo.length-1],y1=hi[0];return a[y0].v*Math.pow(a[y1].v/a[y0].v,(y-y0)/(y1-y0))}
 const y0=lo[lo.length-1],yp=lo.length>1?lo[lo.length-2]:null;if(s.extrapolate=="flat")return a[y0].v;const g=yp?Math.pow(a[y0].v/a[yp].v,1/(y0-yp))-1:0;return a[y0].v*Math.pow(1+g,y-y0)}
// ---- formula evaluation (whitelisted) ----
const cache={};function compile(f){if(cache[f])return cache[f];if(!/^[\w\s.+\-*\/(),]*$/.test(f))throw Error("bad formula "+f);
 const js=f.replace(/idx\(\s*(\w+)\s*,/g,'idx("$1",').replace(/\b(min|max|abs|sqrt)\(/g,"Math.$1(");return cache[f]=new Function("c","idx","with(c){return "+js+"}")}
function runMethod(m,vals,year){const c=Object.assign({},vals,{base_year:year});const idx=(sid,y)=>sval(T.series[sid],Math.round(y));const steps=[];
 for(const s of m.steps){let v;try{const names=s.formula.match(/[A-Za-z_]\w*/g)||[];if(names.some(n=>n in c&&c[n]==null))v=null;else v=compile(s.formula)(c,idx)}catch(e){v=null}c[s.id]=v;steps.push({...s,value:v})}
 return{value:c[m.output],steps}}
let cur={};function baseVals(){const v={};for(const i of T.inputs)v[i.id]=i.value;Object.assign(v,D.overrides);return v}
function used(m){const ids=new Set(T.inputs.map(i=>i.id));const u=new Set();m.steps.forEach(s=>(s.formula.match(/[A-Za-z_]\w*/g)||[]).forEach(n=>ids.has(n)&&u.add(n)));return[...u]}
function tornado(m,vals){const b=runMethod(m,vals,by).value;if(b==null)return[];const rows=[];
 for(const id of used(m)){const i=T.inputs.find(x=>x.id==id);if(i.low==null||i.high==null||vals[id]==null)continue;
  const lo=runMethod(m,{...vals,[id]:i.low},by).value,hi=runMethod(m,{...vals,[id]:i.high},by).value;rows.push({i,lo,hi,sw:Math.abs(hi-lo)})}
 return rows.sort((a,b)=>b.sw-a.sw)}
function range(m,vals){const r=tornado(m,vals);const L={...vals},H={...vals};r.forEach(x=>{const up=x.hi>=x.lo;L[x.i.id]=up?x.i.low:x.i.high;H[x.i.id]=up?x.i.high:x.i.low});
 return{low:runMethod(m,L,by).value,base:runMethod(m,vals,by).value,high:runMethod(m,H,by).value}}
// ---- render ----
function header(){const s=T.inputs;document.getElementById("hdr").innerHTML=
 `<h1>${esc(T.name)}</h1><p class="sub">${D.question?`<b>Question:</b> ${esc(D.question)}<br>`:""}<b>Definition:</b> ${esc(T.tam_definition)}<br>
 <b>Geography:</b> ${esc(T.geography)} · <b>Segment:</b> ${esc(T.segment)} · <b>Base year:</b> ${by} · <b>Currency/unit:</b> ${esc(T.output_unit)} · <b>Industry code:</b> ${esc(T.naics||"–")}</p>`}
function sliders(){const box=document.getElementById("sliders");box.innerHTML="";
 for(const i of T.inputs.filter(i=>i.editable&&i.value!=null)){const sh=isShare(i.unit);const d=document.createElement("div");d.className="slider";
  d.innerHTML=`<label><span>${esc(i.label)} <span class="pill k-${i.kind}">${esc(D.kinds[i.kind])}</span></span><span class="v" id="v_${i.id}"></span></label>
  <input type="range" min="${i.min}" max="${i.max}" step="${i.step}" value="${cur[i.id]}" id="s_${i.id}">
  <div class="small muted">default ${show(i.value,i.unit)} · range ${show(i.low,i.unit)} – ${show(i.high,i.unit)}</div>`;box.appendChild(d);
  const inp=d.querySelector("input");inp.oninput=()=>{cur[i.id]=parseFloat(inp.value);render()}}}
function render(){const M=T.methods;const res=M.map(m=>({m,r:runMethod(m,cur,by),rg:range(m,cur)}));
 const prim=res.find(x=>x.m.id==T.primary_method)||res[0];
 for(const i of T.inputs)if(document.getElementById("v_"+i.id))document.getElementById("v_"+i.id).textContent=show(cur[i.id],i.unit).replace(/<[^>]+>/g,"");
 const u=T.output_unit.split(",")[0];
 document.getElementById("kpis").innerHTML=`<div class="grid ${res.length>1?"g2":""}">`+res.map(x=>`<div><div class="small muted">${esc(x.m.name)}${x.m.id==T.primary_method?" · primary":""}</div>
  <div class="kpi">${x.r.value==null?"<span class='bad'>incomplete</span>":fmt(x.r.value,3)+` <small>${esc(u)}</small>`}</div>
  <div class="rng">${x.rg.base==null?"missing inputs":`low ${fmt(x.rg.low,3)} · high ${fmt(x.rg.high,3)}`}</div>
  ${T.fx_series&&T.currency!="USD"&&x.r.value!=null?`<div class="small muted">≈ USD ${fmt(x.r.value/sval(T.series[T.fx_series],by),3)} bn at ${fmt(sval(T.series[T.fx_series],by),5)} ${esc(T.currency)}/USD</div>`:""}
  ${D.python[x.m.id]&&D.python[x.m.id].mc&&JSON.stringify(cur)==JSON.stringify(baseVals())?`<div class="small muted">Monte Carlo P10–P90 (default inputs): ${fmt(D.python[x.m.id].mc.p10,3)} – ${fmt(D.python[x.m.id].mc.p90,3)}</div>`:""}</div>`).join("")+"</div>";
 // bars
 const mx=Math.max(...res.map(x=>x.rg.high||0))*1.05||1;
 document.getElementById("bars").innerHTML=`<svg viewBox="0 0 520 ${res.length*46+10}" width="100%" role="img" aria-label="Method comparison">`+res.map((x,k)=>{const y=k*46+8;if(x.r.value==null)return`<text x="0" y="${y+20}" font-size="12" fill="#c0392b">${esc(x.m.name)}: incomplete</text>`;
  const sx=v=>150+v/mx*350;return`<text x="0" y="${y+19}" font-size="12" fill="#5d6678">${esc(x.m.name.split("(")[0])}</text>
  <rect x="${sx(x.rg.low)}" y="${y+8}" width="${sx(x.rg.high)-sx(x.rg.low)}" height="16" rx="3" fill="${k?"#0f8a6c":"#2b59c3"}" opacity=".2"/>
  <line x1="${sx(x.r.value)}" x2="${sx(x.r.value)}" y1="${y+4}" y2="${y+28}" stroke="${k?"#0f8a6c":"#2b59c3"}" stroke-width="3"/>
  <text x="${sx(x.r.value)+5}" y="${y+40}" font-size="11" fill="#1d2330">${fmt(x.r.value,3)}</text>`}).join("")+`</svg>`;
 // check vs python
 if(!render.checked){render.checked=1;const lines=res.map(x=>{const p=D.python[x.m.id].value;if(p==null&&x.r.value==null)return`${esc(x.m.name)}: both incomplete`;
  const ok=p!=null&&x.r.value!=null&&Math.abs(p-x.r.value)<1e-6*Math.max(1,Math.abs(p));return`<span class="${ok?"ok":"bad"}">${ok?"✓":"✗"}</span> ${esc(x.m.name.split("(")[0])}: browser ${fmt(x.r.value,6)} vs Python engine ${fmt(p,6)}`});
  document.getElementById("check").innerHTML="Reproducibility check at load – "+lines.join(" · ")}
 // tornado
 const tm=prim.m;document.getElementById("tmeth").textContent=tm.name;const tr=tornado(tm,cur).slice(0,8);
 if(!tr.length)document.getElementById("tornado").innerHTML="<p class='muted'>No ranged inputs / method incomplete.</p>";else{
 const lo=Math.min(...tr.map(r=>Math.min(r.lo,r.hi))),hi=Math.max(...tr.map(r=>Math.max(r.lo,r.hi)));const b=prim.r.value;const W=520,L=210,sx=v=>L+(v-lo)/(hi-lo||1)*(W-L-40);
 document.getElementById("tornado").innerHTML=`<svg viewBox="0 0 ${W} ${tr.length*30+24}" width="100%">`+tr.map((r,k)=>{const y=k*30+6;const a=Math.min(r.lo,r.hi),z=Math.max(r.lo,r.hi);
  return`<text x="0" y="${y+15}" font-size="11" fill="#1d2330">${esc(r.i.label.length>34?r.i.label.slice(0,33)+"…":r.i.label)}</text>
  <rect x="${sx(a)}" y="${y+3}" width="${Math.max(1,sx(z)-sx(a))}" height="16" rx="2" fill="var(--${({sourced:"src",derived:"der",estimate:"est",assumption:"asm",missing:"mis",override:"ovr"})[r.i.kind]})" opacity=".75"/>
  <text x="${sx(a)-3}" y="${y+15}" font-size="10" text-anchor="end" fill="#5d6678">${fmt(a,3)}</text><text x="${sx(z)+3}" y="${y+15}" font-size="10" fill="#5d6678">${fmt(z,3)}</text>`}).join("")+
  `<line x1="${sx(b)}" x2="${sx(b)}" y1="0" y2="${tr.length*30+6}" stroke="#1d2330" stroke-dasharray="3 3"/><text x="${sx(b)}" y="${tr.length*30+20}" font-size="11" text-anchor="middle">base ${fmt(b,3)}</text></svg>`}
 // steps
 document.getElementById("steps").innerHTML=res.map(x=>`<h3 style="font-size:14px;margin:12px 0 4px">${esc(x.m.name)}</h3><p class="small muted" style="margin:0 0 6px">${esc(x.m.rationale)}</p>
 <table><tr><th>#</th><th>Step</th><th>Formula</th><th class="n">Result</th><th>Unit</th></tr>`+x.r.steps.map((s,k)=>`<tr><td>${k+1}</td><td>${esc(s.label)}</td><td><code>${esc(s.formula)}</code></td><td class="n">${s.value==null?"<i>missing</i>":fmt(s.value,5)}</td><td>${esc(s.unit)}</td></tr>`).join("")+"</table>").join("");
 // inputs
 const ser=Object.entries(T.series||{}).map(([sid,s])=>{const a=annual(s);return`<tr><td><code>${sid}</code></td><td>${esc(s.label)}<div class="small muted">Annual means: ${Object.entries(a).map(([y,o])=>`${y}: ${o.v.toFixed(2)}${o.m<12?` (${o.m} mo)`:""}`).join(" · ")}</div></td><td class="n">index</td><td><span class="pill k-sourced">Sourced fact</span></td><td><a href="${esc(s.source.url)}" target="_blank" rel="noopener">${esc(s.source.publisher)}</a><div class="small muted">${esc(s.source.data_date)} · accessed ${esc(s.source.accessed)}</div></td></tr>`}).join("");
 document.getElementById("inputs").innerHTML=`<table><tr><th>ID</th><th>Input</th><th class="n">Value (low–high)</th><th>Type</th><th>Source / basis</th></tr>`+T.inputs.map(i=>{const s=i.source||{};const ch=cur[i.id]!==i.value&&i.value!=null;
  return`<tr><td><code>${i.id}</code></td><td>${esc(i.label)}<div class="small muted">${esc(i.unit)}${i.notes?" · "+esc(i.notes):""}</div>${i.gap?`<div class="small bad">Gap: ${esc(i.gap)}</div>`:""}</td>
  <td class="n">${show(cur[i.id],i.unit)}${ch?` <span class="small muted">(default ${show(i.value,i.unit)})</span>`:""}${i.low!=null?`<div class="small muted">${show(i.low,i.unit)} – ${show(i.high,i.unit)}</div>`:""}</td>
  <td><span class="pill k-${ch?"override":i.kind}">${esc(D.kinds[ch?"override":i.kind])}</span></td>
  <td>${s.url?`<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.publisher||s.title)}</a><div class="small">${esc(s.title)}</div><div class="small muted">${esc(s.data_date||"")} · accessed ${esc(s.accessed||"")}</div>${s.quote?`<div class="small">“${esc(s.quote)}”</div>`:""}`:"<span class='muted'>No external source – labelled "+esc(D.kinds[i.kind]).toLowerCase()+"</span>"}</td></tr>`}).join("")+ser+"</table>";
 // flags
 document.getElementById("flags").innerHTML=D.flags.map(f=>`<div class="flag f-${f.level}"><b>${f.level.toUpperCase()}</b> · ${esc(f.message)}</div>`).join("")+
  (JSON.stringify(cur)!=JSON.stringify(baseVals())?`<div class="flag f-medium"><b>NOTE</b> · Assumptions changed in this page; flags above refer to the exported defaults.</div>`:"");
}
function init(){cur=baseVals();header();sliders();render();
 document.getElementById("reset").onclick=()=>{cur=baseVals();sliders();render()};
 const ex=D.explanation||"";document.getElementById("expl").innerHTML=(T.research_note?`<p class="small muted">${esc(T.research_note)}</p>`:"")+
  T.methods.map(m=>`<p><b>${esc(m.name)}.</b> ${esc(m.rationale)}</p>`).join("")+(ex?`<div style="border-top:1px solid var(--line);padding-top:8px">${esc(ex).replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/\n\n/g,"<br><br>")}</div>`:"")+
  `<p class="small muted">Evidence key: <span class="pill k-sourced">Sourced fact</span> published figure with link · <span class="pill k-derived">Derived</span> arithmetic on sourced figures · <span class="pill k-estimate">Estimate</span> secondary source or proxy · <span class="pill k-assumption">Assumption</span> analyst judgement with range · <span class="pill k-missing">Missing</span> not yet sourced.</p>`;
 document.getElementById("foot").textContent=`Generated ${D.generated} by the TAM Agent. All arithmetic comes from the template formulas, run in the Python engine and replayed in this page; no figure is produced by an AI model.`}
init();
</script></body></html>"""
