"""Sentifox dark console. Presentation depends exclusively on core/services."""
from __future__ import annotations

from html import escape
from importlib.resources import files

import streamlit as st
import streamlit.components.v1 as components

from sentifox.core.config import PLATFORMS
from sentifox.core.contracts import RunConfig
from sentifox.interfaces.visualization.console import bars, chart, graph_at, graph_html, posts_graph
from sentifox.interfaces.web.runtime import get_controller
# Finish loading pandas before the first Streamlit widget can trigger a rerun.
# A rerun during the initial data table import can otherwise see a partial module.
from sentifox.interfaces.web.swarm import dashboard as swarm_dashboard
from sentifox.services.workspace_service import WorkspaceService

PAGES = ['数据工作台', '分析洞察', '仿真实验室', '报告中心']
STATUS = {'idle': '待命', 'running': '运行中', 'completed': '已完成', 'failed': '失败', 'cancelled': '已取消'}

st.set_page_config(page_title='Sentifox · 舆情仿真控制台', page_icon='🦊', layout='wide')
st.markdown('<style>' + files('sentifox.assets').joinpath('console.css').read_text(encoding='utf-8') + '</style>', unsafe_allow_html=True)
controller = get_controller()


def empty(title: str, body: str) -> None:
    st.markdown(f'<div class="console-empty"><strong>{escape(title)}</strong><p>{escape(body)}</p></div>', unsafe_allow_html=True)


def display_graph(graph: dict, *, hour=None, selected='') -> None:
    view = graph_at(graph, hour)
    if not view['nodes']:
        empty('尚无关系网络', '完成一次数据分析或仿真后，真实的节点与关系将在这里显示。')
        return
    components.html(graph_html(view, selected), height=392, scrolling=False)
    st.caption(f"显示 {len(view['nodes'])} 个节点 · {len(view['edges'])} 条关系 · 青色用户 / 橙色事件与主题")
    if view['truncated']:
        st.warning('图形预览已截断（最多 240 个节点 / 960 条关系）；完整记录请查看运行 JSON。')


def plot(fig, key: str) -> None:
    st.plotly_chart(fig, width='stretch', key=key, config={'displayModeBar': False})


def payload_of(result) -> dict:
    if result is None:
        return {}
    return result if isinstance(result, dict) else result.to_dict()


with st.sidebar:
    st.markdown('<div class="console-brand">SENTI<span>FOX</span></div><div class="console-kicker">SOCIAL DYNAMICS / CONSOLE</div>', unsafe_allow_html=True)
    st.caption('舆情观察与认知传播实验')
    page = st.radio('工作空间', PAGES, label_visibility='collapsed', key='workspace')
    st.divider()
    mode_label = st.selectbox('运行模式', ['离线演示', '在线采集'], key='mode')
    mode = 'offline' if mode_label == '离线演示' else 'online'
    keywords_text = st.text_input('监控关键词', '品牌, 产品')
    platforms = st.multiselect('平台筛选', list(PLATFORMS), default=[])
    period = st.selectbox('时间范围', ['全部', '最近24小时', '最近3天', '最近7天', '最近30天'])
    source_label = st.selectbox('数据来源筛选', ['全部来源', '离线模拟', '真实采集', '来源未知'])
    st.caption('筛选用于存储数据视图；新运行采用平台与关键词。运行记录展示其实际配置。')
    st.divider()
    st.markdown('<div class="console-kicker">LOCAL WORKSPACE</div>', unsafe_allow_html=True)
    base_config = RunConfig(mode=mode, source='mock' if mode == 'offline' else 'live',
                            keywords=[item.strip() for item in keywords_text.replace('，', ',').split(',') if item.strip()],
                            platforms=platforms)
    st.caption(base_config.data_dir)
    if mode == 'offline':
        st.caption('离线模拟数据 · 关键词规则情感\n无需模型权重与 API 凭据')
    else:
        st.warning('在线功能需要已配置的凭据、可用适配器与网络。错误会明确显示。')

scope_meta = {'time_range': {'全部': 'all', '最近24小时': '24h', '最近3天': '3d', '最近7天': '7d', '最近30天': '30d'}[period]}
if source_label != '全部来源':
    scope_meta['source_kind'] = {'离线模拟': 'mock', '真实采集': 'live', '来源未知': 'unknown'}[source_label]
