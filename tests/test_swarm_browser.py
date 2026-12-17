"""Smoke the opt-in cooperation console in a real browser, with no network access."""
import pytest
from test_browser import browser_run, navigate, assert_fits, no_remote

pytestmark = pytest.mark.browser


def test_swarm_console(browser_run):
    from playwright.sync_api import sync_playwright
    executable = str(browser_run["executable"])
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=executable, headless=True)
        try:
            context = b.new_context(viewport={"width":1440,"height":1000})
            remote = no_remote(context)
            page = context.new_page()
            page.set_default_timeout(90000)
            page.goto(browser_run['url'])
            page.get_by_role("heading",name="数据工作台",exact=True).wait_for()
            navigate(page,"仿真实验室")
            page.get_by_text("群体协同",exact=True).first.click()
            page.get_by_role("button",name="运行群体实验").click()
            page.get_by_role("tab",name="Replay · 回放").click()
            page.get_by_text("回放时间轴",exact=True).first.wait_for()
            assert_fits(page)
            page.get_by_role("tab",name="World · 世界").click()
            page.get_by_text("个体 ID",exact=True).first.wait_for()
            assert not page.get_by_test_id("stException").count()
            assert not remote
        finally:
            b.close()

