import json

import pytest
from pydantic import ValidationError

from src.agent import clean_links
from src.models import Ideas, Recommendation
from src.tools import brainstorm as t
from tests.fakes import URL, cite, idea, ideas, recommendation

KNOWN = {t.normalise(u): u for u in URL.values()}


def objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for v in node.values():
            yield from objects(v)
    elif isinstance(node, list):
        for v in node:
            yield from objects(v)


def test_every_object_schema_is_strict():
    for tool in t.tool_definitions()[1:]:
        assert tool["strict"] is True
        text = json.dumps(tool["input_schema"])
        assert "$ref" not in text and "$defs" not in text and "minLength" not in text
        for obj in objects(tool["input_schema"]):
            assert obj["additionalProperties"] is False
            assert set(obj["required"]) == set(obj["properties"])


def test_properties_called_title_survive():
    schema = t.tool_definitions()[3]["input_schema"]
    assert "title" in schema["properties"]["ideas"]["items"]["properties"]
    assert "title" in schema["properties"]["further_reading"]["items"]["properties"]


def test_tools_are_identical_every_time():
    assert json.dumps(t.tool_definitions()) == json.dumps(t.tool_definitions())


def test_search_is_direct_so_urls_are_visible():
    assert t.tool_definitions()[0]["allowed_callers"] == ["direct"]


@pytest.mark.parametrize("bad", [
    ideas(idea(kind="joke")), ideas(idea(title="  ")), {**ideas(), "extra": 1},
    ideas({k: v for k, v in idea().items() if k != "brown"}),
])
def test_bad_ideas_are_rejected(bad):
    with pytest.raises(ValidationError):
        Ideas.model_validate(bad)


def test_both_thinkers_are_required_in_a_recommendation():
    data = recommendation()
    del data["sinek"]
    with pytest.raises(ValidationError):
        Recommendation.model_validate(data)


@pytest.mark.parametrize("a,b", [
    ("https://www.x.org/a/", "http://x.org/a"), ("https://x.org/a?utm_source=q&p=1", "https://x.org/a?p=1"),
    ("https://x.org/a#part", "https://x.org/a"),
])
def test_same_page(a, b):
    assert t.normalise(a) == t.normalise(b)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://x.org", "nonsense", "", "http://[bad"])
def test_not_a_web_link(url):
    assert t.normalise(url) is None


def test_different_pages_stay_different():
    assert t.normalise("https://x.org/a?p=1") != t.normalise("https://x.org/a?p=2")


def test_check_links_restores_the_searched_url():
    data = ideas(idea(sinek=URL["circle"] + "/?utm_source=x"))
    assert t.check_links(data, KNOWN) == []
    assert data["ideas"][0]["sinek"]["url"] == URL["circle"]


def test_invented_links_are_found_and_removed():
    data = ideas(idea(brown="https://made.up/x"), reading=[{"title": "R", "url": "https://made.up/y"}])
    assert t.check_links(data, KNOWN) == ["https://made.up/x", "https://made.up/y"]
    assert t.strip_unknown_links(data, KNOWN) == 2
    assert data["ideas"][0]["brown"]["url"] is None and data["further_reading"] == []
    assert data["ideas"][0]["sinek"]["url"] == URL["circle"]


def test_recommendation_links_are_checked_too():
    assert t.check_links(recommendation(sinek=cite("https://made.up")), KNOWN) == ["https://made.up"]


def test_clean_links_in_text():
    out = clean_links(f"See [good]({URL['vuln']}), [bad](https://made.up/z) and https://made.up/q.", KNOWN)
    assert out == f"See [good]({URL['vuln']}), bad and (link not found)."
