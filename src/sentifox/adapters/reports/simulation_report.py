"""Self-contained, safe legacy simulation export without external assets."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sentifox.core.serialization import atomic_write_text, jsonable, safe_script_json


def generate_simulation_report(result, temporal_graph_data, cognitive_data=None, output_path=None, simulator=None) -> str:
    if not isinstance(temporal_graph_data, dict):
        raise ValueError("temporal_graph_data must be a graph dictionary")
    cognitive = dict(cognitive_data or {})
    if simulator is not None:
        cognitive.setdefault("emotion_samples", [
            {"agent_id": aid, "agent_name": simulator.agents[aid].name, **agent.emotion.to_dict()}
            for aid, agent in sorted(simulator.cognitive_agents.items())
        ])
        cognitive.setdefault("bdi_samples", [
            {"agent_id": aid, "agent_name": simulator.agents[aid].name, **entry}
            for aid, agent in sorted(simulator.cognitive_agents.items())
            for entry in agent.reasoning_log[-3:]
        ])
    timeline = []
    for snapshot in result.timeline:
        item = jsonable(snapshot)
        timeline.append({**item, "infected": item.get("infected_count", 0),
                         "susceptible": item.get("susceptible_count", 0),
                         "recovered": item.get("recovered_count", 0)})
    interventions = [event for event in result.events if event.get("type") == "intervention"]
    path = Path(output_path or f"sentifox_simulation_report_{datetime.now():%Y%m%d_%H%M%S_%f}.html").expanduser().resolve()
    atomic_write_text(path, _build_html(timeline, temporal_graph_data, interventions, result, cognitive))
    return str(path)


def _build_html(timeline_data, graph_data, interventions, result, cognitive_data, dynamic_graph_path=None):
    cognitive_data = dict(cognitive_data or {})
    cognitive_data.setdefault("emotion_samples", cognitive_data.get("emotional_states", []))
    cognitive_data.setdefault("bdi_samples", cognitive_data.get("bdi_chains", []))
    payload = {"timeline": timeline_data, "graph": graph_data,
               "interventions": interventions, "cognitive": cognitive_data,
               "agent_logs": jsonable(result.agent_logs), "events": jsonable(result.events),
               "stats": jsonable(result.final_graph_stats),
               "applied": jsonable(result.interventions_applied)}
    return _HTML.replace("__PAYLOAD__", safe_script_json(payload))


_HTML = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sentifox · 仿真实验报告</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#10141c;color:#d9e2ef;font:15px system-ui,"Microsoft YaHei",sans-serif}main{max-width:1200px;margin:auto;padding:28px}h1{font-size:26px}h2{font-size:18px;color:#ff914d}p{color:#aebbd0;line-height:1.6}.grid{display:grid;grid-template-columns:2fr 1fr;gap:18px}.panel{padding:18px;background:#171d28;border:1px solid #293446;border-radius:10px;min-width:0;margin:16px 0}.metrics{display:flex;gap:26px;flex-wrap:wrap}.value{color:#43d6db;font-size:25px}svg{display:block;width:100%;height:auto}label{display:block}input{width:100%;accent-color:#ff914d}select{max-width:100%;padding:8px;background:#202938;color:inherit}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}details{margin:12px 0}ul{padding-left:22px}li{margin:10px 0;overflow-wrap:anywhere}@media(max-width:720px){main{padding:14px}.grid{grid-template-columns:1fr}.metrics{gap:18px}}
</style></head><body><main>
<header><h1>🦊 Sentifox · 仿真实验报告</h1><p>记录的传播轨迹、时态关系、认知状态与干预。此报告用于仿真研究与演示，不构成真实舆情预测或外部有效性验证。全部内容可离线查看。</p></header>
<section class="panel"><label for="step">回放时间步 <strong id="step-label"></strong></label><input id="step" type="range" min="0" max="0" value="0"><div class="metrics" id="metrics" aria-live="polite"></div></section>
<div class="grid"><section class="panel"><h2>时态关系图谱</h2><svg id="graph" viewBox="0 0 760 430" role="img" aria-label="当前步记录的关系网络"></svg><p id="graph-scope"></p></section><section class="panel"><h2>Agent 行为日志</h2><label for="agent">选择 Agent</label><select id="agent"></select><pre id="agent-detail"></pre></section></div>
<section class="panel"><h2>传播曲线</h2><svg id="curve" viewBox="0 0 1000 230" role="img" aria-label="感染、易感和恢复数量曲线"></svg><p>橙色：感染 · 青色：易感 · 灰色：恢复</p></section>
<section class="panel"><h2>认知与情绪（记录样本）</h2><p>以下展示运行记录中的最后可用样本；未记录的中间状态不会补造。</p><details open><summary>情绪状态</summary><ul id="emotions"></ul></details><details open><summary>BDI 决策链</summary><ul id="bdi"></ul></details></section>
<section class="panel"><h2>干预与图谱统计</h2><pre id="interventions"></pre><details><summary>最终图谱统计</summary><pre id="stats"></pre></details><details><summary>完整运行事件</summary><pre id="events"></pre></details></section>
<script id="run-data" type="application/json">__PAYLOAD__</script>
<script>
'use strict';
const data=JSON.parse(document.getElementById('run-data').textContent),timeline=data.timeline||[],slider=document.getElementById('step'),NS='http://www.w3.org/2000/svg';
function text(id,value){document.getElementById(id).textContent=value;}
function el(tag,attrs,parent,label){const node=document.createElementNS(NS,tag);for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);if(label!==undefined)node.textContent=label;parent.appendChild(node);return node;}
function list(id,values){const node=document.getElementById(id);node.replaceChildren();for(const value of values){const item=document.createElement('li');item.textContent=typeof value==='string'?value:JSON.stringify(value);node.appendChild(item);}if(!values.length){const item=document.createElement('li');item.textContent='没有可用记录';node.appendChild(item);}}
function render(){const index=Number(slider.value),s=timeline[index]||{},step=s.step??index;text('step-label',timeline.length?String(step):'无快照');const m=document.getElementById('metrics');m.replaceChildren();for(const [label,key] of [['感染','infected'],['易感','susceptible'],['恢复','recovered']]){const cell=document.createElement('div'),value=document.createElement('div');cell.textContent=label;value.className='value';value.textContent=String(s[key]??s[key+'_count']??0);cell.appendChild(value);m.appendChild(cell);}
const svg=document.getElementById('graph');svg.replaceChildren();const all=(data.graph.entities||data.graph.nodes||[]).filter(n=>(n.first_seen??0)<=step),nodes=all.slice(0,160),ids=new Map();nodes.forEach((node,i)=>{const a=2*Math.PI*i/Math.max(1,nodes.length),point=[380+Math.cos(a)*300,215+Math.sin(a)*170];ids.set(String(node.entity_id??node.id),point);});let count=0;for(const edge of data.graph.relations||data.graph.edges||[]){const a=ids.get(String(edge.source_id??edge.from)),b=ids.get(String(edge.target_id??edge.to));if(!a||!b||(edge.created_at??0)>step||(edge.expires_at!=null&&edge.expires_at<=step))continue;el('line',{x1:a[0],y1:a[1],x2:b[0],y2:b[1],stroke:'#34445c','stroke-width':1},svg);count++;}for(const node of nodes){const p=ids.get(String(node.entity_id??node.id)),circle=el('circle',{cx:p[0],cy:p[1],r:6,fill:(['user','agent','person'].includes(node.entity_type)?'#43d6db':'#ff914d')},svg);el('title',{},circle,String(node.name??node.id??node.entity_id));if(nodes.length<=35)el('text',{x:p[0]+8,y:p[1]+4,fill:'#cbd4e4','font-size':11},svg,String(node.name??node.entity_id).slice(0,14));}text('graph-scope',`${nodes.length} / ${all.length} 个节点，${count} 条当前关系。图形最多展示160个节点；颜色仅区分节点类型。`);}
slider.max=String(Math.max(0,timeline.length-1));slider.value=slider.max;slider.disabled=!timeline.length;slider.addEventListener('input',render);render();
const curve=document.getElementById('curve'),max=Math.max(1,...timeline.flatMap(s=>[s.infected??s.infected_count??0,s.susceptible??s.susceptible_count??0,s.recovered??s.recovered_count??0]));for(const [key,color] of [['infected','#ff914d'],['susceptible','#43d6db'],['recovered','#8996ad']]){const points=timeline.map((s,i)=>`${20+i*960/Math.max(1,timeline.length-1)},${210-190*(s[key]??s[key+'_count']??0)/max}`).join(' ');el('polyline',{points,fill:'none',stroke:color,'stroke-width':3},curve);}
const select=document.getElementById('agent');for(const id of Object.keys(data.agent_logs||{})){const option=document.createElement('option');option.value=id;option.textContent=id;select.appendChild(option);}function showAgent(){text('agent-detail',JSON.stringify((data.agent_logs||{})[select.value]||[],null,2));}select.addEventListener('change',showAgent);showAgent();
list('emotions',data.cognitive.emotion_samples||[]);list('bdi',data.cognitive.bdi_samples||[]);text('interventions',JSON.stringify({events:data.interventions,applied:data.applied},null,2));text('stats',JSON.stringify(data.stats,null,2));text('events',JSON.stringify(data.events,null,2));
</script></main></body></html>'''
