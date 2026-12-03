"""Static checks for the learner's common slips.

These only point at a line; they never suggest a fix.
"""

import ast
import io
import re
import tokenize

SLIP_KINDS = {
    "java_syntax": "Java syntax in Python",
    "last_index_vs_length": "Last index confused with length",
    "past_end_i_plus_1": "Reading past the end with i + 1",
    "move_before_use": "Moving a pointer before using it",
    "forgot_return": "Forgot to return",
    "edge_case_patching": "Patching edge cases instead of fixing the plan",
    "other": "Other",
}

JAVA_ATTRS = {"length", "contains", "equals", "push", "size", "isEmpty", "charAt", "toString"}


def scan_code(src: str, return_type: str | None = None) -> list[dict]:
    found: list[dict] = []
    found += _scan_tokens(src)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        tree = None
    if tree is not None:
        found += _scan_ast(tree, return_type)
    seen = set()
    unique = []
    for s in found:
        key = (s["kind"], s["line"], s["detail"])
        if key not in seen:
            seen.add(key)
            unique.append(s)
    return sorted(unique, key=lambda s: (s["line"], s["kind"]))


def _slip(kind: str, line: int, detail: str) -> dict:
    return {"kind": kind, "line": line, "detail": detail}


def _code_tokens(src: str) -> list[tokenize.TokenInfo]:
    """Tokens outside strings/comments, ignoring the module docstring."""
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return []
    skip = {tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.INDENT, tokenize.DEDENT,
            tokenize.ENCODING}
    for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END"):
        if hasattr(tokenize, name):
            skip.add(getattr(tokenize, name))
    return [t for t in toks if t.type not in skip]


def _scan_tokens(src: str) -> list[dict]:
    toks = _code_tokens(src)
    if not toks:
        return _scan_regex(src)
    out = []
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        prev = toks[i - 1] if i > 0 else None
        line = t.start[0]
        if t.string == "new" and nxt is not None and nxt.type == tokenize.NAME and nxt.string[:1].isupper():
            out.append(_slip("java_syntax", line, f"`new {nxt.string}`: Python creates objects without `new`"))
        elif t.type == tokenize.NAME and t.string in ("true", "false", "null"):
            out.append(_slip("java_syntax", line, f"`{t.string}`: Python spells it "
                             + {"true": "`True`", "false": "`False`", "null": "`None`"}[t.string]))
        elif t.string == "!" or (t.type == tokenize.ERRORTOKEN and t.string.strip() == "!"):
            if not (nxt is not None and nxt.string == "=" and nxt.start == t.end):
                out.append(_slip("java_syntax", line, "`!`: Python uses `not`"))
        elif t.string in ("+", "-") and nxt is not None and nxt.string == t.string and nxt.start == t.end:
            after = toks[i + 2] if i + 2 < len(toks) else None
            if prev is not None and prev.type == tokenize.NAME and (after is None or after.type in (tokenize.NEWLINE, tokenize.ENDMARKER) or after.string in (")", ";", "]")):
                out.append(_slip("java_syntax", line, f"`{t.string * 2}`: Python uses `{t.string}= 1`"))
        elif t.string in ("&", "|") and nxt is not None and nxt.string == t.string and nxt.start == t.end:
            out.append(_slip("java_syntax", line, f"`{t.string * 2}`: Python uses `{'and' if t.string == '&' else 'or'}`"))
        elif t.string == "." and nxt is not None and nxt.type == tokenize.NAME and nxt.string in JAVA_ATTRS:
            out.append(_slip("java_syntax", line, f"`.{nxt.string}`: not a Python list/str method"))
        elif t.string == ";" and nxt is not None and nxt.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            out.append(_slip("java_syntax", line, "`;` at the end of a line"))
        elif t.string == "else" and nxt is not None and nxt.string == "if":
            out.append(_slip("java_syntax", line, "`else if`: Python uses `elif`"))
    return out


_REGEX_CHECKS = [
    (re.compile(r"\bnew\s+[A-Z]\w*"), "`new`: Python creates objects without `new`"),
    (re.compile(r"\b(true|false|null)\b"), "true/false/null: Python uses True/False/None"),
    (re.compile(r"![^=]"), "`!`: Python uses `not`"),
    (re.compile(r"\w(\+\+|--)"), "`++`/`--`: Python uses `+= 1` / `-= 1`"),
    (re.compile(r"\.(length|contains|equals|isEmpty)\b"), "Java method/attribute"),
    (re.compile(r"&&|\|\|"), "`&&`/`||`: Python uses `and`/`or`"),
]


def _scan_regex(src: str) -> list[dict]:
    out = []
    for n, line in enumerate(src.splitlines(), start=1):
        code = line.split("#", 1)[0]
        for rx, msg in _REGEX_CHECKS:
            if rx.search(code):
                out.append(_slip("java_syntax", n, msg))
    return out


# ---------------------------------------------------------------- AST checks

def _is_len_call(node) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"


def _scan_ast(tree: ast.Module, return_type: str | None) -> list[dict]:
    out = []
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Solution"]:
        for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
            body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
            if not body or all(isinstance(s, ast.Pass) for s in body):
                continue  # still a stub
            returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return) and n.value is not None]
            if not returns and return_type not in ("void", None) and not fn.name.startswith("_"):
                out.append(_slip("forgot_return", fn.lineno, f"`{fn.name}` never returns a value"))
            out += _index_checks(fn)
    return out


def _index_checks(fn: ast.FunctionDef) -> list[dict]:
    out = []
    # x[len(x)] -> last index vs length
    for node in ast.walk(fn):
        if isinstance(node, ast.Subscript) and _is_len_call(node.slice):
            out.append(_slip("last_index_vs_length", node.lineno,
                             "indexing with `len(...)`: the last index is one less than the length"))
    # for i in range(len(x)): ... x[i + 1]
    for loop in [n for n in ast.walk(fn) if isinstance(n, ast.For)]:
        if not (isinstance(loop.target, ast.Name) and isinstance(loop.iter, ast.Call)
                and isinstance(loop.iter.func, ast.Name) and loop.iter.func.id == "range"):
            continue
        args = loop.iter.args
        stop = args[1] if len(args) >= 2 else (args[0] if args else None)
        if not _is_len_call(stop):
            continue  # range(len(x) - 1) etc. is the learner's own guard
        var = loop.target.id
        for node in ast.walk(loop):
            if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.BinOp)
                    and isinstance(node.slice.op, ast.Add)
                    and isinstance(node.slice.left, ast.Name) and node.slice.left.id == var
                    and isinstance(node.slice.right, ast.Constant) and node.slice.right.value == 1):
                out.append(_slip("past_end_i_plus_1", node.lineno,
                                 f"`[{var} + 1]` inside `range(len(...))` reads past the end on the last pass"))
    return out
