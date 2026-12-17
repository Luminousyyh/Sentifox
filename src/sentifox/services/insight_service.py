"""Online insight orchestration; prompt algorithms stay free of adapters."""
from sentifox.adapters.llm_client import get_llm_client
from sentifox.analysis import insight_generator


def generate_insight(posts, sentiment_dist, platform_dist, influencers=None):
    return insight_generator.generate_insight(
        posts, sentiment_dist, platform_dist, influencers, client=get_llm_client()
    )


def generate_topic_summary(topic_id, topic_info, posts):
    return insight_generator.generate_topic_summary(
        topic_id, topic_info, posts, client=get_llm_client()
    )
