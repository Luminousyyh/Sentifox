"""Local, display-only projections of service results; no simulation computation."""
from __future__ import annotations

from functools import lru_cache
from html import escape
from importlib.resources import files
from typing import Any

import plotly.graph_objects as go

from sentifox.core.serialization import safe_script_json

CYAN = '#43d6db'
ORANGE = '#ff914d'
COLORS = [CYAN, ORANGE, '#8996ad', '#bc9dff', '#ffd176']


def chart(series: dict[str, list], x: list, *, title: str = '', y_title: str = '') -> go.Figure:
    fig = go.Figure()
    for index, (name, values) in enumerate(series.items()):
        fig.add_trace(go.Scatter(x=x, y=values, name=name, mode='lines+markers',
                                line={'color': COLORS[index % len(COLORS)], 'width': 2},
                                marker={'size': 4}))
    return theme(fig, title, y_title)


def bars(data: dict, title: str) -> go.Figure:
    return theme(go.Figure(go.Bar(x=list(data), y=list(data.values()), marker_color=COLORS)), title)


def theme(fig: go.Figure, title: str = '', y_title: str = '') -> go.Figure:
    fig.update_layout(template='plotly_dark', paper_bgcolor='#171d28', plot_bgcolor='#171d28',
                      font={'family': 'Segoe UI, Microsoft YaHei, sans-serif', 'color': '#cbd4e4'},
                      title={'text': title, 'font': {'size': 14}}, height=265,
                      margin={'l': 16, 'r': 16, 't': 38, 'b': 16},
                      legend={'orientation': 'h', 'y': 1.12}, yaxis_title=y_title,
                      xaxis={'gridcolor': '#263143'}, yaxis={'gridcolor': '#263143'})
    return fig


def posts_graph(posts: list[dict], edges: list[dict]) -> dict:
    nodes = {}
    for post in posts:
        node_id = str(post.get('author_id') or post.get('author') or post.get('post_id'))
        nodes[node_id] = {'entity_id': node_id, 'name': str(post.get('author') or node_id),
                          'entity_type': 'user', 'properties': {'platform': post.get('platform')}}
    return {'entities': list(nodes.values()), 'relations': edges}


def graph_at(graph: dict, hour: int | None = None, *, limit: int = 240) -> dict:
    """Show recorded entity/relation lifetimes; never infer per-agent S/I/R history."""
    entities = graph.get('entities', graph.get('nodes', []))
    nodes = []
    for item in entities:
        if hour is not None and float(item.get('first_seen', 0)) > hour:
            continue
        node_id = str(item.get('entity_id', item.get('id', '')))
        label = str(item.get('name') or item.get('label') or node_id)
        kind = str(item.get('entity_type', 'user'))
        nodes.append({'id': node_id, 'label': label[:24], 'title': escape(label + ' · ' + kind),
                      'color': CYAN if kind in ('user', 'agent', 'person') else ORANGE,
                      'shape': 'dot' if kind in ('user', 'agent', 'person') else 'diamond', 'size': 10})
    total = len(nodes)
    nodes = nodes[:limit]
    ids = {item['id'] for item in nodes}
    edges = []
    for item in graph.get('relations', graph.get('edges', [])):
        source = str(item.get('source_id', item.get('from', '')))
        target = str(item.get('target_id', item.get('to', '')))
        if source not in ids or target not in ids:
            continue
        expiry = item.get('expires_at')
        if hour is not None and (float(item.get('created_at', 0)) > hour or
                                 (expiry is not None and float(expiry) <= hour)):
            continue
        edges.append({'from': source, 'to': target, 'title': escape(str(item.get('relation_type', 'relation')))})
    return {'nodes': nodes, 'edges': edges[:limit * 4],
            'truncated': bool(graph.get('truncated')) or total > limit or len(edges) > limit * 4}


@lru_cache(maxsize=1)
def _vis_js() -> str:
    return files('sentifox.assets').joinpath('lib/vis-9.1.2/vis-network.min.js').read_text(encoding='utf-8')


def graph_html(view: dict, selected: str = '') -> str:
    payload = safe_script_json({'nodes': view['nodes'], 'edges': view['edges'], 'selected': selected})
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{margin:0;background:#111722;color:#cbd4e4;font:12px system-ui;overflow:hidden}
#network{height:350px;width:100%}#hint{padding:9px 14px;color:#95a6bf}
.vis-tooltip{background:#202b3c!important;color:#e4edf9!important;border:1px solid #435269!important;
font:12px system-ui!important;max-width:240px;white-space:normal!important}</style></head><body>
<div id="network" role="img" aria-label="本地关系网络，可缩放、拖动并选择节点"></div>
<div id="hint">拖动平移 · 滚轮缩放 · 选择节点查看名称</div><script>''' + _vis_js() + '''</script>
<script id="graph-data" type="application/json">''' + payload + '''</script><script>
const payload=JSON.parse(document.getElementById('graph-data').textContent);
const network=new vis.Network(document.getElementById('network'),{nodes:new vis.DataSet(payload.nodes),
edges:new vis.DataSet(payload.edges)},{layout:{randomSeed:42,improvedLayout:false},
physics:{enabled:payload.nodes.length<160,stabilization:{iterations:65}},
nodes:{font:{color:'#cbd4e4',size:11},borderWidth:1},edges:{color:{color:'#34465d',highlight:'#ff914d'},
width:1,arrows:{to:{enabled:true,scaleFactor:.35}},smooth:false},
interaction:{hover:true,tooltipDelay:100,hideEdgesOnDrag:true}});
network.once('stabilizationIterationsDone',()=>network.setOptions({physics:false}));
if(payload.selected)network.selectNodes([payload.selected].filter(id=>payload.nodes.some(n=>n.id===id)));
network.on('selectNode',e=>{const n=payload.nodes.find(n=>n.id===e.nodes[0]);
document.getElementById('hint').textContent=n ? n.label+' · '+n.id : '选择节点';});
</script></body></html>'''
