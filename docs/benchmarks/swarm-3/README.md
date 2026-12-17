# Swarm 3.0 · 协同实验

[打开回放](https://luminousyyh.github.io/Sentifox/)  ·  [模拟器](../../../src/sentifox/simulation/swarm.py)  ·  [存档与实验编排](../../../src/sentifox/services/swarm.py)

[新增十万规模三策略对照和办公室真实接触案例](WORKPLACE.md)提供 60 次基准、按时间隔离的联系人评估及 300 次任务回放。

## 在本地复现

在仓库根目录使用 Python 3.12 虚拟环境。命令默认离线。

```sh
python -m pip install -e .
python -m sentifox swarm run --agents 100000 --steps 100 --seed 42 --offline
python -m sentifox swarm benchmark --suite scale --offline
python -m sentifox swarm compare --suite coordination --agents 1000 --steps 30 --offline
```

用第一次运行返回的 ID 替换下方的 RUN_ID。恢复命令针对中断的本地运行。网页工作台的「仿真实验室 → 群体协同」可查看团队、个体和交接事件。

```sh
python -m sentifox swarm replay --run-id RUN_ID --step 47
python -m sentifox swarm run --resume RUN_ID --offline
python tools/site_data.py ~/.sentifox/swarm/RUN_ID/run.json
```

脚本会核对种子 42 的最终状态指纹，再提取每步团队数、交接数、已完成与已创建任务数、首条成功交接样本。每步只存前 12 次尝试。回放足以查看指标和样本，无法从样本重建完整网络。网页狐狸的三角网是示意图。

## 如何比较

- 每个个体保存技能向量、信任、能量、目标、情绪、联系人与短期记忆。每 10 步发放一批任务，每批为个体数除以 16 后向下取整，最少一项。任务在本批内通过四个阶段计为完成。交接次数统计执行权转移，包括转移后执行失败的尝试。
- 独立组只允许当前持有者执行，固定组在预设团队中选择。本地组向邻居询价，成功交接可改变成员和联系人。混合组沿用本地机制，在三个决策时点发送汇总状态及至多八位代表的合成指标，以选择技能、信任、能量或团队优先策略。
- 种子为 7、19、31、42、97。各策略使用相同种子和按任务索引的随机冲击。完成率为完成数除以创建数。表中列出各场景五个种子的算术平均值，宏平均对四场景等权。指标仅限此模拟器及当前参数。

| 场景 | 独立 | 固定 | 本地协商 | 模型代表 |
|---|---:|---:|---:|---:|
| 资源分配 | 10.753% | 96.989% | 99.785% | 99.785% |
| 技能互补 | 42.581% | 98.925% | 99.677% | 99.677% |
| 信息差异 | 43.978% | 97.527% | 99.462% | 99.462% |
| 节点掉线 | 36.667% | 96.344% | 99.032% | 98.817% |

[80 次对照](live-coordination.json)采用 1,000 个状态、30 步。[离线规模实验](scale.json)固定技能互补场景，分别测试 100、1,000、10,000、100,000 个状态，每组 100 步。运行时间包含初始化，关闭存档。峰值内存是进程指标，受此前运行影响。针对单独的[十万状态掉线场景](live-scale.json)，模型组种子 42 完成 61,855 / 62,500 项，三次决策，耗时 7.9833 秒。不同场景的耗时不用于推断加速比。

## 可选的真实模型

配置环境变量 `DEEPSEEK_API_KEY` 后用 `--provider deepseek` 替换 `--offline` 即会产生 API 费用。无需向网站输入凭据。离线对照会跳过模型组。返回内容只允许四个策略名，失败会终止请求流程。SQLite 预算记录跨运行共享，模型响应存在变动，无法保证完全复现。

[调用汇总](usage.json)按请求、输入 token、输出 token 排列。模型为 `deepseek-flash`，共 1 次连通测试、60 次对照决策、3 次十万规模决策。页面仅包含已保存的数字，在浏览器中不会调用模型。

[OpenAI Swarm](https://github.com/openai/swarm) 的任务交接与 [MiroFish](https://github.com/666ghj/MiroFish) 的社会仿真提供了设计参考。这里的任务是数值状态机，协商使用局部竞价，既有的舆情工作台仍可单独运行。

