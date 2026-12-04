"""Safety-envelope rule engine.

Rules are short boolean expressions over telemetry fields, e.g.
`temperature_c <= 45` or `abs(power_kw) <= rated_power_kw * 1.05`.
They are parsed with `ast` and evaluated against a whitelist: no attribute
access, no calls except a few math helpers, no names outside the variables.
A rule that cannot be evaluated because an input is missing returns None
(abstain) rather than True or False.
"""
from __future__ import annotations

import ast
import operator
from dataclasses import dataclass
from typing import Any

VARIABLES = {
    "voltage_v", "current_a", "power_kw", "temperature_c", "state_of_charge_pct",
    "network_packet_count", "unauthorized_api_attempts", "command_count", "latency_ms",
    "operating_state", "rated_power_kw", "capacity_mwh",
    "d_temperature_c_per_min", "d_power_kw_per_min", "d_state_of_charge_pct_per_min",
}
FUNCTIONS = {"abs": abs, "min": min, "max": max}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.Eq: operator.eq, ast.NotEq: operator.ne}


class RuleError(ValueError):
    pass


class _Missing(Exception):
    pass


def validate(expression: str) -> ast.Expression:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise RuleError(f"syntax error: {exc.msg}") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in VARIABLES and node.id not in FUNCTIONS:
            raise RuleError(f"unknown name '{node.id}'")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise RuleError("only abs, min and max may be called")
        allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub,
                   ast.BinOp, ast.Compare, ast.Name, ast.Load, ast.Constant, ast.Call,
                   *_BIN.keys(), *_CMP.keys())
        if not isinstance(node, allowed):
            raise RuleError(f"'{type(node).__name__}' is not allowed in a rule")
    return tree


def _eval(node: ast.AST, env: dict[str, Any]):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in FUNCTIONS:
            return FUNCTIONS[node.id]
        value = env.get(node.id)
        if value is None:
            raise _Missing(node.id)
        return value
    if isinstance(node, ast.BoolOp):
        values = [_eval(v, env) for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env)
        return (not v) if isinstance(node.op, ast.Not) else -v
    if isinstance(node, ast.BinOp):
        return _BIN[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, env)
            if not _CMP[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        return _eval(node.func, env)(*[_eval(a, env) for a in node.args])
    raise RuleError(f"cannot evaluate {type(node).__name__}")


@dataclass
class CompiledRule:
    envelope_id: str
    rule_name: str
    expression: str
    severity: str
    description: str
    envelope_version: str
    tree: ast.Expression

    def check(self, env: dict[str, Any]) -> bool | None:
        """True = within envelope, False = violated, None = abstain (missing input)."""
        try:
            return bool(_eval(self.tree, env))
        except _Missing:
            return None
        except (ZeroDivisionError, TypeError):
            return None

    def observed(self, env: dict[str, Any]) -> dict[str, Any]:
        names = {n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name) and n.id in VARIABLES}
        return {n: env.get(n) for n in sorted(names)}


def compile_rules(rows: list[dict]) -> list[CompiledRule]:
    return [CompiledRule(str(r["envelope_id"]), r["rule_name"], r["rule_expression"], r["severity"],
                         r["description"], r["envelope_version"], validate(r["rule_expression"])) for r in rows]


SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
