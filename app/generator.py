"""Builds problems/<NNNN>_<snake_name>.py from _template.py.

The method stub only contains `pass`: this module never writes solution code.
"""

import ast
import json
import re
import shutil
import subprocess
import textwrap
from itertools import zip_longest
from pathlib import Path

WRAP = 76

# Used only if _template.py is missing or no longer has the expected shape.
DEFAULT_TEMPLATE = '''"""
Problem: <number> - <title>

<Paste the problem statement here.>

Examples:
    <input> -> <expected output>

Plain-English plan:

Time:
Space:
"""


class Solution(object):
    def solve(self, nums):
        pass


if __name__ == "__main__":
    s = Solution()

    # Replace these with the problem's examples.
    assert s.solve([1, 2, 3]) == None

    print("All tests passed")
'''

UNSUPPORTED_TYPES = ("ListNode", "TreeNode", "Node")


def snake_case(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "problem"


def practice_filename(number: str | None, slug: str) -> str:
    name = snake_case(slug)
    if number and str(number).isdigit():
        return f"{int(number):04d}_{name}.py"
    if name.startswith("custom_"):
        return f"{name}.py"
    return f"custom_{name}.py"


# ------------------------------------------------------------ literals

def py_literal(text: str) -> str:
    """Turn a LeetCode value (JSON-ish) into Python source, e.g. 'true' -> 'True'."""
    text = text.strip()
    try:
        return repr(json.loads(text))
    except ValueError:
        pass
    try:
        return repr(ast.literal_eval(text))
    except (ValueError, SyntaxError):
        raise ValueError(f"cannot read {text!r} as a value") from None


_UNDERSCORE = re.compile(r"(?<=[\[,])\s*_\s*(?=[,\]])")


def kept_prefix_literal(array_text: str) -> str:
    """'[1,1,2,2,3,_]' -> '[1, 1, 2, 2, 3]' (drop the "don't care" slots)."""
    values = json.loads(_UNDERSCORE.sub("null", array_text.strip()))
    if not isinstance(values, list):
        raise ValueError("not a list")
    return repr([v for v in values if v is not None])


_RET_AND_ARRAY = re.compile(r"^\s*(?P<ret>.+?)\s*,\s*(?P<name>\w+)\s*=\s*(?P<arr>\[.*\])\s*$", re.S)


# ------------------------------------------------------------ asserts

def build_asserts(meta: dict | None, testcases: list[str], examples: list[dict]) -> list[str]:
    """Return the lines (unindented) that go in the `if __name__ == "__main__":` block."""
    outputs = [e.get("output", "") for e in examples]
    if not meta or "params" not in meta or meta.get("classname") or meta.get("systemdesign"):
        return _todo_lines(examples, "This problem's examples could not be turned into asserts automatically.")
    params = meta["params"]
    ret_type = (meta.get("return") or {}).get("type", "")
    types = [p.get("type", "") for p in params] + [ret_type]
    if any(u in t for t in types for u in UNSUPPORTED_TYPES):
        return _todo_lines(examples, "Linked lists and trees need helper code; write these asserts yourself.")

    method = meta.get("name", "solve")
    out_info = meta.get("output") or {}
    names = [p["name"] for p in params]
    lines: list[str] = []
    for i, (case, output) in enumerate(zip_longest(testcases, outputs), start=1):
        try:
            if case is None or output is None:
                raise ValueError("example input/output missing")
            values = case.split("\n")
            if len(values) != len(params):
                raise ValueError("wrong number of inputs")
            block = [f"# Example {i}"]
            block += [f"{n} = {py_literal(v)}" for n, v in zip(names, values)]
            call = f"s.{method}({', '.join(names)})"

            if ret_type == "void":
                target = names[out_info.get("paramindex", 0)]
                block.append(call)
                block.append(f"assert {target} == {py_literal(output)}, {target}")
            elif out_info.get("size") == "ret":
                target = names[out_info.get("paramindex", 0)]
                rv = "k" if "k" not in names else "result"
                m = _RET_AND_ARRAY.match(output)
                ret_text = m.group("ret") if m else output
                block.append(f"{rv} = {call}")
                block.append(f"assert {rv} == {py_literal(ret_text)}, {rv}")
                if m:
                    block.append(
                        f"assert {target}[:{rv}] == {kept_prefix_literal(m.group('arr'))}, {target}[:{rv}]"
                    )
            else:
                block.append(f"result = {call}")
                block.append(f"assert result == {py_literal(output)}, result")
            lines += block + [""]
        except (ValueError, KeyError, IndexError) as e:
            raw_in = case.replace("\n", ", ") if case else "?"
            lines += [f"# Example {i}: TODO write this assert yourself ({e}).",
                      f"#   input:  {raw_in}", f"#   output: {output}", ""]
    return lines or _todo_lines(examples, "No examples found.")


def _todo_lines(examples: list[dict], reason: str) -> list[str]:
    lines = [f"# TODO: {reason}"]
    for i, ex in enumerate(examples, start=1):
        lines.append(f"# Example {i}: {ex.get('input', '')}  ->  {ex.get('output', '')}")
    return lines + [""]


def build_manual_asserts(method: str, examples_text: str) -> list[str]:
    """Manual problems: lines like `[1,2,3], 2 -> 5` become asserts."""
    lines: list[str] = []
    for i, raw in enumerate([l for l in examples_text.splitlines() if l.strip()], start=1):
        if "->" not in raw:
            lines.append(f"# TODO example {i}: {raw.strip()}")
            continue
        args, expected = raw.rsplit("->", 1)
        try:
            arg_values = ast.literal_eval(f"({args.strip()},)")
            exp = py_literal(expected)
            arg_src = ", ".join(repr(a) for a in arg_values)
            lines.append(f"assert s.{method}({arg_src}) == {exp}")
        except (ValueError, SyntaxError):
            lines.append(f"# TODO example {i}: {raw.strip()}")
    return (lines + [""]) if lines else ["# TODO: add asserts for the examples.", ""]


# ------------------------------------------------------------ stub

def method_stub(starter_code: str | None, method: str = "solve", params: str = "nums") -> str:
    """Starter code with every method body replaced by `pass`."""
    if not starter_code:
        return f"class Solution(object):\n    def {method}(self, {params}):\n        pass\n"
    src = starter_code.replace("\r\n", "\n").rstrip()
    lines = src.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        stripped = line.strip()
        if stripped.startswith("def ") and stripped.endswith(":"):
            body_indent = " " * (len(line) - len(line.lstrip()) + 4)
            j = i + 1
            # keep LeetCode's type docstring
            if j < len(lines) and lines[j].strip().startswith(('"""', "'''")):
                quote = lines[j].strip()[:3]
                one_line = lines[j].strip().count(quote) >= 2 and len(lines[j].strip()) > 3
                out.append(lines[j])
                j += 1
                if not one_line:
                    while j < len(lines):
                        out.append(lines[j])
                        j += 1
                        if quote in lines[j - 1]:
                            break
            out.append(f"{body_indent}pass")
            # skip any existing body lines
            while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) >= len(body_indent)):
                j += 1
            if j < len(lines):
                out.append("")
            i = j
            continue
        i += 1
    return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------ docstring

