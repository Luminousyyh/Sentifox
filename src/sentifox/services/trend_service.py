"""Storage wrapper for pure trend computations."""
from sentifox.adapters.database import get_posts
from sentifox.analysis.trend_analysis import get_hot_topics_evolution as rank_topics


def get_hot_topics_evolution(platforms=None, start_time=None, end_time=None, top_n=5):
    posts = get_posts(platforms=platforms, start_time=start_time, end_time=end_time, limit=10000)
    return rank_topics(posts, top_n=top_n)
