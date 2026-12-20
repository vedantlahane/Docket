"""Safe, constrained declarative predicate AST for tenant-scoped rules and dynamic forms.

Zero `eval` / arbitrary code execution. Predicates are JSON-serializable trees over four
explicit context namespaces (`employee.*`, `claim.*`, `fields.*`, `docs.*`) with bounded
depth so they can be safely validated, persisted, statically inspected, simulated, and
evaluated identically in both submission intake and post-submit audit validation.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from backend.app.core.exceptions import DomainValidationError

ALLOWED_NAMESPACES = frozenset({"employee", "claim", "fields", "docs"})
COMPARISON_OPS = frozenset({"eq", "neq", "in", "not_in", "gt", "gte", "lt", "lte", "exists", "contains_any"})
LOGICAL_OPS = frozenset({"and", "or", "not"})
MAX_PREDICATE_DEPTH = 8


class PredicateValidationError(DomainValidationError):
    """Raised when a declarative predicate tree has invalid syntax, path, or depth."""


def _validate_path(path: Any) -> str:
    if not isinstance(path, str) or not path.strip():
        raise PredicateValidationError("Predicate 'field' must be a non-empty string path.")
    cleaned = path.strip()
    parts = cleaned.split(".")
    if len(parts) < 2 or any(not p or not p.replace("_", "").isalnum() for p in parts):
        raise PredicateValidationError(
            f"Invalid predicate field path '{cleaned}'. Expected '<namespace>.<key>'."
        )
    if parts[0] not in ALLOWED_NAMESPACES:
        allowed = ", ".join(sorted(ALLOWED_NAMESPACES))
        raise PredicateValidationError(
            f"Predicate namespace '{parts[0]}' is not allowed. Use one of: {allowed}."
        )
    return cleaned


def _validate_node(node: Any, *, depth: int) -> dict[str, Any]:
    if depth > MAX_PREDICATE_DEPTH:
        raise PredicateValidationError(f"Predicate nesting exceeds maximum depth of {MAX_PREDICATE_DEPTH}.")
    if not isinstance(node, dict) or not node:
        raise PredicateValidationError("Predicate node must be a non-empty JSON object.")

    op = node.get("op")
    if not isinstance(op, str):
        raise PredicateValidationError("Predicate node requires a string 'op' field.")
    op_norm = op.strip().lower()

    if op_norm in {"and", "or"}:
        children = node.get("args")
        if not isinstance(children, list) or not children:
            raise PredicateValidationError(f"Logical operator '{op_norm}' requires a non-empty 'args' list.")
        return {"op": op_norm, "args": [_validate_node(c, depth=depth + 1) for c in children]}

    if op_norm == "not":
        inner = node.get("arg")
        if inner is None:
            raise PredicateValidationError("Logical operator 'not' requires an 'arg' predicate object.")
        return {"op": "not", "arg": _validate_node(inner, depth=depth + 1)}

    if op_norm not in COMPARISON_OPS:
        supported = ", ".join(sorted(COMPARISON_OPS | LOGICAL_OPS))
        raise PredicateValidationError(f"Unsupported predicate op '{op}'. Supported: {supported}.")

    field_path = _validate_path(node.get("field"))

    if op_norm == "exists":
        expected = node.get("value", True)
        if not isinstance(expected, bool):
            raise PredicateValidationError("Operator 'exists' expects a boolean 'value' (default true).")
        return {"op": "exists", "field": field_path, "value": expected}

    if "value" not in node:
        raise PredicateValidationError(f"Comparison operator '{op_norm}' requires a 'value' field.")
    value = node["value"]

    if op_norm in {"in", "not_in", "contains_any"}:
        if not isinstance(value, list):
            raise PredicateValidationError(f"Operator '{op_norm}' requires a list 'value'.")
        return {"op": op_norm, "field": field_path, "value": value}

    return {"op": op_norm, "field": field_path, "value": value}


def validate_predicate(predicate: dict[str, Any] | None) -> dict[str, Any] | None:
    """Validate and normalize a predicate AST; returns None if predicate is empty/None."""
    if predicate is None:
        return None
    if isinstance(predicate, dict) and not predicate:
        return None
    return _validate_node(predicate, depth=1)


def referenced_paths(predicate: dict[str, Any] | None) -> set[str]:
    """Return every `<namespace>.<key>` path referenced inside a predicate tree."""
    if not predicate or not isinstance(predicate, dict):
        return set()
    op = str(predicate.get("op") or "").strip().lower()
    if op in {"and", "or"}:
        paths: set[str] = set()
        for child in predicate.get("args") or []:
            paths.update(referenced_paths(child))
        return paths
    if op == "not":
        return referenced_paths(predicate.get("arg"))
    field_path = predicate.get("field")
    return {str(field_path).strip()} if isinstance(field_path, str) and field_path.strip() else set()


def _resolve_path(context: dict[str, Any], path: str) -> Any:
    current: Any = context
    for part in path.split("."):
        if isinstance(current, dict):
            if part not in current:
                return None
            current = current[part]
        else:
            return None
    return current


def _to_decimal_or_none(val: Any) -> Decimal | None:
    if isinstance(val, bool) or val is None or val == "":
        return None
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _to_date_or_none(val: Any) -> date | None:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _is_present(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple, set, dict)):
        return len(val) > 0
    return True


def _equals(actual: Any, expected: Any) -> bool:
    if actual is None and expected is None:
        return True
    if actual is None or expected is None:
        return False
    if isinstance(actual, bool) or isinstance(expected, bool):
        return (
            bool(actual) is bool(expected)
            if isinstance(actual, bool) and isinstance(expected, bool)
            else False
        )
    dec_a = _to_decimal_or_none(actual)
    dec_e = _to_decimal_or_none(expected)
    if dec_a is not None and dec_e is not None:
        return dec_a == dec_e
    if isinstance(actual, str) and isinstance(expected, str):
        return actual.strip().lower() == expected.strip().lower()
    return bool(actual == expected)


def _compare_order(actual: Any, expected: Any, op: str) -> bool:
    dec_a = _to_decimal_or_none(actual)
    dec_e = _to_decimal_or_none(expected)
    if dec_a is not None and dec_e is not None:
        if op == "gt":
            return dec_a > dec_e
        if op == "gte":
            return dec_a >= dec_e
        if op == "lt":
            return dec_a < dec_e
        if op == "lte":
            return dec_a <= dec_e

    date_a = _to_date_or_none(actual)
    date_e = _to_date_or_none(expected)
    if date_a is not None and date_e is not None:
        if op == "gt":
            return date_a > date_e
        if op == "gte":
            return date_a >= date_e
        if op == "lt":
            return date_a < date_e
        if op == "lte":
            return date_a <= date_e
    return False


def _eval_node(node: dict[str, Any], context: dict[str, Any]) -> bool:
    op = str(node.get("op") or "").strip().lower()
    if op == "and":
        return all(_eval_node(child, context) for child in (node.get("args") or []))
    if op == "or":
        return any(_eval_node(child, context) for child in (node.get("args") or []))
    if op == "not":
        inner = node.get("arg")
        return not _eval_node(inner, context) if isinstance(inner, dict) else False

    field_path = str(node.get("field") or "")
    actual = _resolve_path(context, field_path)

    if op == "exists":
        want = bool(node.get("value", True))
        return _is_present(actual) == want

    expected = node.get("value")
    if op == "eq":
        return _equals(actual, expected)
    if op == "neq":
        return not _equals(actual, expected)
    if op == "in":
        if not isinstance(expected, list):
            return False
        return any(_equals(actual, candidate) for candidate in expected)
    if op == "not_in":
        if not isinstance(expected, list):
            return True
        return not any(_equals(actual, candidate) for candidate in expected)
    if op == "contains_any":
        if not isinstance(expected, list):
            return False
        if isinstance(actual, (list, tuple, set)):
            actual_items = list(actual)
        elif isinstance(actual, str) and actual.strip():
            actual_items = [actual]
        else:
            return False
        return any(_equals(a, e) for a in actual_items for e in expected)
    if op in {"gt", "gte", "lt", "lte"}:
        return _compare_order(actual, expected, op)
    return False


def evaluate_predicate(predicate: dict[str, Any] | None, context: dict[str, Any]) -> bool:
    """Evaluate a validated predicate AST against `context`. None/empty matches everything."""
    if not predicate:
        return True
    if not isinstance(predicate, dict):
        return False
    return _eval_node(predicate, context)
