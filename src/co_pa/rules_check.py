"""Static checks for TM1 rule and feeder text. No server needed.

The checks target the defects the plan lists: wrong dimension order in rule references,
inconsistent member names and hardcoded years. They cannot replace `CheckRules` on the server,
which runs at deployment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_YEAR = re.compile(r"(?<![\w.])(?:19|20)\d{2}(?![\w.])")
_VARIABLE = re.compile(r"!(CO_\w+)")
_MEASURE_AREA = re.compile(r"\[\s*'([^']+)'\s*\]")


def norm(name: str) -> str:
    """TM1 names are case and space insensitive."""
    return name.replace(" ", "").lower()


def strip_comments(text: str) -> str:
    """Remove `#` comments. No rule or feeder in this project has `#` inside a string."""
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def _split_args(text: str) -> list[str]:
    args, depth, quote, current = [], 0, False, []
    for ch in text:
        if ch == "'":
            quote = not quote
        if not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                args.append("".join(current).strip())
                current = []
                continue
        current.append(ch)
    args.append("".join(current).strip())
    return args


def _call_args(text: str, open_paren: int) -> list[str]:
    """Arguments of the call whose '(' is at `open_paren`."""
    depth, quote = 0, False
    for i in range(open_paren, len(text)):
        ch = text[i]
        if ch == "'":
            quote = not quote
        if quote:
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return _split_args(text[open_paren + 1 : i])
    raise ValueError("Unbalanced parentheses in rule text")


def find_calls(text: str, function: str) -> list[list[str]]:
    """All calls of `function` (including nested ones) as lists of argument strings."""
    pattern = re.compile(rf"(?<![\w!]){function}\s*\(", re.IGNORECASE)
    return [_call_args(text, m.end() - 1) for m in pattern.finditer(text)]


def _literal(arg: str) -> str | None:
    arg = arg.strip()
    if len(arg) >= 2 and arg[0] == "'" and arg[-1] == "'" and "'" not in arg[1:-1]:
        return arg[1:-1]
    return None


@dataclass(frozen=True)
class ModelView:
    """The facts the checker needs, independent of how the model was loaded."""

    cube_dimensions: dict[str, list[str]]
    dimension_elements: dict[str, set[str]]  # normalised element names
    dimension_attributes: dict[str, set[str]]  # normalised attribute names


def check_rule_text(cube: str, text: str, view: ModelView, kind: str = "rules") -> list[str]:
    """Return a list of human-readable problems. Empty means the text passes."""
    problems: list[str] = []
    code = strip_comments(text)
    own_dims = view.cube_dimensions[cube]
    where = f"{cube} {kind}"

    if re.search(r"\bSKIPCHECK\b", code, re.IGNORECASE):
        problems.append(f"{where}: SKIPCHECK is not allowed (feeders are not complete)")
    year = _YEAR.search(code)
    if year:
        problems.append(f"{where}: hardcoded year {year.group(0)!r}")

    for var in sorted(set(_VARIABLE.findall(code))):
        if var not in own_dims:
            problems.append(f"{where}: variable !{var} is not a dimension of {cube}")

    measure_dim = own_dims[-1]
    for name in _MEASURE_AREA.findall(code):
        if norm(name) not in view.dimension_elements[measure_dim]:
            problems.append(f"{where}: area ['{name}'] is not an element of {measure_dim}")

    for args in find_calls(code, "DB"):
        problems.extend(_check_db_call(where, args, view))
    for func in ("ATTRS", "ATTRN"):
        for args in find_calls(code, func):
            problems.extend(_check_attr_call(where, func, args, view))
    return problems


def _check_db_call(where: str, args: list[str], view: ModelView) -> list[str]:
    target = _literal(args[0]) if args else None
    if target is None or target not in view.cube_dimensions:
        return [f"{where}: DB() target cube {args[0] if args else '?'} is not a project cube"]
    dims = view.cube_dimensions[target]
    if len(args) != len(dims) + 1:
        return [
            f"{where}: DB('{target}') has {len(args) - 1} arguments, "
            f"the cube has {len(dims)} dimensions"
        ]
    problems = []
    for position, (dim, arg) in enumerate(zip(dims, args[1:], strict=True), start=1):
        variable = re.fullmatch(r"!(CO_\w+)", arg)
        literal = _literal(arg)
        if variable:
            if variable.group(1) != dim:
                problems.append(
                    f"{where}: DB('{target}') argument {position} is "
                    f"!{variable.group(1)}, expected !{dim}"
                )
        elif literal is not None:
            if norm(literal) not in view.dimension_elements[dim]:
                problems.append(
                    f"{where}: DB('{target}') argument {position} "
                    f"'{literal}' is not an element of {dim}"
                )
        elif not arg.upper().startswith(("ATTRS(", "ATTRN(")):
            problems.append(
                f"{where}: DB('{target}') argument {position} is an "
                f"unsupported expression: {arg[:40]}"
            )
    return problems


def _check_attr_call(where: str, func: str, args: list[str], view: ModelView) -> list[str]:
    if len(args) < 3:
        return [f"{where}: {func}() needs a dimension, an element and an attribute"]
    dim = _literal(args[0])
    if dim is None or dim not in view.dimension_attributes:
        return [f"{where}: {func}() dimension {args[0]} is unknown"]
    last = args[-1]
    literal = _literal(last)
    known = view.dimension_attributes[dim]
    if literal is not None:
        if norm(literal) not in known:
            return [f"{where}: {func}('{dim}') attribute '{literal}' does not exist"]
        return []
    prefix = re.match(r"'([^']*)'\s*\|", last)
    if prefix is None:
        return [f"{where}: {func}('{dim}') attribute is an unsupported expression: {last[:40]}"]
    if not any(a.startswith(norm(prefix.group(1))) for a in known):
        return [f"{where}: {func}('{dim}') has no attribute starting with '{prefix.group(1)}'"]
    return []


def rule_references(text: str) -> set[str]:
    """Cubes named in DB() calls, used to order deployment."""
    code = strip_comments(text)
    names = {_literal(args[0]) for args in find_calls(code, "DB") if args}
    return {n for n in names if n}
