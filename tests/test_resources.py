"""Static assets must ship in the wheel and be reachable via importlib.resources."""
from importlib.resources import files

from sentifox.core.config import STOPWORDS_PATH


def test_stopwords_resource_is_readable():
    resource = files("sentifox.assets").joinpath("stopwords.txt")
    text = resource.read_text(encoding="utf-8")
    assert "的" in text
    assert len(text.splitlines()) > 50


def test_config_stopwords_path_points_at_packaged_asset():
    with open(STOPWORDS_PATH, encoding="utf-8") as handle:
        assert "的" in handle.read()


def test_bundled_javascript_and_css_assets():
    base = files("sentifox.assets").joinpath("lib")
    expected = {
        "bindings/utils.js",
        "tom-select/tom-select.complete.min.js",
        "tom-select/tom-select.css",
        "vis-9.1.2/vis-network.min.js",
        "vis-9.1.2/vis-network.css",
    }
    for relative in expected:
        resource = base.joinpath(*relative.split("/"))
        assert resource.is_file(), relative
        assert len(resource.read_bytes()) > 100, relative
