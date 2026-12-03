"""Client for LeetCode's public GraphQL endpoint, plus HTML-to-text parsing.

Every network failure is turned into LeetCodeError so callers can fall back
to the local cache or to a manually pasted problem.
"""

import json
import re
from html.parser import HTMLParser

import httpx

GRAPHQL_URL = "https://leetcode.com/graphql"
HEADERS = {
    "Content-Type": "application/json",
    "Referer": "https://leetcode.com/problemset/",
    "User-Agent": "Mozilla/5.0 (local leetcode-coach)",
}

LIST_QUERY = """
query problemList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
  questionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, filters: $filters) {
    totalNum
    data {
      questionFrontendId
      title
      titleSlug
      difficulty
      isPaidOnly
      acRate
      topicTags { name slug }
    }
  }
}
"""

QUESTION_QUERY = """
query question($titleSlug: String!) {
  question(titleSlug: $titleSlug) {
    questionFrontendId
    title
    titleSlug
    difficulty
    isPaidOnly
    content
    topicTags { name slug }
    codeSnippets { langSlug code }
    exampleTestcaseList
    metaData
  }
}
"""

TAGS_QUERY = "query { questionTopicTags { edges { node { name slug } } } }"

DIFFICULTIES = {"easy": "EASY", "medium": "MEDIUM", "hard": "HARD"}


class LeetCodeError(Exception):
    """LeetCode could not be reached or returned something unusable."""


class PaidOnlyError(LeetCodeError):
    """The problem is paid-only; we skip those."""