view_config = RunConfig(**{**base_config.__dict__, 'metadata': scope_meta})
workspace = WorkspaceService(view_config)
# Artifact access follows the submitted workspace, independent of later sidebar edits.
artifact_workspace = WorkspaceService(base_config)
initial_running = controller.running


def submit(config: RunConfig) -> None:
    if not controller.start(config):
        st.warning('已有任务正在运行，请等待完成或取消。')
    else:
        # The selector may already exist in this render; apply its value next rerun.
        st.session_state['_show_current_task'] = True
        st.rerun()


def task_status() -> None:
    if not controller.task_id:
        return
    st.caption(f'任务 {controller.task_id[:12]} · {STATUS.get(controller.status, controller.status)}')
    frozen = controller.config
    if frozen:
        with st.expander('任务实际参数（提交后固定）'):
            st.json(frozen.to_dict(), expanded=False)
    if controller.running:
        events = controller.events
        stage = next((event for event in reversed(events) if event.stage), None)
        progress = stage.progress if stage and stage.progress is not None else 0.0
        st.progress(max(0.0, min(1.0, progress)), text=stage.message if stage else '正在准备任务…')
        if st.button('取消运行', key='cancel_run'):
            controller.cancel()
            st.rerun()
        if any(e.event_type == 'cancel_requested' for e in events):
            st.warning('取消请求已发送；等待当前批次或仿真步安全退出。')
    elif controller.status == 'failed':
        result = payload_of(controller.result)
        details = str(controller.error) if controller.error else '; '.join(result.get('errors', []))
        st.error('运行失败：' + (details or '请查看事件日志。'))
    elif controller.status == 'cancelled':
        st.warning('任务已取消，未完成产物不可下载。')
    elif controller.status == 'completed':
        st.success('任务已完成，结果与产物已保存。')


def run_selector() -> dict:
    records = artifact_workspace.recent_runs(limit=30)
    choices = ['当前任务'] + [item['run_id'] for item in records]
    if st.session_state.pop('_show_current_task', False):
        st.session_state['run_view'] = '当前任务'
    if st.session_state.get('run_view') not in choices:
        st.session_state['run_view'] = choices[1] if records and not controller.task_id else choices[0]
    selected = st.selectbox('查看运行记录', choices, key='run_view')
    if selected != '当前任务':
        try:
            return artifact_workspace.load_run(selected)
        except (ValueError, OSError) as exc:
            st.error(f'读取运行失败：{exc}')
            return {}
    return {} if controller.running else payload_of(controller.result)


def data_desk() -> None:
    st.title('数据工作台')
    st.caption('从明确来源开始，观察采集范围、情感分布与数据质量。')
    overview = workspace.overview()
    cols = st.columns(3)
    cols[0].metric('已存储帖子', overview['total_posts'])
    cols[1].metric('当前平台', len(overview['platform_distribution']))
    cols[2].metric('预警记录', len(overview['alerts']))
    with st.form('ingest_form'):
        st.subheader('采集与分析')
        count = st.number_input('采集条数', min_value=1, max_value=2000, value=60, step=10)
        seed = st.number_input('随机种子（整数）', min_value=0, max_value=2147483647, value=42, key='data_seed')
        start = st.form_submit_button('采集并分析', type='primary', disabled=controller.running, width='stretch')
    if start:
        submit(RunConfig(**{**base_config.__dict__, 'count': int(count), 'seed': int(seed), 'simulation': False, 'steps': 0}))
    task_status()
    left, right = st.columns(2)
    with left:
        plot(bars(overview['sentiment_distribution'], '情感分布 · 关键词规则'), 'data_sentiment')
    with right:
        plot(bars(overview['platform_distribution'], '平台分布 · 当前筛选'), 'data_platforms')
    with st.expander('来源与筛选范围', expanded=False):
        st.json(overview['provenance'])
    posts = workspace.posts(limit=200)
    st.subheader('帖子记录')
    if posts:
        columns = ['publish_time', 'platform', 'author', 'content', 'sentiment_label', 'source_kind']
        st.dataframe([{key: post.get(key) for key in columns} for post in posts], hide_index=True, width='stretch')
        st.caption('最多预览 200 条；范围由侧栏筛选决定。mock = 离线模拟，unknown = 来源未记录。')
    else:
        empty('当前范围暂无数据', '点击「采集并分析」生成带来源标记的离线样本，或调整筛选范围。')
    with st.expander('数据维护'):
        confirmed = st.checkbox('确认清空当前工作区的帖子、关系、预警和运行索引')
        if st.button('清空数据', disabled=not confirmed or controller.running):
            workspace.clear_data()
            st.rerun()


