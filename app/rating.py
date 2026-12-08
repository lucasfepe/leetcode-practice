"""Leaderboard points for a solved problem, from LeetCode's Easy / Medium / Hard label.

(An earlier version showed a 1-10 rating based on acceptance rate. It was
dropped: famous problems like Pascal's Triangle get a high acceptance rate
from copied answers, so the number misled more than it helped.)
"""

POINTS = {"easy": 1, "medium": 3, "hard": 5}
UNLABELLED_POINTS = 1  # manual problems without a label


def points(difficulty: str | None) -> int:
    return POINTS.get((difficulty or "").strip().lower(), UNLABELLED_POINTS)
