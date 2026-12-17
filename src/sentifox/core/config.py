"""
舆情分析系统全局配置

导入本模块不创建目录、不访问网络。数据目录默认 ``~/.sentifox``，
可通过环境变量 ``SENTIFOX_DATA_DIR`` 覆盖；目录仅在真正执行数据库/报告
操作时显式创建（见 ``sentifox.adapters.database``）。
"""
import os
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.resources import files
from typing import Iterator, List, Dict, Optional

# ========== 路径配置 ==========
# Sentifox 包目录（src/sentifox）
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 运行数据目录：默认用户目录下的 .sentifox，环境变量优先。
# 目录仅在真正执行数据库/报告操作时创建；导入本模块不产生 I/O。
_DEFAULT_DATA_DIR = os.path.join(os.path.expanduser("~"), ".sentifox")
_DATA_DIR_OVERRIDE: ContextVar[Optional[str]] = ContextVar("sentifox_data_dir", default=None)


def get_data_dir() -> str:
    """Return the effective runtime data directory without creating it."""
    if _DATA_DIR_OVERRIDE.get():
        return os.path.abspath(os.path.expanduser(_DATA_DIR_OVERRIDE.get()))
    return os.path.abspath(
        os.path.expanduser(os.environ.get("SENTIFOX_DATA_DIR") or _DEFAULT_DATA_DIR)
    )


def get_db_path() -> str:
    return os.path.join(get_data_dir(), "sentiment.db")


def get_reports_dir() -> str:
    return os.path.join(get_data_dir(), "reports")


def get_vector_db_path() -> str:
    return os.path.join(get_data_dir(), "chroma_db")


def get_sentiment_model_dir() -> str:
    return os.path.join(get_data_dir(), "models", "sentiment")


def _sync_path_globals() -> None:
    """Keep legacy module constants coherent with the runtime path."""
    global DATA_DIR, DB_PATH, REPORTS_DIR, SENTIMENT_MODEL
    DATA_DIR = get_data_dir()
    DB_PATH = get_db_path()
    REPORTS_DIR = get_reports_dir()
    SENTIMENT_MODEL = get_sentiment_model_dir()
    RAG_CONFIG["vector_db_path"] = get_vector_db_path()
    try:
        CONFIG.db_path = DB_PATH
    except NameError:
        pass


def configure_data_dir(path: Optional[str]) -> str:
    """Set the runtime data directory for this process.

    Importing ``sentifox.core.config`` still performs no I/O.  Call this from a
    CLI option or a service before storage access.  ``None`` restores the
    environment/default resolution.
    """
    _DATA_DIR_OVERRIDE.set(str(path) if path else None)
    _sync_path_globals()
    return get_data_dir()


def reset_data_dir() -> str:
    return configure_data_dir(None)


@contextmanager
def data_dir_scope(path: Optional[str]) -> Iterator[str]:
    """Temporarily override paths in this context without blocking other runs.

    All storage/model adapters resolve paths through the getters. Legacy module
    constants remain process defaults and are never mutated by a run scope.
    """
    token = _DATA_DIR_OVERRIDE.set(str(path) if path else None)
    try:
        yield get_data_dir()
    finally:
        _DATA_DIR_OVERRIDE.reset(token)


DATA_DIR = get_data_dir()
DB_PATH = get_db_path()
REPORTS_DIR = get_reports_dir()

# 静态资源通过 importlib.resources 定位，随 wheel 一起分发
STOPWORDS_PATH = str(files("sentifox.assets").joinpath("stopwords.txt"))

# ========== 情感分析配置 ==========
SENTIMENT_MODEL = get_sentiment_model_dir()
SENTIMENT_LABELS = {0: "negative", 1: "positive"}
BATCH_SIZE = 32

# ========== 话题聚类配置 ==========
TOPIC_CLUSTER_NUM = 5
TOPIC_MIN_DF = 2
TOPIC_MAX_DF = 0.95

