"""
确定性模拟数据生成器

用于离线 demo 和快速验证。Stage 2 使用局部 ``random.Random(seed)`` 与固定
输入时钟 ``clock``，ID 由 seed/序号派生，不使用 ``uuid4``，因此同一输入在
单进程内可重复。真实爬虫适配器仍保持各自逻辑。
"""
import hashlib
import random
from datetime import datetime, timedelta
from typing import List, Optional, Union

from sentifox.adapters.crawlers.base import BaseCrawler, GraphEdge, Post


DEFAULT_MOCK_CLOCK = datetime(2025, 1, 1, 12, 0, 0)
GENERATOR_NAME = "deterministic-mock-v1"

# 模拟内容模板
POSITIVE_TEMPLATES = [
    "{brand}的产品真的太棒了，用起来非常顺手，强烈推荐给大家！",
    "刚刚体验了{brand}的新功能，感觉{product}做得越来越好了，点赞！",
    "{brand}的客服态度很好，问题很快就解决了，很满意这次的服务。",
    "用了{brand}的{product}一段时间了，体验非常不错，性价比很高。",
    "{brand}这次的活动力度很大，果断下单了，期待收货！",
]

NEGATIVE_TEMPLATES = [
    "{brand}的{product}质量真的太差了，用了两天就坏了，非常失望。",
    "对{brand}的服务非常不满，投诉了几次都没有回应，建议大家谨慎选择。",
    "{brand}这次的操作真的让人寒心，完全没有把用户当回事。",
    "买了{brand}的{product}，体验极差，退款流程也很麻烦。",
    "{brand}的宣传和实际完全不符，感觉被欺骗了，不会再买了。",
]

NEUTRAL_TEMPLATES = [
    "{brand}发布了新款{product}，大家怎么看？",
    "有人用过{brand}的{product}吗？求真实评价。",
    "{brand}最近好像有一些争议，具体情况不太清楚。",
    "看到很多人在讨论{brand}，来凑个热闹。",
    "{brand}的{product}和竞品相比，有什么优势吗？",
]

AUTHORS = [
    "科技达人小明", "数码控_阿杰", "生活观察者", "北漂青年", "产品经理老王",
    "设计狮Lisa", "代码农工", "美食探店员", "旅行日记", "财经评论员",
    "校园小编", "职场新人", "宝妈育儿经", "健身狂人", "电影爱好者",
    "游戏主播KK", "读书君", "汽车发烧友", "房产观察", "健康小贴士",
]

PLATFORMS = ["微博", "知乎", "小红书", "抖音", "新闻", "论坛"]

BRANDS = ["某品牌", "某公司", "某产品"]
PRODUCTS = ["手机", "笔记本", "耳机", "App", "服务", "会员"]
VARIANTS = ["", " #话题讨论", " [图片]", " [视频]", " @好友"]


def _parse_clock(clock: Optional[Union[datetime, str]]) -> datetime:
    if clock is None:
        return DEFAULT_MOCK_CLOCK
    if isinstance(clock, datetime):
        return clock
    text = str(clock).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid clock value {clock!r}; use ISO-8601") from exc
    return parsed.replace(tzinfo=None)


def _stable_author_id(seed: int, author: str) -> str:
    digest = hashlib.sha1(f"{seed}:{author}".encode("utf-8")).hexdigest()
    return f"uid_{int(digest[:8], 16) % 100000:05d}"


def _post_id(seed: int, index: int) -> str:
    return f"mock-{seed:06d}-{index:06d}"


