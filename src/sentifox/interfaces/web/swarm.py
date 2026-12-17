"""Cooperation workspace. Network use is opt-in through the CLI only."""

from __future__ import annotations

import json
import streamlit as st
import pandas as pd
from sentifox.services.swarm import Config, SCENARIOS, directory, experiment, read, inspect_person, replay, suite

LABELS = {"skills": "互补技能", "outage": "成员失效", "allocation": "资源分配", "information": "信息汇总"}


def dashboard():
    st.caption("SWARM / 离线仿真 · 独立个体，局部协商。在线代表决策通过 CLI 显式启用。")
    left, mid, right = st.columns(3)
    n = left.selectbox("个体数", [100, 1000, 10000, 100000], index=1)
    scenario = mid.selectbox("协作场景", SCENARIOS, format_func=LABELS.get)
    strategy = right.selectbox("任务策略", ["local", "fixed", "independent"])
    a, b = st.columns(2)
    steps = a.slider("轮数", 10, 100, 30, 10)
    seed = b.number_input("群体随机种子", 0, 2147483647, 42)
    if st.button("运行群体实验", type="primary"):
        bar = st.progress(0)
        result = experiment(
            Config(n, steps, seed, strategy, scenario), progress=lambda f: bar.progress(f["step"] / steps)
        )
        st.session_state.swarm_id = result["id"]
        bar.empty()
    root = directory()
    ids = sorted(root.glob("sw-*/run.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    options = [p.parent.name for p in ids if json.loads(p.read_text(encoding="utf-8")).get("status") == "completed"]
    if not options:
        st.info("运行一次实验，或使用 swarm run 将本地记录导入此工作区。")
        return
    run_id = st.selectbox("已完成实验", options, key="swarm_id")
    run = read(None, run_id)
    cfg = run["config"]
    m = run["metrics"]
    frames = run["frames"]
    st.caption(
        f"{cfg['agents']:,} 个体 · {cfg['steps']} 步 · {cfg['strategy']} · {cfg['scenario']} · seed {cfg['seed']}"
    )
    for col, key, label in zip(
        st.columns(4),
        ["completed", "handoffs", "active_teams", "spent"],
        ["完成任务", "任务交接", "活跃团队", "资源支出"],
    ):
        col.metric(label, f"{m[key]:,}")
    world, teams, tasks, play, research = st.tabs(
        ["World · 世界", "Teams · 组队", "Tasks · 任务", "Replay · 回放", "Research · 对照"]
    )
    df = pd.DataFrame(frames).set_index("step")
    with world:
        st.line_chart(df[["active", "attempts"]])
        st.caption("分区活跃人数 · 最多展示前 64 个分区，每个分区最多 64 人")
        st.bar_chart(frames[-1]["groups"])
        member = st.number_input("个体 ID", 0, cfg["agents"] - 1, 0, key="member_" + run_id)
        st.json(inspect_person(None, run_id, member))
    with teams:
        st.line_chart(df[["teams", "largest"]])
        st.line_chart(df[["joins", "splits", "new_links"]])
        st.caption("joins 为成员改组次数，splits 为闲置离队次数，new_links 为成功协作后的新连接。")
    with tasks:
        st.line_chart(df[["created", "completed", "pending"]])
        st.line_chart(df[["handoffs", "rejections"]])
        st.caption("每项工作有四个依次解锁的阶段，每十步更换任务批次。")
        st.download_button(
            "下载摘要与抽样轨迹", json.dumps(run, ensure_ascii=False), run_id + ".json", "application/json"
        )
    with play:
        playback(run_id, len(frames))
    with research:
        st.caption("三种离线策略 × 四个场景 × 五个种子，1000 名个体，30 步。区间按种子计算。")
        if st.button("运行离线对照"):
            suite("coordination", output=root / "dashboard-comparison.json")
        for name in ("dashboard-comparison", "coordination", "scale"):
            path = root / (name + ".json")
            if path.is_file():
                result = json.loads(path.read_text(encoding="utf-8"))
                if result["status"] == "completed":
                    st.write(name)
                    st.dataframe(result["summary"], hide_index=True)
                    st.download_button("下载 " + name, path.read_bytes(), name + ".json", "application/json")


def playback(run_id, total):
    rate = st.select_slider("播放速度", ["暂停", "1×", "2×", "4×"])
    interval = {"暂停": None, "1×": 1.0, "2×": 0.5, "4×": 0.25}[rate]
    key = "cursor_" + run_id

    @st.fragment(run_every=interval)
    def frame_view():
        if interval:
            st.session_state[key] = st.session_state.get(key, 0) % total + 1
        step = st.slider("回放时间轴", 1, total, 1, key=key) if total > 1 else 1
        page = replay(None, run_id, step)
        f = page["frame"]
        st.caption(f"第 {step} 步 · 完成 {f['completed']} · 本轮成交 {len(page['events'])} · 策略 {f['policy']}")
        events = pd.DataFrame(page["events"], columns=["任务", "原持有人", "执行人", "技能", "已通过阶段", "验证成功"])
        target = st.text_input("定位任务 ID", key="seek_" + run_id)
        if target.isdecimal():
            events = events[events["任务"] == int(target)]
        st.dataframe(events.head(200), hide_index=True)

    frame_view()