class LeetCodeClient:
    def __init__(self, transport: httpx.BaseTransport | None = None, timeout: float = 15.0):
        self._client = httpx.Client(transport=transport, timeout=timeout, headers=HEADERS)

    def close(self) -> None:
        self._client.close()

    def _post(self, query: str, variables: dict | None = None) -> dict:
        try:
            resp = self._client.post(GRAPHQL_URL, json={"query": query, "variables": variables or {}})
            resp.raise_for_status()
            payload = resp.json()
        except httpx.TimeoutException as e:
            raise LeetCodeError("LeetCode took too long to answer.") from e
        except httpx.HTTPStatusError as e:
            raise LeetCodeError(f"LeetCode answered with HTTP {e.response.status_code}.") from e
        except httpx.HTTPError as e:
            raise LeetCodeError(f"Could not reach LeetCode ({type(e).__name__}).") from e
        except ValueError as e:
            raise LeetCodeError("LeetCode returned something that is not JSON.") from e
        if not isinstance(payload, dict):
            raise LeetCodeError("LeetCode returned an unexpected response.")
        if payload.get("errors"):
            msg = "; ".join(str(err.get("message", err)) for err in payload["errors"])
            raise LeetCodeError(f"LeetCode returned an error: {msg}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise LeetCodeError("LeetCode returned no data.")
        return data

    def list_problems(
        self,
        difficulty: str | None = None,
        tags: list[str] | None = None,
        search: str | None = None,
        limit: int = 50,
        skip: int = 0,
    ) -> dict:
        filters: dict = {}
        if difficulty:
            d = DIFFICULTIES.get(difficulty.lower())
            if d:
                filters["difficulty"] = d
        if tags:
            filters["tags"] = tags
        if search:
            filters["searchKeywords"] = search
        data = self._post(
            LIST_QUERY,
            {"categorySlug": "", "limit": limit, "skip": skip, "filters": filters},
        )
        ql = data.get("questionList") or {}
        questions = [normalize_summary(q) for q in ql.get("data") or []]
        return {"total": ql.get("totalNum", len(questions)), "questions": questions}

    def get_problem(self, slug: str) -> dict:
        data = self._post(QUESTION_QUERY, {"titleSlug": slug})
        q = data.get("question")
        if not q:
            raise LeetCodeError(f"No LeetCode problem called '{slug}'.")
        if q.get("isPaidOnly"):
            raise PaidOnlyError(f"'{q.get('title', slug)}' is paid-only, so it is skipped.")
        return normalize_detail(q)

    def topic_tags(self) -> list[dict]:
        data = self._post(TAGS_QUERY)
        edges = (data.get("questionTopicTags") or {}).get("edges") or []
        return [e["node"] for e in edges if e.get("node")]

    def find_by_number(self, number: str) -> dict | None:
        result = self.list_problems(search=number, limit=20)
        for q in result["questions"]:
            if q["number"] == number:
                return q
        return None


# ------------------------------------------------------------------ helpers

_SLUG_RE = re.compile(r"leetcode\.com/problems/([a-z0-9-]+)")


def parse_slug_or_url(text: str) -> tuple[str, str]:
    """Return ("slug", value) or ("number", value) from user input."""
    text = text.strip()
    m = _SLUG_RE.search(text)
    if m:
        return "slug", m.group(1)
    if re.fullmatch(r"\d+", text):
        return "number", str(int(text))
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not slug:
        raise ValueError("Give a LeetCode URL, slug or problem number.")
    return "slug", slug


def normalize_summary(q: dict) -> dict:
    return {
        "slug": q["titleSlug"],
        "number": q.get("questionFrontendId"),
        "title": q["title"],
        "difficulty": q.get("difficulty"),
        "paid_only": bool(q.get("isPaidOnly")),
        "ac_rate": q.get("acRate"),
        "tags": [{"name": t["name"], "slug": t["slug"]} for t in q.get("topicTags") or []],
    }


def normalize_detail(q: dict) -> dict:
    sections = split_content(html_to_text(q.get("content") or ""))
    snippets = {s["langSlug"]: s["code"] for s in q.get("codeSnippets") or []}
    meta = None
    if q.get("metaData"):
        try:
            meta = json.loads(q["metaData"])
        except ValueError:
            meta = None
    return {
        "slug": q["titleSlug"],
        "number": q.get("questionFrontendId"),
        "title": q["title"],
        "difficulty": q.get("difficulty"),
        "paid_only": bool(q.get("isPaidOnly")),
        "tags": [{"name": t["name"], "slug": t["slug"]} for t in q.get("topicTags") or []],
        "content_html": q.get("content"),
        "statement": sections["statement"],
        "examples": sections["examples"],
        "constraints": sections["constraints"],
        "follow_up": sections["follow_up"],
        "testcases": q.get("exampleTestcaseList") or [],
        "starter_code": snippets.get("python") or snippets.get("python3"),
        "meta": meta,
        "source": "leetcode",
    }


class _TextExtractor(HTMLParser):
    BLOCK_END = {"p", "div", "pre", "ul", "ol", "li", "h1", "h2", "h3", "h4", "table", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.in_pre = 0

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag == "sup":
            self.parts.append("^")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "pre":
            self.in_pre += 1
            self.parts.append("\n")
        elif tag == "img":
            alt = dict(attrs).get("alt") or "image"
            self.parts.append(f"[{alt}]")
        elif tag in ("p", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.in_pre = max(0, self.in_pre - 1)
        if tag in self.BLOCK_END:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_pre:
            # Indent preformatted lines so later wrapping leaves them alone.
            data = "\n".join(("    " + line) if line.strip() else line for line in data.split("\n"))
        self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ").replace("\r", "")
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(\n- [^\n]*)\n\n(?=- )", r"\1\n", text)  # tight bullet lists
    text = re.sub(r"(\n- [^\n]*)\n\n(?=- )", r"\1\n", text)  # (overlapping matches)
    return text.strip()


_EXAMPLE_HDR = re.compile(r"^\s*Example\s*\d*\s*:\s*$", re.M)
_CONSTRAINTS_HDR = re.compile(r"^\s*Constraints\s*:\s*$", re.M)
_FOLLOW_UP_HDR = re.compile(r"^\s*Follow[\s-]*up\s*:?", re.M | re.I)


def split_content(text: str) -> dict:
    """Split LeetCode's problem text into statement / examples / constraints / follow-up."""
    follow_up = None
    m = _FOLLOW_UP_HDR.search(text)
    if m:
        follow_up = text[m.start():].strip()
        text = text[: m.start()]
    constraints = None
    m = _CONSTRAINTS_HDR.search(text)
    if m:
        constraints = text[m.end():].strip()
        text = text[: m.start()]
    examples_text = ""
    m = _EXAMPLE_HDR.search(text)
    if m:
        examples_text = text[m.start():]
        text = text[: m.start()]
    return {
        "statement": text.strip(),
        "examples": parse_examples(examples_text),
        "constraints": constraints,
        "follow_up": follow_up,
    }


def parse_examples(text: str) -> list[dict]:
    blocks = [b for b in _EXAMPLE_HDR.split(text) if b.strip()]
    examples = []
    for block in blocks:
        block = "\n".join(line.strip() for line in block.strip().split("\n"))
        inp = _field(block, "Input", ("Output",))
        out = _field(block, "Output", ("Explanation",))
        expl = _field(block, "Explanation", ())
        if inp is None and out is None:
            continue
        examples.append({"input": inp or "", "output": out or "", "explanation": expl})
    return examples


def _field(block: str, name: str, stop_at: tuple[str, ...]) -> str | None:
    m = re.search(rf"(?:^|\n)\s*{name}\s*:\s*", block)
    if not m:
        return None
    rest = block[m.end():]
    end = len(rest)
    for stop in stop_at:
        sm = re.search(rf"\n\s*{stop}\s*:", rest)
        if sm:
            end = min(end, sm.start())
    return rest[:end].strip()