def generate_mock_posts(
    keywords: Optional[List[str]] = None,
    num_posts: int = 200,
    sentiment_ratio: tuple = (0.3, 0.4, 0.3),  # (负面, 中性, 正面)
    days_back: int = 7,
    seed: int = 42,
    clock: Optional[Union[datetime, str]] = None,
    platforms: Optional[List[str]] = None,
) -> List[Post]:
    """Generate deterministic mock posts.

    ``seed`` controls the local RNG; ``clock`` is the fixed input time used for
    all publish timestamps.  No wall-clock or uuid4 values enter the data.
    """
    keywords = [str(item) for item in (keywords or ["品牌"]) if str(item).strip()] or ["品牌"]
    num_posts = max(0, int(num_posts))
    now = _parse_clock(clock)
    rng = random.Random(seed)

    brand = rng.choice(keywords)
    labels = (
        ["negative"] * int(num_posts * sentiment_ratio[0])
        + ["neutral"] * int(num_posts * sentiment_ratio[1])
        + ["positive"] * int(num_posts * sentiment_ratio[2])
    )
    while len(labels) < num_posts:
        labels.append(rng.choice(["negative", "neutral", "positive"]))
    labels = labels[:num_posts]
    rng.shuffle(labels)

    posts: List[Post] = []
    for index, intended in enumerate(labels):
        if intended == "positive":
            template = rng.choice(POSITIVE_TEMPLATES)
        elif intended == "negative":
            template = rng.choice(NEGATIVE_TEMPLATES)
        else:
            template = rng.choice(NEUTRAL_TEMPLATES)

        product = rng.choice(PRODUCTS)
        content = template.format(brand=brand, product=product)
        if rng.random() < 0.3:
            content += rng.choice(VARIANTS)

        post_id = _post_id(seed, index)
        author = rng.choice(AUTHORS) + f"_{rng.randint(1, 999)}"
        platform = rng.choice(platforms or PLATFORMS)
        minutes_back = rng.randint(0, max(1, days_back) * 24 * 60)
        publish_time = now - timedelta(minutes=minutes_back)
        posts.append(
            Post(
                post_id=post_id,
                platform=platform,
                content=content,
                author=author,
                author_id=_stable_author_id(seed, author),
                publish_time=publish_time,
                url=f"https://example.invalid/{platform}/{post_id}",
                # Sentiment is intentionally assigned later by the explicitly
                # labelled keyword-rule-v1 demo analyzer.
                sentiment_label=None,
                likes=rng.randint(0, 5000),
                comments=rng.randint(0, 1000),
                reposts=rng.randint(0, 2000),
                extra={
                    "source_kind": "mock",
                    "generator": GENERATOR_NAME,
                    "seed": seed,
                    "clock": now.isoformat(),
                    "intended_sentiment": intended,
                },
            )
        )

    posts.sort(key=lambda post: post.post_id)
    return posts


def generate_mock_edges(
    posts: List[Post],
    edge_ratio: float = 0.15,
    seed: int = 42,
) -> List[GraphEdge]:
    """Generate deterministic propagation edges between distinct authors."""
    posts = list(posts)
    if len(posts) < 2:
        return []

    rng = random.Random(seed + 1)
    ordered = sorted(posts, key=lambda post: post.post_id)
    num_edges = max(1, int(len(ordered) * max(0.0, edge_ratio)))
    edges: List[GraphEdge] = []
    relation_types = ["repost", "comment", "mention"]
    attempts = 0
    max_attempts = num_edges * 20

    while len(edges) < num_edges and attempts < max_attempts:
        attempts += 1
        source_post = ordered[rng.randrange(len(ordered))]
        target_post = ordered[rng.randrange(len(ordered))]
        if source_post.author_id == target_post.author_id:
            continue
        edge = GraphEdge(
            source_id=source_post.author_id,
            target_id=target_post.author_id,
            relation_type=relation_types[rng.randrange(len(relation_types))],
            timestamp=source_post.publish_time,
            weight=round(rng.uniform(0.5, 3.0), 4),
            platform=source_post.platform,
        )
        key = (edge.source_id, edge.target_id, edge.relation_type)
        if any((item.source_id, item.target_id, item.relation_type) == key for item in edges):
            continue
        edges.append(edge)

    edges.sort(key=lambda edge: (edge.source_id, edge.target_id, edge.relation_type))
    return edges


class MockCrawler(BaseCrawler):
    """模拟爬虫实现（确定性）"""

    def __init__(
        self,
        keywords: Optional[List[str]] = None,
        seed: int = 42,
        clock: Optional[Union[datetime, str]] = None,
        platforms: Optional[List[str]] = None,
    ):
        super().__init__(platform="模拟数据", keywords=keywords or ["品牌"])
        self.seed = int(seed)
        self.clock = clock
        self.platforms = list(platforms or [])

    def crawl(self, max_posts: int = 200) -> List[Post]:
        return generate_mock_posts(
            keywords=self.keywords,
            num_posts=max_posts,
            seed=self.seed,
            clock=self.clock,
            platforms=self.platforms,
        )

    def extract_edges(self, posts: List[Post]) -> List[GraphEdge]:
        return generate_mock_edges(posts, seed=self.seed)


__all__ = [
    "DEFAULT_MOCK_CLOCK",
    "GENERATOR_NAME",
    "MockCrawler",
    "generate_mock_posts",
    "generate_mock_edges",
]
