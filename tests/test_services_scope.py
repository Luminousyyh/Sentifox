from sentifox.core.contracts import RunConfig
from sentifox.core.config import data_dir_scope
from sentifox.adapters import database
from sentifox.services.data_service import DataService


def test_mock_requested_platform_scope_is_honored():
    bundle = DataService().acquire(RunConfig(platforms=["微博"], count=20))
    assert len(bundle.posts) == 20
    assert {post["platform"] for post in bundle.posts} == {"微博"}


def test_existing_data_filters_precede_limit(tmp_path):
    with data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_posts([
            {"post_id": "a", "platform": "微博", "content": "one", "publish_time": "2026-11-10 10:00:00"},
            {"post_id": "b", "platform": "知乎", "content": "two", "publish_time": "2026-11-11 10:00:00"},
        ])
        bundle = DataService().acquire(RunConfig(data_dir=str(tmp_path), source="legacy", platforms=["微博"], max_posts=1))
    assert [post["post_id"] for post in bundle.posts] == ["a"]
    assert not bundle.truncated
