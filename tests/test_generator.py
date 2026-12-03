import ast
from pathlib import Path

import pytest

from app import generator
from app.generator import (build_asserts, create_practice_file, kept_prefix_literal, method_stub,
                           practice_filename, py_literal, render_practice_file)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (ROOT / "_template.py").read_text(encoding="utf-8")


def solution_methods(src: str) -> dict[str, list[ast.stmt]]:
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Solution")
    return {f.name: f.body for f in cls.body if isinstance(f, ast.FunctionDef)}


def main_block(src: str) -> str:
    return src[src.index('if __name__ == "__main__":'):]


@pytest.mark.parametrize("number, slug, expected", [
    ("80", "remove-duplicates-from-sorted-array-ii", "0080_remove_duplicates_from_sorted_array_ii.py"),
    ("1", "two-sum", "0001_two_sum.py"),
    ("2235", "add-two-integers", "2235_add_two_integers.py"),
    (None, "custom-keep-at-most-two", "custom_keep_at_most_two.py"),
    (None, "my-problem", "custom_my_problem.py"),
])
def test_practice_filename(number, slug, expected):
    assert practice_filename(number, slug) == expected


@pytest.mark.parametrize("text, expected", [
    ("[1,2,3]", "[1, 2, 3]"), ("true", "True"), ("false", "False"), ("null", "None"),
    ('"abc"', "'abc'"), ("[[1,2],[3]]", "[[1, 2], [3]]"), ("2.50000", "2.5"), ("-7", "-7"),
])
def test_py_literal(text, expected):
    assert py_literal(text) == expected


def test_kept_prefix_literal_drops_placeholders():
    assert kept_prefix_literal("[1,1,2,2,3,_]") == "[1, 1, 2, 2, 3]"
    assert kept_prefix_literal("[0,0,1,_,_]") == "[0, 0, 1]"
    assert kept_prefix_literal("[5]") == "[5]"


def test_method_stub_only_contains_pass():
    starter = 'class Solution(object):\n    def keepTwo(self, nums):\n        """\n        :type nums: List[int]\n        :rtype: int\n        """\n        '
    stub = method_stub(starter)
    body = solution_methods(stub)["keepTwo"]
    assert isinstance(body[0], ast.Expr)  # LeetCode's type docstring is kept
    assert len(body) == 2 and isinstance(body[1], ast.Pass)


def test_method_stub_multiple_methods_and_no_starter():
    starter = "class Solution(object):\n    def a(self, x):\n        \n    def b(self, y):\n        "
    methods = solution_methods(method_stub(starter))
    assert all(len(b) == 1 and isinstance(b[0], ast.Pass) for b in methods.values())
    assert set(methods) == {"a", "b"}
    assert solution_methods(method_stub(None, "solve", "nums, k"))["solve"][0].__class__ is ast.Pass


def test_render_in_place_problem(lc_client):
    p = lc_client.get_problem("keep-two-copies")
    src = render_practice_file(p, TEMPLATE)
    ast.parse(src)  # valid Python
    doc = ast.get_docstring(ast.parse(src))
    assert doc.startswith("Problem: 80 - Keep Two Copies")
    assert "keep each value at most twice" in doc
    assert "Input:  nums = [1,1,1,2]" in doc and "Output: 3, nums = [1,1,2,_]" in doc
    assert "Constraints:" in doc
    # an empty plan section, then empty Time / Space lines
    plan = doc[doc.index("Plain-English plan:"):doc.index("Time:")]
    assert plan.strip() == "Plain-English plan:"
    assert "\nTime:\nSpace:" in doc
    # stub only contains pass
    body = solution_methods(src)["keepTwo"]
    assert [type(s) for s in body] == [ast.Expr, ast.Pass]
    # return value and in-place result are both checked
    main = main_block(src)
    assert "nums = [1, 1, 1, 2]\n    k = s.keepTwo(nums)\n    assert k == 3, k\n" in main
    assert "assert nums[:k] == [1, 1, 2], nums[:k]" in main
    assert "assert nums[:k] == [5], nums[:k]" in main
    assert main.rstrip().endswith('print("All tests passed")')


def test_render_void_problem_checks_array(lc_client):
    src = render_practice_file(lc_client.get_problem("shift-right"), TEMPLATE)
    main = main_block(src)
    assert "nums = [1, 2, 3]\n    k = 1\n    s.shift(nums, k)\n    assert nums == [3, 1, 2], nums" in main


