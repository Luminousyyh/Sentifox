# SentiFox 的 Ask Ubuntu 历史图谱

[交互图谱](https://luminousyyh.github.io/Sentifox/#community) · [逐月 CSV](../site/askubuntu.csv) · [生成脚本](../tools/askubuntu.py) · [Stanford SNAP 原始数据说明](https://snap.stanford.edu/data/sx-askubuntu.html)

## 数据与边界

图谱使用 Ask Ubuntu 公开的历史回答和评论记录。数据中没有智能体推理、在线会话、工作绩效或任务交接记录。每个节点对应一个出现过的账号。账号数不表示独立自然人数，也不表示同时在线人数。其他页面区块的十万智能体实验和办公室案例分别使用独立的数据。

| 范围 | 数量 |
|---|---:|
| 参与过的账号 | 159,316 |
| 回答问题 | 280,102 |
| 评论问题 | 327,513 |
| 评论回答 | 356,822 |
| 三类记录合计 | 964,437 |
| 不同账号间的记录 | 726,661 |
| 来源和目标账号相同的记录 | 237,776 |
| 去重有向账号对，含同账号 | 596,933 |

时间为 2009-01-08 16:20:07 至 2016-03-06 12:07:49 UTC。保留文件中的全部原始时间戳，包括早期的零星记录和无记录的月份。首尾月不完整，不能据此把最后一个月较低的总量解释为社区衰退。各月的首次出现只表示账号在这份数据中第一次作为来源或目标出现。

## 读图

- **关系图**先排除同账号记录，按当月不同互动对象的数量排序。前六个账号作为中心，各取按双向合计次数排序的前 36 个对象，平局按图中序号打破。保留入选中心与入选对象之间实际出现过的关系。多个中心共享一个对象时，按最强关系着色。图中 A 至 F 是当月排名，不能跨月作为同一个账号跟踪。
- 线宽编码双向合计次数。光点只沿记录中存在的方向运动，位置、速度和数量仅用于视觉提示。点击节点可查看这个账号在整个月中有过互动的不同账号数，包含图外的互动对象。月度统计始终来自全部数据。
- **全体账号**按首次出现月份排列，同月按散列排序。每格代表一个账号，位置跨月固定。小屏会缩放。每月仅存一份按图中序号排列的活跃位图。点击后显示 87 个自然月的活跃状态，可以点选月份跳转。页面不提供源账号 ID、原始逐秒时间戳或帖子内容。图内序号是化名索引，不能据此保证不可重新识别。
- 从 2015 年 1 月开始自动回放，播到最后后从 2010 年 7 月继续。拖动时间轴或用月份菜单可访问全部 87 个月。偏好减少动效时默认暂停。

## 复现

从 [SNAP 页面](https://snap.stanford.edu/data/sx-askubuntu.html) 下载四个压缩文件，分别为 `sx-askubuntu.txt.gz`、`sx-askubuntu-a2q.txt.gz`、`sx-askubuntu-c2q.txt.gz` 和 `sx-askubuntu-c2a.txt.gz`，保存在同一个本地目录。在仓库根目录执行以下命令，替换数据目录路径。

```sh
python tools/askubuntu.py /path/to/snap-data
python -m pytest -q tests/test_askubuntu_atlas.py
python -m http.server 8000 --directory site
```

脚本只使用 Python 标准库。先核验四个文件的 SHA-256，再对来源、目标和秒级时间戳组成的三元组逐项比较出现次数，保留同一秒的重复记录。最后核验节点数与去重有向边数，并写出 `atlas.js`、`presence.js` 和 `askubuntu.csv`。首屏只加载统计和关系样本，需要查询单个账号或查看完整活跃图时才加载位图。

## 来源

Ashwin Paranjape, Austin R. Benson, Jure Leskovec. [Motifs in Temporal Networks](https://snap.stanford.edu/data/sx-askubuntu.html). WSDM 2017. 网络由 Stanford SNAP 根据 Stack Exchange Data Dump 构建。仓库的代码许可不替代上游数据的适用条款。