def insights() -> None:
    st.title('分析洞察')
    st.caption('描述性统计、主题与关系网络；分析结果均标注其运行范围。')
    overview = workspace.overview()
    trend = overview['trend']
    plot(chart({'帖子数': [item['count'] for item in trend]}, [item['time'] for item in trend], title='发帖趋势 · 当前筛选'), 'trend')
    result = run_selector()
    analysis = result.get('analysis') or {}
    if result:
        st.caption(f"分析快照来自 {result.get('run_id')} · {STATUS.get(result.get('status'), result.get('status'))}；与侧栏的当前存储数据筛选独立。")
        with st.expander('分析快照的范围与结论'):
            st.json({'config': result.get('config'), 'scope': result.get('scope'), 'conclusions': result.get('conclusions')}, expanded=False)
    tabs = st.tabs(['主题与关键词', '关系网络 / KOL', '预警', '在线问答'])
    with tabs[0]:
        topics = analysis.get('topics', [])
        if topics:
            st.dataframe(topics, hide_index=True, width='stretch')
            st.write('关键词', analysis.get('keywords', []))
        else:
            st.info('完成分析后，主题与关键词将保存在该次运行记录中。')
    with tabs[1]:
        display_graph(posts_graph(workspace.posts(limit=1000), workspace.edges()))
        st.caption('网络基于当前筛选的已存储帖子；下方 KOL 为所选运行的 PageRank 结果。')
        if analysis.get('influencers'):
            st.dataframe(analysis['influencers'], hide_index=True, width='stretch')
        else:
            st.info('尚无所选运行的 KOL 分析。')
    with tabs[2]:
        if overview['alerts']:
            st.dataframe(overview['alerts'], hide_index=True, width='stretch')
        else:
            st.info('当前范围无可展示的预警记录。筛选视图不混入全局预警。')
    with tabs[3]:
        offline = base_config.mode == 'offline'
        if offline:
            st.info('离线模式不提供模型问答、AI 洞察或向量同步。切换在线模式并配置服务后可用；不会生成模拟回答。')
        query = st.text_input('向知识库提问', disabled=offline)
        for label, action in [('提交问题', lambda: workspace.ask(query)), ('生成 AI 洞察', workspace.insight), ('同步向量库', workspace.sync_vectors)]:
            if st.button(label, disabled=offline or controller.running):
                try:
                    st.session_state['online_response'] = action()
                except Exception as exc:
                    st.error(f'在线功能失败：{exc}')
        if not offline and st.session_state.get('online_response'):
            st.json(st.session_state['online_response'])


