import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Synthetic responses shaped like LeetCode's GraphQL output (not real problem text).
IN_PLACE_QUESTION = {
    "questionFrontendId": "80",
    "title": "Keep Two Copies",
    "titleSlug": "keep-two-copies",
    "difficulty": "Medium",
    "isPaidOnly": False,
    "content": (
        "<p>Given a sorted array <code>nums</code>, keep each value at most <strong>twice</strong>"
        " &amp; return <code>k</code>.</p>\n<p>&nbsp;</p>\n"
        "<p><strong class=\"example\">Example 1:</strong></p>\n<pre>\n<strong>Input:</strong> nums = [1,1,1,2]\n"
        "<strong>Output:</strong> 3, nums = [1,1,2,_]\n<strong>Explanation:</strong> k is 3.\n</pre>\n"
        "<p><strong class=\"example\">Example 2:</strong></p>\n<pre>\n<strong>Input:</strong> nums = [5]\n"
        "<strong>Output:</strong> 1, nums = [5]\n</pre>\n"
        "<p><strong>Constraints:</strong></p>\n<ul>\n\t<li><code>1 &lt;= nums.length &lt;= 3 * 10<sup>4</sup></code></li>\n"
        "\t<li><code>nums</code> is sorted.</li>\n</ul>\n"
    ),
    "topicTags": [{"name": "Array", "slug": "array"}, {"name": "Two Pointers", "slug": "two-pointers"}],
    "codeSnippets": [
        {"langSlug": "python3", "code": "class Solution:\n    def keepTwo(self, nums: List[int]) -> int:\n        "},
        {"langSlug": "python", "code": "class Solution(object):\n    def keepTwo(self, nums):\n        \"\"\"\n        :type nums: List[int]\n        :rtype: int\n        \"\"\"\n        "},
    ],
    "exampleTestcaseList": ["[1,1,1,2]", "[5]"],
    "metaData": json.dumps({
        "name": "keepTwo",
        "params": [{"name": "nums", "type": "integer[]"}],
        "return": {"type": "integer"},
        "output": {"paramindex": 0, "size": "ret"},
    }),
}

VOID_QUESTION = {
    **IN_PLACE_QUESTION,
    "questionFrontendId": "189",
    "title": "Shift Right",
    "titleSlug": "shift-right",
    "content": (
        "<p>Shift <code>nums</code> right by <code>k</code>.</p>"
        "<p><strong class=\"example\">Example 1:</strong></p><pre><strong>Input:</strong> nums = [1,2,3], k = 1\n"
        "<strong>Output:</strong> [3,1,2]\n</pre>"
    ),
    "codeSnippets": [{"langSlug": "python", "code": "class Solution(object):\n    def shift(self, nums, k):\n        \"\"\"\n        :rtype: None Do not return anything, modify nums in-place instead.\n        \"\"\"\n        "}],
    "exampleTestcaseList": ["[1,2,3]\n1"],
    "metaData": json.dumps({
        "name": "shift",
        "params": [{"name": "nums", "type": "integer[]"}, {"name": "k", "type": "integer"}],
        "return": {"type": "void"},
        "output": {"paramindex": 0},
    }),
}

RETURN_QUESTION = {
    **IN_PLACE_QUESTION,
    "questionFrontendId": "1",
    "title": "Pair Sum",
    "titleSlug": "pair-sum",
    "content": (
        "<p>Return whether a pair sums to <code>target</code>.</p>"
        "<p><strong class=\"example\">Example 1:</strong></p><pre><strong>Input:</strong> nums = [1,2], target = 3\n"
        "<strong>Output:</strong> true\n</pre>"
        "<p><strong class=\"example\">Example 2:</strong></p><pre><strong>Input:</strong> nums = [1], target = 3\n"
        "<strong>Output:</strong> false\n</pre>"
    ),
    "codeSnippets": [{"langSlug": "python", "code": "class Solution(object):\n    def hasPair(self, nums, target):\n        "}],
    "exampleTestcaseList": ["[1,2]\n3", "[1]\n3"],
    "metaData": json.dumps({
        "name": "hasPair",
        "params": [{"name": "nums", "type": "integer[]"}, {"name": "target", "type": "integer"}],
        "return": {"type": "boolean"},
    }),
}

PAID_QUESTION = {**IN_PLACE_QUESTION, "titleSlug": "paid-one", "isPaidOnly": True}

QUESTIONS = {q["titleSlug"]: q for q in (IN_PLACE_QUESTION, VOID_QUESTION, RETURN_QUESTION, PAID_QUESTION)}


def graphql_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    query, variables = body["query"], body.get("variables") or {}
    if "questionList" in query:
        data = [
            {"questionFrontendId": q["questionFrontendId"], "title": q["title"], "titleSlug": q["titleSlug"],
             "difficulty": q["difficulty"], "isPaidOnly": q["isPaidOnly"], "acRate": 50.0,
             "topicTags": q["topicTags"]}
            for q in QUESTIONS.values()
        ]
        return httpx.Response(200, json={"data": {"questionList": {"totalNum": len(data), "data": data}}})
    if "question(" in query:
        return httpx.Response(200, json={"data": {"question": QUESTIONS.get(variables["titleSlug"])}})
    return httpx.Response(400, json={"errors": [{"message": "unknown query"}]})


@pytest.fixture
def lc_client():
    from app.leetcode import LeetCodeClient

    client = LeetCodeClient(transport=httpx.MockTransport(graphql_handler))
    yield client
    client.close()


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    """An empty database: SQLite in tmp_path, or Postgres when TEST_DATABASE_URL is set (its tables get wiped)."""
    from app import config, db

    url = __import__("os").environ.get("TEST_DATABASE_URL", "")
    monkeypatch.setattr(config, "DATABASE_URL", url)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    if url:
        import psycopg

        with psycopg.connect(url, autocommit=True) as raw:
            raw.execute("DROP SCHEMA public CASCADE")
            raw.execute("CREATE SCHEMA public")
    db.init()
    yield db
