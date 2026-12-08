"""A 1-10 difficulty rating, finer than LeetCode's Easy / Medium / Hard.

Each LeetCode label gets its own part of the scale (Easy 1-3, Medium 4-7,
Hard 8-10), and the acceptance rate decides where a problem sits inside its
part: the fewer submissions that pass, the harder it is. The cut-offs split
each label into equal-sized groups, measured on all 4,138 LeetCode problems in
December 2026 (for example a third of Easy problems are accepted 78% of the
time or more; those are 1s).

Acceptance rate is only a rough guide (old, famous problems get many easy
submissions), so treat the number as a hint, not a measurement.
"""

# (lowest acceptance % for this rating, rating), easiest first.
BANDS = {
    "easy": [(78.0, 1), (65.0, 2), (0.0, 3)],
    "medium": [(68.0, 4), (58.0, 5), (47.0, 6), (0.0, 7)],
    "hard": [(55.0, 8), (42.0, 9), (0.0, 10)],
}
# No acceptance rate (manual problems with a label): the middle of the label.
MIDDLE = {"easy": 2, "medium": 5, "hard": 9}
# Points on the leaderboard for a solved problem that has no rating at all.
UNRATED_POINTS = 1


def rating(difficulty: str | None, ac_rate: float | None) -> int | None:
    label = (difficulty or "").strip().lower()
    if label not in BANDS:
        return None
    if ac_rate is None:
        return MIDDLE[label]
    for lowest, value in BANDS[label]:
        if ac_rate >= lowest:
            return value
    return BANDS[label][-1][1]


def with_rating(p: dict) -> dict:
    return {**p, "rating": rating(p.get("difficulty"), p.get("ac_rate"))}


def points(difficulty: str | None, ac_rate: float | None) -> int:
    return rating(difficulty, ac_rate) or UNRATED_POINTS
