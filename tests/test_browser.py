"""Real offline Streamlit/Chromium acceptance. Uses installed browsers only."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

pytestmark = pytest.mark.browser
ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / '.test-artifacts/screenshots'


def chromium_path():
    explicit = os.environ.get('SENTIFOX_CHROMIUM_EXECUTABLE')
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            pytest.fail(f'SENTIFOX_CHROMIUM_EXECUTABLE does not exist: {path}')
        return path
    cache = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'ms-playwright'
    candidates = sorted(cache.glob('chromium-*/chrome-win64/chrome.exe'),
                        key=lambda item: int(item.parents[1].name.split('-')[-1]), reverse=True)
    if candidates:
        return candidates[0]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        installed = Path(playwright.chromium.executable_path)
    if installed.is_file():
        return installed
    pytest.skip('No installed Chromium; set SENTIFOX_CHROMIUM_EXECUTABLE (no download attempted)')


@pytest.fixture(scope='module')
def browser_run(tmp_path_factory):
    pytest.importorskip('streamlit')
    pytest.importorskip('playwright.sync_api')
    executable = chromium_path()
    from sentifox.core.contracts import RunConfig
    from sentifox.services.pipeline_service import PipelineService
    from sentifox.services.workspace_service import WorkspaceService
    data = tmp_path_factory.mktemp('browser-workspace')
    config = RunConfig(data_dir=str(data), count=24, steps=8, seed=42,
                       metadata={'use_cognitive': True, 'use_communication': True, 'beta': .3, 'gamma': .1})
    result = PipelineService().run(config)
    assert result.completed, result.errors
    assert result.simulation.emotion_samples
    assert result.simulation.bdi_samples
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env.update(PYTHONPATH=str(ROOT / 'src'), PYTHONIOENCODING='utf-8', SENTIFOX_DATA_DIR=str(data))
    log = (data / 'streamlit.log').open('w', encoding='utf-8')
    process = subprocess.Popen(
        [sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'src/sentifox/interfaces/web/app.py'),
         '--server.address', '127.0.0.1', '--server.port', str(port), '--server.headless', 'true',
         '--server.fileWatcherType', 'none', '--browser.gatherUsageStats', 'false'],
        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail((data / 'streamlit.log').read_text(encoding='utf-8'))
            try:
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
                conn.request('GET', '/_stcore/health')
                if conn.getresponse().status == 200:
                    break
            except OSError:
                pass
            finally:
                conn.close()
            time.sleep(.1)
        else:
            pytest.fail('Local Streamlit did not become healthy within 40 seconds')
        SHOTS.mkdir(parents=True, exist_ok=True)
        yield {'url': f'http://127.0.0.1:{port}', 'executable': executable, 'result': result,
               'config': config, 'workspace': WorkspaceService(config), 'data': data}
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()


def no_remote(context):
    remote = []

    def route_request(route):
        parsed = urlparse(route.request.url)
        if parsed.scheme in {'http', 'https'} and parsed.hostname not in {'localhost', '127.0.0.1'}:
            remote.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    context.route('**/*', route_request)
    return remote


def graph_canvas(page):
    from playwright.sync_api import Error as PlaywrightError

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        for frame in page.frames:
            if frame == page.main_frame or frame.is_detached():
                continue
            # Streamlit can replace the previous graph as we change views.
            # Poll the current frames, keeping the visible-canvas requirement.
            try:
                canvas = frame.locator('#network canvas').first
                if canvas.is_visible() and not frame.is_detached():
                    return canvas
            except PlaywrightError as exc:
                if not frame.is_detached() and 'frame was detached' not in str(exc).lower():
                    raise
        page.wait_for_timeout(250)
    raise AssertionError('local graph iframe did not mount')


def navigate(page, name):
    nav = page.get_by_test_id('stSidebar').get_by_text(name, exact=True)
    nav.evaluate("(e) => (e.closest('label') || e).click()")
    page.get_by_role('heading', name=name, exact=True).wait_for()
    page.get_by_test_id('stException').wait_for(state='detached')
    # Keep the actual workspace error available in CI, including errors surfaced
    # between two Streamlit reruns. A count alone hides the failing operation.
    errors = page.get_by_test_id('stAlert').filter(has_text='工作区读取失败')
    assert errors.count() == 0, errors.all_inner_texts()


def screenshot(page, name):
    # Wait for local charts/table/graph mounts so images cannot capture placeholders.
    # Streamlit may retain skeleton nodes inside lazy tables; known content and
    # mounted graphs are the stable readiness signal for screenshot capture.
    page.wait_for_timeout(750)
    for chart in page.get_by_test_id('stPlotlyChart').all():
        if chart.is_visible():
            chart.locator('.main-svg').first.wait_for()
    page.screenshot(path=str(SHOTS / name), full_page=True, animations='disabled')


def assert_fits(page):
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    main = page.get_by_test_id('stMain')
    assert main.evaluate('(e) => e.scrollWidth <= e.clientWidth + 1')


def test_console_desktop_mobile_and_real_downloads(browser_run):
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(browser_run['executable']), headless=True)
        try:
            context = browser.new_context(viewport={'width': 1600, 'height': 1050}, device_scale_factor=1)
            remote = no_remote(context)
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(browser_run['url'])
            page.get_by_role('heading', name='数据工作台', exact=True).wait_for()
            expect(page.get_by_test_id('stMetric').filter(has_text='已存储帖子')).to_contain_text('24')
            assert_fits(page)
            screenshot(page, 'console-desktop-data.png')
            navigate(page, '分析洞察')
            page.get_by_role('tab', name='在线问答', exact=True).click()
            expect(page.get_by_role('button', name='提交问题', exact=True)).to_be_disabled()
            page.get_by_role('tab', name='关系网络 / KOL', exact=True).click()
            graph_canvas(page)
            screenshot(page, 'console-desktop-insights.png')
            navigate(page, '仿真实验室')
            graph_canvas(page)
            expect(page.get_by_test_id('stMetric').filter(has_text='感染 I')).to_contain_text(
                str(browser_run['result'].simulation.snapshots[-1]['infected_count']))
            timeline = page.get_by_test_id('stSlider').filter(has_text='时间轴').get_by_role('slider')
            timeline.focus()
            timeline.press('Home')
            expect(page.get_by_text('STEP 0', exact=False)).to_be_visible()
            timeline.press('End')
            expect(page.get_by_text('最近的 BDI 推理样本', exact=True)).to_be_visible()
            assert_fits(page)
            screenshot(page, 'console-desktop-lab.png')
            navigate(page, '报告中心')
            with page.expect_download() as download_event:
                page.get_by_role('button', name='下载运行 JSON', exact=True).click()
            downloaded = json.loads(Path(download_event.value.path()).read_text(encoding='utf-8'))
            assert downloaded['run_id'] == browser_run['result'].run_id
            assert downloaded['status'] == 'completed'
            assert downloaded['simulation']['bdi_samples']
            with page.expect_download() as html_download:
                page.get_by_role('button', name='下载 HTML 报告', exact=True).click()
            report_page = context.new_page()
            report_page.goto(Path(html_download.value.path()).as_uri())
            assert report_page.evaluate('window.PWNED === undefined')
            report_page.close()
            assert_fits(page)
            screenshot(page, 'console-desktop-reports.png')
            mobile = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=1,
                                         is_mobile=True, has_touch=True)
            remote_mobile = no_remote(mobile)
            phone = mobile.new_page()
            phone.on('pageerror', lambda error: errors.append(str(error)))
            phone.goto(browser_run['url'])
            phone.get_by_role('heading', name='数据工作台', exact=True).wait_for()
            navigate(phone, '仿真实验室')
            collapse = phone.get_by_role('button', name='Collapse sidebar', exact=True)
            if collapse.count() and collapse.first.is_visible():
                collapse.first.click()
            graph_canvas(phone)
            expect(phone.get_by_text('最近的 BDI 推理样本', exact=True)).to_be_visible()
            assert_fits(phone)
            screenshot(phone, 'console-mobile-lab.png')
            assert not remote + remote_mobile, remote + remote_mobile
            assert not errors, errors
            evidence = {'run_id': downloaded['run_id'], 'status': downloaded['status'],
                        'data_dir': str(browser_run['data']), 'posts': 24,
                        'snapshot_count': len(downloaded['simulation']['snapshots']),
                        'emotion_samples': len(downloaded['simulation']['emotion_samples']),
                        'bdi_samples': len(downloaded['simulation']['bdi_samples']),
                        'chromium': str(browser_run['executable']), 'remote_requests': remote + remote_mobile,
                        'page_errors': errors}
            (SHOTS / 'console-evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
        finally:
            browser.close()


def test_malicious_legacy_report_is_inert_in_browser(browser_run):
    from playwright.sync_api import sync_playwright
    from sentifox.simulation.simulation_report import generate_simulation_report
    evil = '</script><img src=x onerror="window.PWNED=1">'
    output = generate_simulation_report(
        SimpleNamespace(timeline=[], agent_logs={evil: []}, events=[], final_graph_stats={}, interventions_applied=[]),
        {'entities': [{'entity_id': 'a', 'name': evil}], 'relations': []},
        cognitive_data={'bdi_samples': [{'agent_name': evil, 'reasoning': [evil]}]},
        output_path=str(browser_run['data'] / 'malicious-legacy.html'))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(browser_run['executable']), headless=True)
        try:
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            remote = no_remote(context)
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(Path(output).as_uri())
            page.locator('#bdi li').wait_for()
            assert json.loads(page.locator('#bdi li').inner_text())['agent_name'] == evil
            assert page.evaluate('window.PWNED === undefined')
            assert page.locator('img').count() == 0
            assert not remote, remote
            assert not errors, errors
            page.screenshot(path=str(SHOTS / 'report-malicious-desktop.png'), full_page=True)
            page.set_viewport_size({'width': 390, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
            page.screenshot(path=str(SHOTS / 'report-malicious-mobile.png'), full_page=True)
        finally:
            browser.close()