def lab() -> None:
    st.title('仿真实验室')
    if st.segmented_control("实验类型",["舆情传播","群体协同"],default="舆情传播",key="experiment_kind")=="群体协同":
        swarm_dashboard()
        return
    st.caption('认知 Agent · 情绪与记忆 · 讨论传播 · 时序关系 · 干预实验')
    result = run_selector()
    sim = result.get('simulation') or {}
    snapshots = sim.get('snapshots') or []
    left, center, right = st.columns([1.05, 2.35, 1.1], gap='medium')
    with left:
        st.subheader('实验参数')
        with st.form('simulation_form'):
            count = st.number_input('样本帖子数', min_value=1, max_value=2000, value=60, step=10)
            seed = st.number_input('随机种子（整数）', min_value=0, max_value=2147483647, value=42)
            nodes = st.text_input('初始感染节点 ID', help='逗号分隔；留空由服务选择。与整数随机种子不同。')
            steps = st.slider('仿真步数', 1, 100, 12)
            cognitive = st.checkbox('认知 / BDI / 情绪与记忆', value=True)
            communication = st.checkbox('Agent 讨论与通信', value=True)
            beta = st.slider('传播率 β', 0.0, 1.0, .3, .05)
            gamma = st.slider('恢复率 γ', 0.0, 1.0, .1, .05)
            intervention = st.selectbox('干预策略', ['无额外干预', '降低传播', '辟谣发布'])
            intervention_step = st.number_input('干预步', min_value=0, max_value=99, value=4)
            submitted = st.form_submit_button('开始仿真', type='primary', disabled=controller.running, width='stretch')
        if submitted:
            interventions = [] if intervention == '无额外干预' else [{'type': 'reduce_beta' if intervention == '降低传播' else 'fact_check', 'step': int(intervention_step)}]
            submit(RunConfig(**{**base_config.__dict__, 'count': int(count), 'seed': int(seed),
                                'seed_nodes': [item.strip() for item in nodes.split(',') if item.strip()], 'steps': int(steps),
                                'metadata': {'use_cognitive': cognitive, 'use_communication': communication,
                                             'beta': beta, 'gamma': gamma, 'interventions': interventions}}))
        st.caption('每次提交创建独立运行。模型为离线机制实验，结果不代表真实社会预测。')
    with center:
        st.subheader('时序关系网络')
        if len(snapshots) > 1:
            # A new run resets the slider so stale values cannot exceed the new range.
            timeline_key = 'timeline_' + str(result.get('run_id', 'none'))
            index = st.slider('时间轴 · 选择仿真快照', 0, len(snapshots) - 1, len(snapshots) - 1, key=timeline_key)
        else:
            index = 0
        snapshot = snapshots[index] if snapshots else {}
        hour = snapshot.get('hour')
        display_graph(sim.get('graph') or {}, hour=hour)
        if snapshot:
            st.caption(f"STEP {snapshot.get('step')} · HOUR {hour} · 活跃 Agent {snapshot.get('active_agents', '—')} · 新动作 {snapshot.get('new_actions', '—')}")
        st.caption('时间轴筛选已记录的实体首次出现时间与关系寿命。Agent 情绪 / BDI 为服务采样，不回推未记录状态。')
        task_status()
    with right:
        st.subheader('状态监测')
        live = next((e.data for e in reversed(controller.events) if e.event_type == 'simulation_step'), {}) if controller.running else {}
        for label, key, event_key in [('易感 S', 'susceptible_count', 'susceptible'), ('感染 I', 'infected_count', 'infected'), ('恢复 R', 'recovered_count', 'recovered')]:
            st.metric(label, live.get(event_key, snapshot.get(key, '—')))
        st.subheader('Agent 详情')
        samples = sim.get('emotion_samples') or []
        graph_entities = (sim.get('graph') or {}).get('entities', [])
        by_id = {str(item['agent_id']): item for item in samples}
        entities = {str(item.get('entity_id')): item for item in graph_entities if item.get('entity_type') in ('user', 'agent')}
        sampled_bdi = {str(item['agent_id']) for item in sim.get('bdi_samples', [])}
        ids = sorted(sampled_bdi) + sorted((set(by_id) | set(entities)) - sampled_bdi)
        if ids:
            agent_id = st.selectbox('选择 Agent', ids, format_func=lambda key: str(by_id.get(key, {}).get('agent_name') or entities.get(key, {}).get('name') or key))
            sample = by_id.get(agent_id)
            if sample:
                st.json(sample, expanded=False)
            elif agent_id in entities:
                st.json(entities[agent_id], expanded=False)
                st.caption('此 Agent 无情绪采样；不补造状态。')
            reasoning = [item for item in sim.get('bdi_samples', []) if str(item.get('agent_id')) == agent_id]
            if reasoning:
                st.caption('最近的 BDI 推理样本')
                st.json(reasoning[-3:], expanded=False)
            else:
                st.caption('此 Agent 暂无 BDI 推理样本。')
            st.caption('详情为最终 / 最近采样，不随聚合快照回放。')
        else:
            st.caption('完成仿真后选择 Agent，查看实际采样的情绪与 BDI。')
    st.divider()
    curves, logs = st.columns([1.6, 1])
    with curves:
        st.subheader('传播与群体行为曲线')
        if snapshots:
            x = [item['step'] for item in snapshots]
            plot(chart({name: [item.get(key) for item in snapshots] for name, key in [('易感 S', 'susceptible_count'), ('感染 I', 'infected_count'), ('恢复 R', 'recovered_count')]}, x, title='S / I / R · 快照计数'), 'sir')
            plot(chart({name: [item.get(key) for item in snapshots] for name, key in [('累计讨论', 'discussion_count'), ('回音室', 'echo_chamber_count'), ('极化指数', 'polarization_index')]}, x, title='讨论 / 回音室 / 极化 · 原始量纲'), 'behavior')
        else:
            empty('等待仿真快照', '尚未产生可绘制的曲线。运行中右侧显示已收到的真实步骤计数。')
    with logs:
        st.subheader('运行日志')
        events = controller.events
        if events:
            st.code('\n'.join(f'{e.timestamp[11:19]} [{e.level}] {e.stage or e.event_type} · {e.message}' for e in events[-60:]), language=None)
        else:
            st.caption('尚无任务事件。')
        for warning in result.get('warnings', [])[-5:]:
            st.warning(str(warning))
        if sim.get('bridge_nodes'):
            with st.expander('桥接节点'):
                st.dataframe(sim['bridge_nodes'], hide_index=True, width='stretch')


