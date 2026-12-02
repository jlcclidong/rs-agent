"""Band-math expression evaluator.

Grammar and per-pixel rules match ``BandMathLexer`` / ``BandMathParser``:
operators ``+ - * / ^``, functions abs, sqrt, pow, log, log10, exp, sin, cos,
tan, min, max. Each operation is rounded to float32. NoData propagates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .numeric import f32

_FUNCTIONS = {
    "abs", "sqrt", "pow", "log", "log10", "exp", "sin", "cos", "tan", "min", "max",
}
_DENOM_EPSILON = 1e-10


class BandMathError(ValueError):
    pass


@dataclass
class _Node:
    kind: str
    number: float = 0.0
    band: int = 0
    op: str = ""
    func: str = ""
    children: list["_Node"] = field(default_factory=list)


class _Lexer:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.tokens: list[tuple] = []

    def _skip(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\r\n":
            self.pos += 1

    def tokenize(self) -> list[tuple]:
        tokens: list[tuple] = []
        while True:
            self._skip()
            if self.pos >= len(self.text):
                tokens.append(("end",))
                return tokens
            char = self.text[self.pos]
            if char.isdigit() or (char == "." and self.pos + 1 < len(self.text) and self.text[self.pos + 1].isdigit()):
                start = self.pos
                self.pos += 1
                while self.pos < len(self.text) and (self.text[self.pos].isdigit() or self.text[self.pos] == "."):
                    self.pos += 1
                if self.pos < len(self.text) and self.text[self.pos] in "eE":
                    probe = self.pos + 1
                    if probe < len(self.text) and self.text[probe] in "+-":
                        probe += 1
                    if probe < len(self.text) and self.text[probe].isdigit():
                        self.pos = probe + 1
                        while self.pos < len(self.text) and self.text[self.pos].isdigit():
                            self.pos += 1
                literal = self.text[start:self.pos]
                try:
                    tokens.append(("number", float(literal)))
                except ValueError as exc:
                    raise BandMathError(f"Invalid number literal: {literal}") from exc
                continue
            if char in "Bb" and self.pos + 1 < len(self.text) and self.text[self.pos + 1].isdigit():
                self.pos += 1
                start = self.pos
                while self.pos < len(self.text) and self.text[self.pos].isdigit():
                    self.pos += 1
                tokens.append(("band", int(self.text[start:self.pos])))
                continue
            if char.isalpha() or char == "_":
                start = self.pos
                self.pos += 1
                while self.pos < len(self.text) and (self.text[self.pos].isalnum() or self.text[self.pos] == "_"):
                    self.pos += 1
                name = self.text[start:self.pos]
                mark = self.pos
                self._skip()
                if self.pos < len(self.text) and self.text[self.pos] == "(":
                    if name not in _FUNCTIONS:
                        raise BandMathError(f"Unknown function: {name}")
                    tokens.append(("func", name))
                    continue
                self.pos = mark
                raise BandMathError(f"Unknown identifier: {name}")
            self.pos += 1
            if char in "+-*/^(),":
                tokens.append((char,))
                continue
            raise BandMathError(f"Unexpected character: '{char}'")


class _Parser:
    def __init__(self, tokens: list[tuple]):
        self.tokens = tokens
        self.index = 0

    def _current(self) -> tuple:
        return self.tokens[self.index]

    def _accept(self, kind: str) -> tuple | None:
        token = self._current()
        if token[0] == kind:
            self.index += 1
            return token
        return None

    def parse(self) -> _Node:
        node = self._expression()
        if self._current()[0] != "end":
            raise BandMathError("Unexpected token after expression")
        return node

    def _expression(self) -> _Node:
        node = self._term()
        while self._current()[0] in {"+", "-"}:
            op = self._current()[0]
            self.index += 1
            node = _Node("binop", op=op, children=[node, self._term()])
        return node

    def _term(self) -> _Node:
        node = self._power()
        while self._current()[0] in {"*", "/"}:
            op = self._current()[0]
            self.index += 1
            node = _Node("binop", op=op, children=[node, self._power()])
        return node

    def _power(self) -> _Node:
        node = self._factor()
        if self._accept("^"):
            node = _Node("binop", op="^", children=[node, self._power()])
        return node

    def _factor(self) -> _Node:
        token = self._current()
        if token[0] == "number":
            self.index += 1
            return _Node("number", number=token[1])
        if token[0] == "band":
            self.index += 1
            return _Node("band", band=token[1])
        if token[0] == "-":
            self.index += 1
            return _Node("unary", op="-", children=[self._factor()])
        if token[0] == "(":
            self.index += 1
            node = self._expression()
            if not self._accept(")"):
                raise BandMathError("Missing closing parenthesis")
            return node
        if token[0] == "func":
            self.index += 1
            if not self._accept("("):
                raise BandMathError("Function call requires parentheses")
            args = [self._expression()]
            while self._accept(","):
                args.append(self._expression())
            if not self._accept(")"):
                raise BandMathError("Missing closing parenthesis")
            return _Node("func", func=token[1], children=args)
        raise BandMathError("Invalid expression")


def _nodata_value(value: float, nodata: float) -> bool:
    pixel = f32(value)
    if not math.isfinite(pixel):
        return True
    return pixel == f32(nodata)


def _eval(node: _Node, bands: dict[int, list[float]], index: int, nodata: float) -> float:
    sentinel = f32(nodata)
    if node.kind == "number":
        return f32(node.number)
    if node.kind == "band":
        series = bands.get(node.band)
        if series is None:
            return sentinel
        return f32(series[index])
    if node.kind == "unary":
        value = _eval(node.children[0], bands, index, nodata)
        if _nodata_value(value, sentinel):
            return sentinel
        return f32(-value)
    if node.kind == "binop":
        left = _eval(node.children[0], bands, index, nodata)
        right = _eval(node.children[1], bands, index, nodata)
        if _nodata_value(left, sentinel) or _nodata_value(right, sentinel):
            return sentinel
        if node.op == "+":
            return f32(left + right)
        if node.op == "-":
            return f32(left - right)
        if node.op == "*":
            return f32(left * right)
        if node.op == "/":
            return sentinel if f32(abs(right)) < f32(_DENOM_EPSILON) else f32(left / right)
        if node.op == "^":
            if left < 0 and math.floor(right) != right:
                return sentinel
            try:
                return f32(math.pow(left, right))
            except ValueError:
                return sentinel
        return sentinel
    args = [_eval(child, bands, index, nodata) for child in node.children]
    if any(_nodata_value(value, sentinel) for value in args):
        return sentinel
    name = node.func
    if name == "abs" and len(args) == 1:
        return f32(abs(args[0]))
    if name == "sqrt" and len(args) == 1:
        return sentinel if args[0] < 0 else f32(math.sqrt(args[0]))
    if name == "pow" and len(args) == 2:
        if args[0] < 0 and math.floor(args[1]) != args[1]:
            return sentinel
        try:
            return f32(math.pow(args[0], args[1]))
        except ValueError:
            return sentinel
    if name == "log" and len(args) == 1:
        return sentinel if args[0] <= 0 else f32(math.log(args[0]))
    if name == "log10" and len(args) == 1:
        return sentinel if args[0] <= 0 else f32(math.log10(args[0]))
    if name == "exp" and len(args) == 1:
        return f32(math.exp(args[0]))
    if name == "sin" and len(args) == 1:
        return f32(math.sin(args[0]))
    if name == "cos" and len(args) == 1:
        return f32(math.cos(args[0]))
    if name == "tan" and len(args) == 1:
        return f32(math.tan(args[0]))
    if name == "min" and len(args) == 2:
        return args[0] if args[0] < args[1] else args[1]
    if name == "max" and len(args) == 2:
        return args[0] if args[0] > args[1] else args[1]
    return sentinel


def referenced_bands(expression: str) -> list[int]:
    node = _Parser(_Lexer(expression).tokenize()).parse()
    found: list[int] = []

    def walk(item: _Node) -> None:
        if item.kind == "band" and item.band not in found:
            found.append(item.band)
        for child in item.children:
            walk(child)

    walk(node)
    return found


def evaluate(expression: str, bands: dict[int, list[float]], nodata: float = -9999.0) -> list[float]:
    """Evaluate one expression. Band numbers are 1-based, matching ``B1``."""
    if not bands:
        raise BandMathError("at least one band is required")
    length = len(next(iter(bands.values())))
    if any(len(values) != length for values in bands.values()):
        raise BandMathError("all bands must have the same length")
    node = _Parser(_Lexer(expression).tokenize()).parse()
    return [_eval(node, bands, index, nodata) for index in range(length)]
