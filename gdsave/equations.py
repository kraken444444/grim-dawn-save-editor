"""Tiny evaluator for the arithmetic equations stored in the game database,
e.g. playerlevels.dbr experienceLevelEquation:
    (((((playerLevel*playerLevel*playerLevel)^1.16)*32)+((playerLevel*playerLevel)*300))*0.1)+36
Supports + - * / ^ ( ) numbers and variables.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"\s*(?:(\d+\.?\d*|\.\d+)|([A-Za-z_][A-Za-z0-9_]*)|(.))")


def evaluate(expr: str, variables: dict[str, float]) -> float:
    tokens: list = []
    for num, name, op in _TOKEN.findall(expr):
        if num:
            tokens.append(float(num))
        elif name:
            if name not in variables:
                raise ValueError(f"unknown variable {name!r} in equation")
            tokens.append(float(variables[name]))
        elif op.strip():
            tokens.append(op)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def atom():
        tok = take()
        if tok == "(":
            v = add_sub()
            if peek() == ")":
                take()
            return v
        if tok == "-":
            return -atom()
        if isinstance(tok, float):
            return tok
        raise ValueError(f"unexpected token {tok!r} in equation {expr!r}")

    def power():
        v = atom()
        while peek() == "^":
            take()
            v = v ** atom()
        return v

    def mul_div():
        v = power()
        while peek() in ("*", "/"):
            if take() == "*":
                v *= power()
            else:
                v /= power()
        return v

    def add_sub():
        v = mul_div()
        while peek() in ("+", "-"):
            if take() == "+":
                v += mul_div()
            else:
                v -= mul_div()
        return v

    return add_sub()