def reports() -> None:
    st.title('报告中心')
    st.caption('每次运行独立保存；只有完成且通过服务校验的产物可下载。')
    task_status()
    result = run_selector()
    records = artifact_workspace.recent_runs(limit=30)
    if records:
        st.dataframe([{key: row.get(key) for key in ['run_id', 'status', 'mode', 'source_kind', 'created_at']} for row in records], hide_index=True, width='stretch')
    if not result:
        empty('暂无选定报告', '完成一次分析或仿真后，可下载独立 HTML 报告与完整 JSON 记录。')
        return
    st.caption(f"运行 {result.get('run_id')} · {STATUS.get(result.get('status'), result.get('status'))}")
    if result.get('status') != 'completed':
        st.warning('此任务未成功完成，报告下载不可用。')
        return
    saved_config = result.get('config') or {}
    access = WorkspaceService(RunConfig(**{key: value for key, value in saved_config.items() if key in RunConfig.__dataclass_fields__}))
    for name, label, mime in [('report.html', '下载 HTML 报告', 'text/html'), ('run.json', '下载运行 JSON', 'application/json')]:
        try:
            artifact = access.report_artifact(result['run_id'], name)
            st.download_button(label, artifact.read_bytes(), file_name=f"{result['run_id']}-{name}", mime=mime, width='stretch')
        except (ValueError, OSError) as exc:
            st.warning(f'{label}暂不可用：{exc}')
    st.subheader('报告预览')
    # Render structured fields with Streamlit escaping, never execute stored report HTML.
    for conclusion in result.get('conclusions', []):
        st.text(str(conclusion))
    with st.expander('范围、来源与实际参数', expanded=True):
        st.json({'scope': result.get('scope'), 'provenance': result.get('provenance'), 'config': saved_config}, expanded=False)
    with st.expander('运行清单'):
        st.json(result.get('manifest', {}), expanded=False)


@st.fragment(run_every=1.0 if initial_running else None)
def render_workspace() -> None:
    controller.poll()
    # Stop automatic refresh once terminal state is published, updating disabled forms too.
    if initial_running and not controller.running:
        st.rerun()
    st.markdown('<div class="console-kicker">OBSERVE / EXPLORE / SIMULATE</div>', unsafe_allow_html=True)
    actual = controller.config or base_config
    source = '离线模拟 / mock' if actual.source == 'mock' else '在线采集 / live'
    st.markdown(f'<div class="console-top"><span class="console-chip cyan">{escape(actual.mode.upper())}</span>'
                f'<span class="console-chip">{escape(source)}</span><span class="console-chip">情感：关键词规则</span>'
                f'<span class="console-chip orange">{escape(STATUS.get(controller.status, controller.status))}</span></div>', unsafe_allow_html=True)
    try:
        {PAGES[0]: data_desk, PAGES[1]: insights, PAGES[2]: lab, PAGES[3]: reports}[page]()
    except Exception as exc:
        st.error(f'工作区读取失败：{exc}')
        if controller.running:
            task_status()


render_workspace()