def _escape_doc(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')


def _wrap_block(text: str, indent: str = "") -> list[str]:
    out: list[str] = []
    for line in (text or "").split("\n"):
        if not line.strip():
            out.append("")
        elif line.startswith((" ", "\t")):
            out.append(indent + line)
        elif line.startswith("- "):
            out += textwrap.wrap(line, WRAP, initial_indent=indent, subsequent_indent=indent + "  ") or [indent + line]
        else:
            out += textwrap.wrap(line, WRAP, initial_indent=indent, subsequent_indent=indent) or [indent + line]
    while out and not out[-1]:
        out.pop()
    return out


def _example_lines(examples: list[dict], examples_raw: str | None) -> list[str]:
    if examples_raw:
        return _wrap_block(examples_raw, "    ")
    out: list[str] = []
    for i, ex in enumerate(examples, start=1):
        if i > 1:
            out.append("")
        out.append(f"    Example {i}:")
        out.append(f"        Input:  {ex.get('input', '')}")
        out.append(f"        Output: {ex.get('output', '')}")
        if ex.get("explanation"):
            expl = " ".join(ex["explanation"].split())
            out += textwrap.wrap(f"Explanation: {expl}", WRAP, initial_indent="        ",
                                 subsequent_indent="            ")
    return out or ["    (none)"]


def render_docstring(template_doc: str, p: dict) -> str:
    number = p.get("number") or "custom"
    tags = ", ".join(t["name"] for t in p.get("tags") or [])
    info = [x for x in (p.get("difficulty"), tags) if x]
    if p.get("source") == "leetcode":
        info.append(f"https://leetcode.com/problems/{p['slug']}/")

    lines = template_doc.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if "<number>" in line or "<title>" in line:
            out.append(line.replace("<number>", str(number)).replace("<title>", p["title"]))
            if info:
                out.append(" | ".join(info))
            i += 1
        elif s.startswith("<Paste"):
            out += _wrap_block(p.get("statement") or "")
            i += 1
        elif s == "Examples:":
            out.append(line)
            i += 1
            while i < len(lines) and lines[i].strip() and lines[i][:1].isspace():
                i += 1
            out += _example_lines(p.get("examples") or [], p.get("examples_raw"))
            if p.get("constraints"):
                out += ["", "Constraints:"] + _wrap_block(p["constraints"], "    ")
            if p.get("follow_up"):
                out += [""] + _wrap_block(p["follow_up"])
        elif s.startswith("Plain-English plan:"):
            out += ["Plain-English plan:", ""]
            i += 1
            while i < len(lines) and lines[i].strip() and lines[i][:1].isspace():
                i += 1
        elif s.startswith("Time:"):
            out.append("Time:")
            i += 1
        elif s.startswith("Space:"):
            out.append("Space:")
            i += 1
        else:
            out.append(line)
            i += 1
    return _escape_doc("\n".join(out))


# ------------------------------------------------------------ whole file

_TEMPLATE_SHAPE = re.compile(r'^\s*"""(?P<doc>.*?)"""(?P<code>.*?)(?P<main>if __name__ == ["\']__main__["\']:.*)$', re.S)


def render_practice_file(problem: dict, template_text: str | None) -> str:
    m = _TEMPLATE_SHAPE.match(template_text or "")
    if not m or "<title>" not in m.group("doc"):
        m = _TEMPLATE_SHAPE.match(DEFAULT_TEMPLATE)
    doc = render_docstring(m.group("doc"), problem)

    if problem.get("source") == "manual":
        stub = method_stub(None, problem.get("method") or "solve", problem.get("params") or "nums")
        asserts = build_manual_asserts(problem.get("method") or "solve", problem.get("examples_raw") or "")
    else:
        stub = method_stub(problem.get("starter_code"))
        asserts = build_asserts(problem.get("meta"), problem.get("testcases") or [], problem.get("examples") or [])

    main_lines = m.group("main").rstrip().split("\n")
    new_main: list[str] = []
    inserted = False
    for line in main_lines:
        s = line.strip()
        if s.startswith("assert ") or ("Replace these" in s and s.startswith("#")):
            if not inserted:
                new_main += [("    " + a) if a else "" for a in asserts]
                inserted = True
            continue
        if s.startswith("print(") and not inserted:
            new_main += [("    " + a) if a else "" for a in asserts]
            inserted = True
        new_main.append(line)
    # collapse runs of blank lines
    cleaned: list[str] = []
    for line in new_main:
        if not line.strip() and cleaned and not cleaned[-1].strip():
            continue
        cleaned.append(line.rstrip())

    return f'"""{doc}"""\n\n\n{stub}\n\n' + "\n".join(cleaned) + "\n"


def create_practice_file(problem: dict, problems_dir: Path, template_path: Path) -> tuple[Path, bool]:
    """Write the file unless it already exists. Returns (path, created)."""
    problems_dir.mkdir(parents=True, exist_ok=True)
    path = problems_dir / practice_filename(problem.get("number"), problem["slug"])
    if path.exists():
        return path, False
    template_text = template_path.read_text(encoding="utf-8") if template_path.exists() else None
    path.write_text(render_practice_file(problem, template_text), encoding="utf-8", newline="\n")
    return path, True


def open_in_vscode(path: Path) -> bool:
    from . import config

    if not config.OPEN_VSCODE:
        return False
    exe = shutil.which("code")
    if not exe:
        return False
    try:
        subprocess.Popen([exe, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True
