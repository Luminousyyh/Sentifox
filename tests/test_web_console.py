"""Offline UI contracts against real service results and controlled task boundaries."""
from __future__ import annotations

import ast
import threading
import time
from pathlib import Path

import pytest
pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from sentifox.core.contracts import RunConfig, RunEvent
from sentifox.services.task_controller import TaskController

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'src/sentifox/interfaces/web/app.py'
pytestmark = pytest.mark.web


def wait_idle(controller):
    deadline = time.monotonic() + 20
    while controller.running and time.monotonic() < deadline:
        time.sleep(.01)
    assert not controller.running


@pytest.fixture
def console(tmp_path, monkeypatch):
    from sentifox.interfaces.web import runtime
    controller = TaskController()
    monkeypatch.setenv('SENTIFOX_DATA_DIR', str(tmp_path / 'workspace'))
    monkeypatch.setattr(runtime, 'get_controller', lambda: controller)
    yield controller, tmp_path / 'workspace'
    controller.cancel()
    wait_idle(controller)


def open_app(page='数据工作台'):
    app = AppTest.from_file(str(APP)).run(timeout=30)
    if page != '数据工作台':
        app.sidebar.radio[0].set_value(page).run(timeout=30)
    assert not app.exception
    assert not app.error, [item.value for item in app.error]
    return app


def button(app, label):
    return next(item for item in app.button if item.label == label)


def test_empty_console_is_offline_and_does_not_create_storage(console):
    _, folder = console
    app = open_app()
    assert any('console-brand' in item.value and 'FOX' in item.value for item in app.markdown)
    assert app.sidebar.radio[0].options == ['数据工作台', '分析洞察', '仿真实验室', '报告中心']
    for page in ['分析洞察', '仿真实验室', '报告中心', '数据工作台']:
        app.sidebar.radio[0].set_value(page).run(timeout=30)
        assert not app.exception
        assert not app.error
    assert not folder.exists()
    app.sidebar.radio[0].set_value('分析洞察').run(timeout=30)
    for label in ['提交问题', '生成 AI 洞察', '同步向量库']:
        assert button(app, label).disabled
    assert not app.get('download_button')


def test_lab_submit_survives_reruns_and_cancel(console):
    controller, _ = console
    entered = threading.Event()
    configs = []

    def runner(config, *, cancel, on_event):
        configs.append(config)
        on_event(RunEvent('simulation_step', stage='simulate', step=1,
                          data={'susceptible': 7, 'infected': 2, 'recovered': 1}))
        entered.set()
        assert cancel.wait(15)
        cancel.raise_if_cancelled()

    controller._runner = runner
    app = open_app('仿真实验室')
    next(item for item in app.number_input if item.label == '随机种子（整数）').set_value(17)
    next(item for item in app.text_input if item.label == '初始感染节点 ID').set_value('agent-a,agent-b')
    next(item for item in app.selectbox if item.label == '干预策略').set_value('降低传播')
    button(app, '开始仿真').click().run(timeout=30)
    assert entered.wait(5)
    identity = controller.task_id
    assert not app.exception
    assert not app.error, [item.value for item in app.error]
    assert button(app, '开始仿真').disabled
    assert {item.label: item.value for item in app.metric} == {'易感 S': '7', '感染 I': '2', '恢复 R': '1'}
    app.sidebar.text_input[0].set_value('修改后的侧栏关键词').run(timeout=30)
    assert controller.task_id == identity
    assert len(configs) == 1
    assert configs[0].seed == 17
    assert configs[0].seed_nodes == ['agent-a', 'agent-b']
    assert configs[0].metadata['use_cognitive'] is True
    assert configs[0].metadata['interventions'] == [{'type': 'reduce_beta', 'step': 4}]
    assert configs[0].keywords == ['品牌', '产品']
    button(app, '取消运行').click().run(timeout=30)
    wait_idle(controller)
    app.run(timeout=30)
    assert controller.status == 'cancelled'
    assert not app.exception
    assert not button(app, '开始仿真').disabled
    app.sidebar.radio[0].set_value('报告中心').run(timeout=30)
    assert not app.get('download_button')
    assert any('取消' in item.value for item in app.warning)