def test_render_return_problem(lc_client):
    src = render_practice_file(lc_client.get_problem("pair-sum"), TEMPLATE)
    main = main_block(src)
    assert "result = s.hasPair(nums, target)\n    assert result == True, result" in main
    assert "assert result == False, result" in main


def test_generated_stub_fails_its_asserts(lc_client, tmp_path):
    """The stub returns None, so running the generated file must fail, not pass by accident."""
    from app.runner import run_file

    p = lc_client.get_problem("pair-sum")
    path, created = create_practice_file(p, tmp_path / "problems", ROOT / "_template.py")
    assert created and path.name == "0001_pair_sum.py"
    result = run_file(path, timeout=20)
    assert not result["all_passed"]
    assert result["failed"] == 2


def test_create_does_not_overwrite(lc_client, tmp_path):
    p = lc_client.get_problem("keep-two-copies")
    path, created = create_practice_file(p, tmp_path, ROOT / "_template.py")
    path.write_text("# my work", encoding="utf-8")
    again, created_again = create_practice_file(p, tmp_path, ROOT / "_template.py")
    assert again == path and not created_again
    assert path.read_text(encoding="utf-8") == "# my work"


def test_missing_template_uses_default(lc_client, tmp_path):
    p = lc_client.get_problem("keep-two-copies")
    path, _ = create_practice_file(p, tmp_path, tmp_path / "missing_template.py")
    src = path.read_text(encoding="utf-8")
    ast.parse(src)
    assert "Plain-English plan:" in src and "Time:" in src


def test_unsupported_types_become_todo():
    meta = {"name": "f", "params": [{"name": "head", "type": "ListNode"}], "return": {"type": "ListNode"}}
    lines = build_asserts(meta, ["[1,2]"], [{"input": "head = [1,2]", "output": "[2,1]"}])
    assert lines[0].startswith("# TODO")
    assert not any(l.startswith("assert") for l in lines)


def test_unparseable_example_becomes_todo():
    meta = {"name": "f", "params": [{"name": "s", "type": "string"}], "return": {"type": "integer"}}
    lines = build_asserts(meta, ["'unquoted"], [{"input": "s = ?", "output": "3"}])
    assert lines[0].startswith("# Example 1: TODO")


def test_docstring_is_escaped():
    p = {"slug": "x", "number": "5", "title": "Quotes", "statement": 'Say """hi""" and \\n', "examples": [],
         "testcases": [], "meta": None, "source": "leetcode", "tags": []}
    src = render_practice_file(p, TEMPLATE)
    assert 'Say """hi""" and \\n' in ast.get_docstring(ast.parse(src))


def test_manual_problem_asserts():
    p = {"slug": "custom-sum", "number": None, "title": "Sum", "statement": "Add.", "examples": [],
         "source": "manual", "method": "add", "params": "a, b", "examples_raw": "1, 2 -> 3\nbad line", "tags": []}
    src = render_practice_file(p, TEMPLATE)
    ast.parse(src)
    assert "def add(self, a, b):\n        pass" in src
    assert "assert s.add(1, 2) == 3" in src
    assert "# TODO example 2: bad line" in src


def test_generator_never_writes_solution_code(lc_client):
    for slug in ("keep-two-copies", "shift-right", "pair-sum"):
        src = render_practice_file(lc_client.get_problem(slug), TEMPLATE)
        for body in solution_methods(src).values():
            assert all(isinstance(s, (ast.Pass, ast.Expr)) for s in body)
    default_methods = solution_methods(generator.DEFAULT_TEMPLATE)
    assert all(isinstance(s, ast.Pass) for b in default_methods.values() for s in b)


def test_runner_does_not_print_success_after_failure(tmp_path):
    from app.runner import run_file

    f = tmp_path / "x.py"
    f.write_text('if __name__ == "__main__":\n    assert 1 == 2\n    print("All tests passed")\n', encoding="utf-8")
    result = run_file(f, timeout=20)
    assert result["failed"] == 1
    assert "All tests passed" not in result["stdout"]
    f.write_text('if __name__ == "__main__":\n    assert 1 == 1\n    print("All tests passed")\n', encoding="utf-8")
    result = run_file(f, timeout=20)
    assert result["all_passed"] and "All tests passed" in result["stdout"]
