"""Suggests the next problem.

Score = topics you've practised less (bonus shrinks with each problem done)
      + topics that match patterns you've already learned
      + a nudge toward Easy/Medium.
"""

import json
from collections import Counter

from . import db
from .leetcode import LeetCodeClient, LeetCodeError

# Pattern -> LeetCode tag slugs (and title words) it usually shows up in.
PATTERN_TAGS: dict[str, dict] = {
    "read/write pointers": {"tags": ["two-pointers"], "weak": ["array"],
                            "words": ["remove", "duplicate", "move zeroes", "in-place"]},
    "set lookup": {"tags": ["hash-table"], "weak": ["array", "string"],
                   "words": ["contains duplicate", "unique", "distinct", "missing", "intersection"]},
    "running max/min": {"tags": ["prefix-sum"], "weak": ["array", "greedy", "dynamic-programming"],
                        "words": ["stock", "profit", "maximum subarray", "consecutive", "running"]},
    "climb-then-descend": {"tags": [], "weak": ["array", "two-pointers", "binary-search"],
                           "words": ["mountain", "peak", "bitonic"]},
}

# Tags we fetch candidates from when the local catalog is thin.
CORE_TAGS = ["array", "two-pointers", "hash-table", "string", "sliding-window", "prefix-sum", "greedy",
             "binary-search", "stack", "sorting"]

DIFFICULTY_BONUS = {"Easy": 0.6, "Medium": 0.4, "Hard": -1.0}


def practised_tag_counts(conn: db.Conn, user_id: int) -> Counter:
    counts: Counter = Counter()
    rows = conn.execute("SELECT p.tags FROM progress pr JOIN problems p ON p.slug = pr.slug WHERE pr.user_id = ?",
                        (user_id,)).fetchall()
    for row in rows:
        for t in json.loads(row["tags"] or "[]"):
            counts[t["slug"]] += 1
    return counts


def refresh_candidates(conn: db.Conn, client: LeetCodeClient, learned: list[str]) -> str | None:
    """Pull free Easy/Medium problems for core + learned-pattern tags into the catalog."""
    tags = list(CORE_TAGS)
    for pattern in learned:
        spec = PATTERN_TAGS.get(pattern, {})
        tags += spec.get("tags", []) + spec.get("weak", [])
    try:
        for tag in dict.fromkeys(tags):
            for q in client.list_problems(tags=[tag], limit=100)["questions"]:
                db.upsert_problem_summary(conn, q)
    except LeetCodeError as e:
        return str(e)
    return None


def suggest(conn: db.Conn, user_id: int, limit: int = 5) -> list[dict]:
    learned = db.get_setting(conn, user_id, "learned_patterns") or []
    practised = practised_tag_counts(conn, user_id)
    started = {r["slug"] for r in conn.execute("SELECT slug FROM progress WHERE user_id = ?", (user_id,)).fetchall()}

    scored = []
    rows = conn.execute("SELECT * FROM problems WHERE paid_only = 0 AND source = 'leetcode'").fetchall()
    for row in rows:
        p = db.problem_from_row(row)
        if p["slug"] in started:
            continue
        tag_slugs = [t["slug"] for t in p["tags"]]
        if not tag_slugs:
            continue
        reasons = []
        fresh = max(1.0 / (1 + practised[t]) for t in tag_slugs)
        least = min(tag_slugs, key=lambda t: practised[t])
        score = 1.2 * fresh
        if practised[least] == 0:
            reasons.append(f"new topic for you: {_tag_name(p, least)}")
        else:
            reasons.append(f"you've done {practised[least]} {_tag_name(p, least)} problem(s)")

        matched = None
        title = p["title"].lower()
        for pattern in learned:
            spec = PATTERN_TAGS.get(pattern, {})
            strong = bool(set(spec.get("tags", [])) & set(tag_slugs))
            weak = bool(set(spec.get("weak", [])) & set(tag_slugs))
            words = any(w in title for w in spec.get("words", []))
            weight = 1.6 if (strong or weak) and words else 0.8 if strong else 0.0
            if weight and (matched is None or weight > matched[1]):
                matched = (pattern, weight)
        if matched:
            score += matched[1]
            reasons.append(f"builds on a pattern you know: {matched[0]}")
        score += DIFFICULTY_BONUS.get(p["difficulty"], 0)
        if p.get("ac_rate"):
            score += (p["ac_rate"] - 50) / 100  # slightly prefer friendlier problems
        scored.append({
            "slug": p["slug"], "number": p["number"], "title": p["title"], "difficulty": p["difficulty"],
            "ac_rate": p.get("ac_rate"),
            "tags": p["tags"], "score": round(score, 3), "reasons": reasons,
        })
    scored.sort(key=lambda s: (-s["score"], int(s["number"] or 99999)))
    return scored[:limit]


def _tag_name(p: dict, slug: str) -> str:
    return next((t["name"] for t in p["tags"] if t["slug"] == slug), slug)