def test_failure_is_visible_and_has_no_downloads(console):
    controller, _ = console

    def broken(config, *, cancel, on_event):
        raise ValueError('可定位的离线测试故障')

    controller._runner = broken
    app = open_app()
    button(app, '采集并分析').click().run(timeout=30)
    wait_idle(controller)
    app.run(timeout=30)
    assert not app.exception
    assert any('可定位的离线测试故障' in item.value for item in app.error)
    assert not button(app, '采集并分析').disabled
    app.sidebar.radio[0].set_value('报告中心').run(timeout=30)
    assert not app.get('download_button')


def test_real_completed_run_all_workspaces_and_downloads(console):
    controller, folder = console
    app = open_app()
    next(item for item in app.number_input if item.label == '采集条数').set_value(12)
    button(app, '采集并分析').click().run(timeout=30)
    wait_idle(controller)
    app.run(timeout=30)
    assert controller.status == 'completed', str(controller.error)
    assert not app.exception
    assert not app.error
    assert next(item for item in app.metric if item.label == '已存储帖子').value == '12'
    # A second actual run exercises all cognitive and graph views, including timeline replay.
    assert controller.start(RunConfig(data_dir=str(folder), count=12, steps=5))
    wait_idle(controller)
    assert controller.status == 'completed', str(controller.error)
    payload = controller.result.to_dict()
    assert payload['simulation']['emotion_samples']
    assert payload['simulation']['bdi_samples']
    app.sidebar.radio[0].set_value('仿真实验室').run(timeout=30)
    assert not app.exception
    assert not app.error
    latest = payload['simulation']['snapshots'][-1]
    metrics = {item.label: item.value for item in app.metric}
    assert metrics['感染 I'] == str(latest['infected_count'])
    timeline = next(item for item in app.slider if item.label.startswith('时间轴'))
    timeline.set_value(0).run(timeout=30)
    assert next(item for item in app.metric if item.label == '感染 I').value == str(payload['simulation']['snapshots'][0]['infected_count'])
    assert any('最近的 BDI' in item.value for item in app.caption)
    app.sidebar.radio[0].set_value('分析洞察').run(timeout=30)
    assert not app.exception
    assert not app.error
    app.sidebar.radio[0].set_value('报告中心').run(timeout=30)
    assert not app.exception
    assert not app.error
    downloads = app.get('download_button')
    assert len(downloads) == 2
    assert all(not item.proto.disabled for item in downloads)


def test_saved_run_opens_after_controller_restart(console, monkeypatch):
    controller, folder = console
    assert controller.start(RunConfig(data_dir=str(folder), count=8, steps=3))
    wait_idle(controller)
    assert controller.status == 'completed', str(controller.error)
    from sentifox.interfaces.web import runtime
    monkeypatch.setattr(runtime, 'get_controller', lambda: TaskController())
    app = open_app('报告中心')
    assert len(app.get('download_button')) == 2
    app.sidebar.radio[0].set_value('仿真实验室').run(timeout=30)
    assert not app.exception
    assert any(item.label == '感染 I' and item.value != '—' for item in app.metric)


def test_ui_has_no_adapter_or_algorithm_imports():
    for scope in ['web', 'visualization']:
        for path in (ROOT / 'src/sentifox/interfaces' / scope).glob('*.py'):
            if scope == 'visualization' and path.name != 'console.py':
                continue  # Legacy rendering modules are outside the console import graph.
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                modules = ([item.name for item in node.names] if isinstance(node, ast.Import)
                           else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
                assert not any(module.startswith(('sentifox.adapters', 'sentifox.analysis', 'sentifox.simulation'))
                               or module.split('.')[0] in {'sqlite3', 'requests', 'httpx', 'openai', 'chromadb'}
                               for module in modules), str(path)


def test_graph_script_context_and_time_filter():
    from sentifox.interfaces.visualization.console import graph_html, graph_at
    graph = {'entities': [
        {'entity_id': 'a', 'name': '</script><img src=x onerror=alert(1)>', 'first_seen': 0},
        {'entity_id': 'b', 'name': 'later', 'first_seen': 3},
    ], 'relations': [{'source_id': 'a', 'target_id': 'b', 'created_at': 3, 'expires_at': 5}]}
    assert len(graph_at(graph, 0)['nodes']) == 1
    assert not graph_at(graph, 0)['edges']
    assert graph_at(graph, 3)['edges']
    assert not graph_at(graph, 5)['edges']
    doc = graph_html(graph_at(graph, 3), selected='a')
    assert '</script><img' not in doc
    assert r'<' in doc
    assert 'src="https://' not in doc
    assert 'cdn.' not in doc
    assert 'new vis.Network' in doc