# ========== 告警配置 ==========
ALERT_CONFIG = {
    "negative_ratio_threshold": 0.6,      # 负面情感占比超过此值触发告警
    "volume_spike_multiplier": 3.0,       # 提及量相对前一时间窗口突增倍数
    "volume_spike_window_minutes": 30,    # 突增检测时间窗口（分钟）
    "check_interval_seconds": 300,        # 告警检查间隔
}

# ========== 传播图谱配置 ==========
GRAPH_CONFIG = {
    "default_layout": "force_atlas2",     # 网络图布局算法
    "node_size_factor": 10,               # 节点大小系数
    "edge_width_factor": 1,               # 边宽度系数
    "sir_beta": 0.3,                      # SIR 感染率
    "sir_gamma": 0.1,                     # SIR 恢复率
    "sir_steps": 50,                      # SIR 模拟步数
}

# ========== 数据源配置 ==========
PLATFORMS = ["微博", "知乎", "小红书", "抖音", "新闻", "论坛"]

# ========== 监控关键词 ==========
DEFAULT_KEYWORDS = ["品牌", "产品", "服务"]

# ========== 调度配置 ==========
SCHEDULER_INTERVAL_MINUTES = 5

# ========== LLM API 配置 (火山引擎) ==========
# 请从环境变量读取或手动填写你的 API Key
LLM_CONFIG = {
    "base_url": "https://ark.cn-beijing.volces.com/api/coding/v3",
    "api_key": os.environ.get("VOLCES_API_KEY", ""),
    "chat_model": "doubao-seed-2.0-pro",      # 对话模型（用户可更换）
    "embedding_model": "doubao-embedding-vision",
    "timeout": 30,
    "max_retries": 3,
}

# ========== Cookie 配置（用户自行填写后启用真实爬虫） ==========
COOKIES = {
    "weibo": os.environ.get("WEIBO_COOKIE", ""),
    "zhihu": os.environ.get("ZHIHU_COOKIE", ""),
    "xiaohongshu": os.environ.get("XIAOHONGSHU_COOKIE", ""),
}

# ========== RAG 配置 ==========
RAG_CONFIG = {
    "top_k": 5,
    "chunk_size": 512,
    "collection_name": "sentiment_posts",
    "vector_db_path": get_vector_db_path(),
}


@dataclass
class CrawlerConfig:
    """爬虫配置"""
    platforms: List[str] = field(default_factory=lambda: PLATFORMS)
    keywords: List[str] = field(default_factory=lambda: DEFAULT_KEYWORDS)
    max_posts_per_platform: int = 200
    mock_data_ratio: float = 1.0           # 1.0 = 全部使用模拟数据


@dataclass
class AppConfig:
    """应用运行时配置"""
    page_title: str = "舆情分析系统"
    page_icon: str = "📊"
    layout: str = "wide"
    mode: str = "offline"
    seed: int = 42
    db_path: str = DB_PATH
    crawler: CrawlerConfig = field(default_factory=CrawlerConfig)
    alert: Dict = field(default_factory=lambda: ALERT_CONFIG)
    graph: Dict = field(default_factory=lambda: GRAPH_CONFIG)


# 全局单例
CONFIG = AppConfig()

__all__ = [
    "BASE_DIR",
    "DATA_DIR",
    "DB_PATH",
    "REPORTS_DIR",
    "STOPWORDS_PATH",
    "SENTIMENT_MODEL",
    "SENTIMENT_LABELS",
    "BATCH_SIZE",
    "TOPIC_CLUSTER_NUM",
    "TOPIC_MIN_DF",
    "TOPIC_MAX_DF",
    "ALERT_CONFIG",
    "GRAPH_CONFIG",
    "PLATFORMS",
    "DEFAULT_KEYWORDS",
    "SCHEDULER_INTERVAL_MINUTES",
    "LLM_CONFIG",
    "COOKIES",
    "RAG_CONFIG",
    "CrawlerConfig",
    "AppConfig",
    "CONFIG",
    "get_data_dir",
    "get_db_path",
    "get_reports_dir",
    "get_vector_db_path",
    "get_sentiment_model_dir",
    "configure_data_dir",
    "reset_data_dir",
    "data_dir_scope",
]
