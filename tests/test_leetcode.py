import httpx
import pytest

from app.leetcode import (LeetCodeClient, LeetCodeError, PaidOnlyError, html_to_text, parse_slug_or_url,
                          split_content)


def test_list_problems_normalizes(lc_client):
    result = lc_client.list_problems(difficulty="medium", tags=["two-pointers"], limit=10)
    assert result["total"] == 4
    first = result["questions"][0]
    assert first == {
        "slug": "keep-two-copies", "number": "80", "title": "Keep Two Copies", "difficulty": "Medium",
        "paid_only": False, "ac_rate": 50.0,
        "tags": [{"name": "Array", "slug": "array"}, {"name": "Two Pointers", "slug": "two-pointers"}],
    }


def test_list_problems_sends_filters():
    seen = {}

    def handler(request):
        import json
        seen.update(json.loads(request.content)["variables"])
        return httpx.Response(200, json={"data": {"questionList": {"totalNum": 0, "data": []}}})

    client = LeetCodeClient(transport=httpx.MockTransport(handler))
    client.list_problems(difficulty="Easy", tags=["hash-table"], search="sum", limit=5, skip=10)
    assert seen["filters"] == {"difficulty": "EASY", "tags": ["hash-table"], "searchKeywords": "sum"}
    assert (seen["limit"], seen["skip"]) == (5, 10)


def test_get_problem_parses_sections(lc_client):
    p = lc_client.get_problem("keep-two-copies")
    assert p["number"] == "80"
    assert p["statement"] == "Given a sorted array nums, keep each value at most twice & return k."
    assert p["examples"] == [
        {"input": "nums = [1,1,1,2]", "output": "3, nums = [1,1,2,_]", "explanation": "k is 3."},
        {"input": "nums = [5]", "output": "1, nums = [5]", "explanation": None},
    ]
    assert p["constraints"] == "- 1 <= nums.length <= 3 * 10^4\n- nums is sorted."
    assert p["meta"]["name"] == "keepTwo"
    assert p["starter_code"].startswith("class Solution(object):")  # python 2 style, like the template
    assert p["testcases"] == ["[1,1,1,2]", "[5]"]


def test_paid_only_is_skipped(lc_client):
    with pytest.raises(PaidOnlyError):
        lc_client.get_problem("paid-one")


def test_unknown_problem(lc_client):
    with pytest.raises(LeetCodeError, match="No LeetCode problem"):
        lc_client.get_problem("does-not-exist")


@pytest.mark.parametrize("handler, message", [
    (lambda r: httpx.Response(503, text="down"), "HTTP 503"),
    (lambda r: httpx.Response(200, text="<html>not json</html>"), "not JSON"),
    (lambda r: httpx.Response(200, json={"errors": [{"message": "rate limited"}]}), "rate limited"),
    (lambda r: httpx.Response(200, json={"data": None}), "no data"),
])
def test_endpoint_failures_become_leetcode_error(handler, message):
    client = LeetCodeClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LeetCodeError, match=message):
        client.get_problem("anything")


def test_network_error_becomes_leetcode_error():
    def handler(request):
        raise httpx.ConnectError("no network", request=request)

    client = LeetCodeClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LeetCodeError, match="Could not reach LeetCode"):
        client.list_problems()


def test_timeout_becomes_leetcode_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    client = LeetCodeClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LeetCodeError, match="too long"):
        client.list_problems()


@pytest.mark.parametrize("text, expected", [
    ("https://leetcode.com/problems/two-sum/description/", ("slug", "two-sum")),
    ("leetcode.com/problems/rotate-array", ("slug", "rotate-array")),
    ("two-sum", ("slug", "two-sum")),
    ("Two Sum", ("slug", "two-sum")),
    ("0080", ("number", "80")),
])
def test_parse_slug_or_url(text, expected):
    assert parse_slug_or_url(text) == expected


def test_parse_slug_or_url_rejects_empty():
    with pytest.raises(ValueError):
        parse_slug_or_url("  !!  ")


def test_html_to_text_handles_sup_entities_and_pre():
    text = html_to_text("<p>a &lt; 10<sup>4</sup>&nbsp;ok</p><pre>x = 1\ny = 2</pre>")
    assert "a < 10^4 ok" in text
    assert "    x = 1\n    y = 2" in text


def test_split_content_follow_up():
    s = split_content("Do it.\n\nExample 1:\nInput: a = 1\nOutput: 2\n\nConstraints:\n- 1 <= a\n\nFollow up: faster?")
    assert s["statement"] == "Do it."
    assert s["examples"] == [{"input": "a = 1", "output": "2", "explanation": None}]
    assert s["constraints"] == "- 1 <= a"
    assert s["follow_up"] == "Follow up: faster?"
