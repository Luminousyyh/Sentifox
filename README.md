<div align="center">
  <img src="site/fox.svg" width="86" alt="Sentifox">
  <h1>SentiFox</h1>
  <p><b>谁会接受我的复核邀请？</b><br>独立调用 DeepSeek，观察智能体如何选择同伴、接手任务和交叉验证。</p>
  <p><a href="https://luminousyyh.github.io/Sentifox/"><strong>打开交互主页 ↗</strong></a>　·　<a href="#安装与启动">快速开始</a>　·　<a href="docs/benchmarks/swarm-3/">实验记录</a>　·　<a href="docs/console.md">工作台</a></p>
  <p><img src="https://img.shields.io/badge/Swarm-3.0-e86028" alt="Swarm 3.0"> <img src="https://img.shields.io/badge/Python-3.10%20–%203.13-343a34" alt="Python 3.10 to 3.13"> <img src="https://img.shields.io/badge/License-MIT-4b785c" alt="MIT"></p>
</div>

## 十万个身份如何选择复核同伴

[十万身份实验](https://luminousyyh.github.io/Sentifox/#run) · [逐条追踪](https://luminousyyh.github.io/Sentifox/#ev-log) · [技术原理](https://luminousyyh.github.io/Sentifox/#method) · [核验方法](docs/COHORT.md)

**两轮已结束。** 100,000 个身份均至少收到一次模型回执，99,999 个身份至少有一次有效决定，99,747 个身份两轮均有效。共发起 200,000 次请求，其中 199,746 次得到有效决定。73,256 次跨身份接单连接了 92,929 名成员，形成 20,049 个组，最大组有 33 人。

| 复核情形 | 观察数 |
| --- | ---: |
| 从多份真实邀请中选一项接单 | 24,478 |
| 只有一份邀请时接单 | 48,778 |
| 双方都答对 | 73,245 |
| 原答案错误、复核正确 | 9 |
| 原答案正确、复核错误 | 2 |

前两行按来信数分组，后三行对同一批接单按答案分组。[汇总 JSON](site/evidence/audit.json) · [20 万条脱敏记录，CSV.GZ](https://luminousyyh.github.io/Sentifox/evidence/decisions.csv.gz) · [离线核验脚本](tools/cohort_audit.py)

SentiFox 是一个开源的多智能体实验平台。用 Python 语法树生成十万份不同的四模块计数任务。第一轮每个身份调用 DeepSeek 在四名候选人中选一人，第二轮从实际收到的邀请中接单，或在无人邀请时自检。有效身份、已接受邀请、答案正确和协作组分别计数。总上限 20 万次模型请求，分批并发，失败不补发。主页只读公开记录。

## 60 个身份的先导实验

[查看运行面板](https://luminousyyh.github.io/Sentifox/#agents) · [决策记录](https://github.com/Luminousyyh/Sentifox/blob/agent-feed/latest.json) · [协议与复现方法](docs/PEERS.md)

每个智能体分别调用模型，自选复核者，并在第二轮从收到的邀请中选择一份接单。仪表盘区分实际参与身份、有效决策、已接单关系和校验结果。模型运行规模以 API 回执记录为准。社区账号数和离线仿真规模不计入此项。

[首次运行](site/run.json)有 60 个独立身份，120 次模型请求，119 条有效决策。48 份复核邀请获接单并通过双方校验，形成 21 个协作组。一次无人邀请时的自检响应未通过校验。

## 回看 Ask Ubuntu 的 87 个月

[![Ask Ubuntu 逐月互动记录及跨账号记录](site/askubuntu-preview.svg)](https://luminousyyh.github.io/Sentifox/#community)

[打开动态图谱](https://luminousyyh.github.io/Sentifox/#community) · [月度 CSV](site/askubuntu.csv) · [数据核验与复现](docs/ASKUBUNTU.md) · [Stanford SNAP](https://snap.stanford.edu/data/sx-askubuntu.html)

点选关系图里的账号，查看它曾在哪些月份出现。切换到「全体账号」，每个位置都对应一个实际出现在数据中的账号。拖动时间轴，可以对照每月的活跃数、回答和两类评论。

964,437 条历史记录中，726,661 条发生在不同账号之间。另有 237,776 条来自同一账号对自己内容的回答或评论。统计包含全部记录，关系图展示跨账号互动的样本。下面的办公室案例和合成智能体实验各自独立。

## 下周还会遇见哪些同事

[打开交互案例](https://luminousyyh.github.io/Sentifox/#workplace) · [完整方法与复现](docs/benchmarks/swarm-3/WORKPLACE.md) · [十万基准](docs/benchmarks/swarm-3/coordination-100k.json) · [办公室结果](docs/benchmarks/swarm-3/workplace.json)

在 [SocioPatterns 办公室数据](https://sociopatterns.org/datasets/contacts-in-a-workplace/)中，92 位参与者共有 9,827 条匿名接触记录。按前五个观测日的累计接触时长为每人选择最多 8 名联系人，覆盖了后五个观测日 **62.49%** 的有向接触区间。对有向关系去重后，覆盖率为 **36.42%**。这两个指标分别衡量接触时长和不同关系的覆盖程度。

| 实验 | 范围 | 观测结果 |
|:--|:--|:--|
| 合成基准 | 100,000 个状态 × 100 步，4 场景 × 3 策略 × 5 种子 | 任务完成率为本地协商 99.508%、固定团队 98.060%、独立 35.363% |
| 接触约束回放 | 5 个测试日，3 种候选条件，各 100 个种子 | 仅本人完成 45.08%，只接受名单内当窗接触时为 60.36%，放开名单限制后为 68.12% |

回放的联系人来自实测，任务和技能由模型生成。办公室记录没有提供真实工作结果。两组实验均为离线运行。接入自己的联系人矩阵可使用 [Society.step_on_contacts](src/sentifox/simulation/swarm.py)。

## 从一个任务到十万个智能体

每个任务需要完成四个阶段。智能体在局部网络里比较自身与邻居的技能、信任和剩余能量，选择下一位执行者。成功交接会改变团队成员和联系人，闲置成员可以离队。把滑块移到[第 100 步](https://luminousyyh.github.io/Sentifox/#replay)，你可以看到累计交接、团队数和一次具体的任务转移。

| 十万规模 · 本地协商 | 结果 |
|:--|--:|
| 独立状态数 × 仿真步数 | 100,000 × 100 |
| 技能互补场景平均任务完成率 | 99.646% |
| 5 个种子的本机耗时中位数，含初始化、关闭存档 | 0.686 秒 |
| 同组进程峰值内存最高值 | 184.5 MiB |

这是合成任务上的数组仿真。每个个体有独立的状态和决策，模型调用仅发生在显式启用混合策略后。四场景对照中，模型代表组平均完成率为 **99.435%**，纯本地协商为 **99.489%**。现有数据未显示模型参与带来稳定增益。[复现实验与适用范围](docs/benchmarks/swarm-3/README.md)

## 舆情与社会仿真

本地单用户舆情分析与多智能体传播仿真工作台。Python、Streamlit、SQLite，共享业务服务同时驱动 Web 和 CLI。

默认离线运行：模拟帖子、明确标注的关键词规则情感分析、话题与网络分析、完整 BDI/情绪/记忆/讨论仿真，以及本地 HTML/JSON 报告。离线运行不下载模型、不调用 API；规则分析与模拟数据均不代表真实舆情测量。

## 安装与启动

核心 CLI 支持 Python 3.10–3.13；新版 Web 控制台需要 Python 3.11 以上，建议使用 Python 3.12。建议使用虚拟环境：

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev,web]"
.venv/Scripts/python -m sentifox --help
.venv/Scripts/python -m sentifox doctor
.venv/Scripts/python -m sentifox demo --count 50 --steps 12 --seed 42 --data-dir .sentifox-demo
.venv/Scripts/python -m streamlit run app.py
```

macOS/Linux 使用 `.venv/bin/python` 替代 `.venv/Scripts/python`。仅需 CLI 时安装 `.[dev]` 或发布 wheel 的基础包；`web`、`ml`、`online`、`browser` 为可选依赖。`requirements.txt` 为完整安装入口，会安装大型可选依赖；离线演示不需要它。

兼容入口 `python cli.py ...` 和 `streamlit run app.py` 保留。标准入口为 `sentifox` 与 `python -m sentifox`。无参数 CLI 进入交互模式。

## 界面

深色控制台包含数据工作台、分析洞察、仿真实验室、报告中心。界面显示离线/在线模式、数据来源、实际参数及运行状态。仿真实验室提供参数、图谱与时间轴、Agent 认知详情、传播曲线与日志；运行任务跨页面重绘保持，重复启动被拒绝，取消在阶段/步边界生效。

## 数据与复现

- 数据默认存放在 `~/.sentifox`，可用 `SENTIFOX_DATA_DIR` 或 `--data-dir` 指定。
- 每次运行有独立目录、清单、实际配置和产物；失败/取消结果不作为成功报告下载。
- 模拟、真实和未知来源分别记录。旧数据需显式迁移；迁移先备份、校验、幂等执行，不删除源文件。
- 旧 `simulate --seed <节点...>` 保留初始感染节点语义；该命令的随机种子使用 `--random-seed`。新 `demo --seed 42` 表示随机数种子。
- 同版本、同离线输入与配置可比较数值轨迹。运行 ID、实际耗时和运行时间不属于复现数值；在线 LLM 输出及跨算法版本结果不保证一致。
- 同步传播在步首状态上计算、步末提交，新感染节点下一步才传播。修正这一语义可能改变旧版曲线。

## 在线与模型能力

在线 RAG、向量同步和 AI 洞察需要 `online` 可选依赖、适配的模型端点及凭据。真实采集需要对应数据源可用凭据。离线时这些能力明确不可用，不生成伪造 AI 回答。显式在线失败不会替换为模拟数据成功。模型推理需要 `ml` 与用户主动准备的本地模型。

本项目不随仓库提供 API Key、Cookie 或模型权重。真实服务联通与付费调用应单独验收；自动测试使用替身客户端，不证明真实服务可用。

## 开发和验证

```text
python -m pip install -e ".[dev,web,browser]"
python -m pip check
python -m ruff check .
python -m pytest -q -m "not online"
python -m build
```

浏览器测试使用 Playwright 和本机 Chromium；CI 会准备浏览器。核心 CI 覆盖 Windows/Linux 与 Python 3.10/3.12/3.13，Web 测试使用 Python 3.12。CI 配置不等于远端已实际运行，实际验证结果见交付记录。

共享配置/数据契约位于 `core`，算法位于 `analysis`/`simulation`，编排位于 `services`，外部存储/API/导出位于 `adapters`，展示位于 `interfaces`。架构约束由测试检查，入口导入不连接网络、不创建数据目录、不加载可选模型。

参见 [协同实验](docs/benchmarks/swarm-3/README.md)、[仿真机制](docs/simulation.md) 和 [原始行为基线](docs/baseline.md)。

## 能力边界

仿真用于研究与演示。本轮正确性检查证明实现遵守已声明的状态转移及复现规则，并不构成真实舆情预测能力、真实数据校准或外部有效性验证。性能结果须以实际基准记录为准。

MIT License。
