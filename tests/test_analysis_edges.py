import ast
from copy import deepcopy
from pathlib import Path

import pytest

from sentifox.analysis.alert_engine import AlertEngine
from sentifox.analysis.topic_clustering import TopicClusterer, cluster_posts, extract_keywords
from sentifox.analysis.trend_analysis import detect_anomaly, get_hot_topics_evolution


@pytest.mark.parametrize('texts', [[], [''], ['的 和 了'], ['产品非常优秀'], ['产品非常优秀']*8, ['', '产品很好', '']])
def test_topic_edges_keep_assignments_aligned(texts):
    posts = [{'post_id': str(i), 'content': text} for i,text in enumerate(texts)]
    result, topics = cluster_posts(posts, n_clusters=5)
    assert len(result) == len(texts)
    assert sum(topic['size'] for topic in topics.values()) == len(texts)
    assert all(post['topic_id'] in topics for post in result)
    assert isinstance(extract_keywords(texts), list)


def test_anomalies_do_not_modify_input():
    rows = [{'sentiment_index': x} for x in [0,0,0,0,0,100]]
    original = deepcopy(rows)
    assert detect_anomaly(rows, threshold=1)
    assert rows == original


def test_alerts_and_topic_ranking_accept_snapshots():
    assert AlertEngine().check() == []
    alerts = AlertEngine().check({'negative': 9, 'positive': 1}, recent_count=20, previous_count=2)
    assert [a['alert_type'] for a in alerts] == ['negative_spike', 'volume_spike']
    assert get_hot_topics_evolution([{'topic_id': 2}, {'topic_id': 2}, {'topic_id': 1}])[0] == {'topic_id': 2, 'post_count': 2}


def test_analysis_modules_do_not_import_io_adapters():
    root = Path(__file__).resolve().parents[1]/'src'/'sentifox'/'analysis'
    violations = []
    for path in root.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ImportFrom) and (node.module or '').startswith('sentifox.adapters'):
                violations.append(f'{path.name}:{node.lineno}')
    assert violations == []
