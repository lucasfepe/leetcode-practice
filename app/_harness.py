"""Runs one practice file and reports each assert separately.

Started by runner.py as `python -I -X utf8 _harness.py <file>`. It runs the
file's top-level code (the Solution class), then the statements inside
`if __name__ == "__main__":` one at a time. Events are written to the real
stdout as they happen so that a timeout still shows what already ran.
"""

import ast
import contextlib
import io
import json
import operator
import sys
import traceback

MARK = "__COACH_EVENT__ "

CMP_OPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}


def emit(event: dict) -> None:
    sys.__stdout__.write(MARK + json.dumps(event, default=repr) + "\n")
    sys.__stdout__.flush()


def short_repr(value, limit: int = 300) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "..."


def user_traceback(path: str) -> str:
    etype, value, tb = sys.exc_info()
    frames = [f for f in traceback.extract_tb(tb) if f.filename == path]
    lines = traceback.format_list(frames) + traceback.format_exception_only(etype, value)
    return "".join(lines).strip()


def is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    t = node.test
    parts = [t.left, *t.comparators]
    names = [p.id for p in parts if isinstance(p, ast.Name)]
    consts = [p.value for p in parts if isinstance(p, ast.Constant)]
    return names == ["__name__"] and consts == ["__main__"]


def is_success_print(stmt: ast.stmt) -> bool:
    """`print("All tests passed")` and similar."""
    if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
        return False
    call = stmt.value
    if not (isinstance(call.func, ast.Name) and call.func.id == "print"):
        return False
    return any(isinstance(a, ast.Constant) and isinstance(a.value, str) and "pass" in a.value.lower()
               for a in call.args)


def compile_expr(node: ast.expr, path: str):
    return compile(ast.Expression(body=node), path, "eval")


def run_assert(stmt: ast.Assert, src: str, path: str, ns: dict) -> dict:
    info = {"type": "assert", "line": stmt.lineno, "source": ast.get_source_segment(src, stmt)}
    test = stmt.test
    try:
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]) in CMP_OPS:
            left = eval(compile_expr(test.left, path), ns)
            right = eval(compile_expr(test.comparators[0], path), ns)
            ok = bool(CMP_OPS[type(test.ops[0])](left, right))
            info.update(actual=short_repr(left), expected=short_repr(right))
        else:
            ok = bool(eval(compile_expr(test, path), ns))
        info["status"] = "passed" if ok else "failed"
        if not ok and stmt.msg is not None:
            try:
                info["message"] = short_repr(eval(compile_expr(stmt.msg, path), ns))
            except Exception:
                pass
    except Exception:
        info["status"] = "error"
        info["error"] = user_traceback(path)
    return info


def main(path: str) -> int:
    with open(path, encoding="utf-8") as f:
        src = f.read()
    try:
        tree = ast.parse(src, filename=path)
    except SyntaxError as e:
        emit({"type": "syntax_error", "line": e.lineno, "offset": e.offset, "msg": e.msg,
              "text": (e.text or "").rstrip()})
        return 0

    top = [n for n in tree.body if not is_main_guard(n)]
    guards = [n for n in tree.body if is_main_guard(n)]
    ns: dict = {"__name__": "__coach__", "__file__": path}
    captured = io.StringIO()

    with contextlib.redirect_stdout(captured):
        try:
            exec(compile(ast.Module(body=top, type_ignores=[]), path, "exec"), ns)
        except BaseException:
            emit({"type": "setup_error", "error": user_traceback(path)})
            emit({"type": "stdout", "text": captured.getvalue()[-4000:]})
            return 0
        if not guards:
            emit({"type": "no_main"})
        any_failed = False
        for guard in guards:
            for stmt in guard.body:
                emit({"type": "start", "line": stmt.lineno})
                if isinstance(stmt, ast.Assert):
                    info = run_assert(stmt, src, path, ns)
                    any_failed = any_failed or info["status"] != "passed"
                    emit(info)
                    continue
                if any_failed and is_success_print(stmt):
                    continue  # don't print "All tests passed" after a failure
                try:
                    exec(compile(ast.Module(body=[stmt], type_ignores=[]), path, "exec"), ns)
                except BaseException:
                    emit({"type": "statement_error", "line": stmt.lineno,
                          "source": ast.get_source_segment(src, stmt), "error": user_traceback(path)})
                    break
    emit({"type": "stdout", "text": captured.getvalue()[-4000:]})
    emit({"type": "done"})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
