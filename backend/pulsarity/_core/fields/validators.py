"""Primitive and constraint validation helpers for typed field schemas."""

import datetime as dt
import math

from pulsarity._core.localization import LocalizationKey

_STEP_REL_TOL = 1e-9
_STEP_ABS_TOL = 1e-12

type LocalizedTextValue = LocalizationKey | str


def format_localized_label(value: LocalizedTextValue) -> str:
    """Return a clean string representation of `value` for error messages."""
    if isinstance(value, LocalizationKey):
        return value.qualified

    return value


def validate_localization_key(
    value: object, *, name: str = "display_name_key"
) -> LocalizationKey:
    """Validate that `value` is a `LocalizationKey` instance."""
    if not isinstance(value, LocalizationKey):
        msg = f"{name} must be a LocalizationKey instance"
        raise TypeError(msg)

    return value


def validate_localized_text(
    value: object, *, name: str = "label"
) -> LocalizedTextValue:
    """Validate that `value` is a `LocalizationKey` or non-empty string."""
    if isinstance(value, LocalizationKey):
        return value

    if not isinstance(value, str):
        msg = f"{name} must be a LocalizationKey or str"
        raise TypeError(msg)

    if not value.strip():
        msg = f"{name} must be a non-empty string"
        raise ValueError(msg)

    return value


def validate_bool_value(value: object, *, name: str = "Value") -> bool:
    """Validate that `value` is strictly a `bool`."""
    if not isinstance(value, bool):
        msg = f"{name} must be a bool"
        raise TypeError(msg)

    return value


def _check_int(value: object, name: str) -> int:
    """Ensure `value` is an `int` and not a `bool`.

    Args:
        value: Candidate value to check.
        name: Field or parameter label used in error messages.

    Returns:
        The validated integer value.

    Raises:
        TypeError: If `value` is a `bool` or not an `int`.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an int"
        raise TypeError(msg)

    return value


def _check_finite_float(value: object, name: str) -> float:
    """Ensure `value` is a finite real number (`int` or `float`, excluding `bool`).

    Args:
        value: Candidate value to check.
        name: Field or parameter label used in error messages.

    Returns:
        `float(value)` after verifying finiteness.

    Raises:
        TypeError: If `value` is a `bool` or not an `int`/`float`.
        ValueError: If `value` is `NaN` or infinite.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = f"{name} must be a real number"
        raise TypeError(msg)

    result = float(value)

    if not math.isfinite(result):
        msg = f"{name} must be finite"
        raise ValueError(msg)

    return result


def validate_int_constraints(
    *,
    min: object = None,  # noqa: A002
    max: object = None,  # noqa: A002
    step: object = None,
) -> tuple[int | None, int | None, int | None]:
    """Validate integer min, max, and step constraint parameters."""
    min_val = _check_int(min, "min") if min is not None else None
    max_val = _check_int(max, "max") if max is not None else None

    if min_val is not None and max_val is not None and min_val > max_val:
        msg = "min must be less than or equal to max"
        raise ValueError(msg)

    step_val: int | None = None

    if step is not None:
        step_val = _check_int(step, "step")

        if step_val <= 0:
            msg = "step must be greater than 0"
            raise ValueError(msg)

    return min_val, max_val, step_val


def validate_int_value(
    value: object,
    *,
    name: str = "Value",
    min: int | None = None,  # noqa: A002
    max: int | None = None,  # noqa: A002
    step: int | None = None,
) -> int:
    """Validate an integer value against optional bounds and step."""
    val = _check_int(value, name)

    if min is not None and val < min:
        msg = f"{name} must be >= {min}"
        raise ValueError(msg)

    if max is not None and val > max:
        msg = f"{name} must be <= {max}"
        raise ValueError(msg)

    if step is not None:
        base = min if min is not None else 0

        if (val - base) % step != 0:
            msg = f"{name} must align with step {step}"
            raise ValueError(msg)

    return val


def validate_float_constraints(
    *,
    min: object = None,  # noqa: A002
    max: object = None,  # noqa: A002
    step: object = None,
) -> tuple[float | None, float | None, float | None]:
    """Validate finite floating-point min, max, and step constraint parameters."""
    min_val = _check_finite_float(min, "min") if min is not None else None
    max_val = _check_finite_float(max, "max") if max is not None else None

    if min_val is not None and max_val is not None and min_val > max_val:
        msg = "min must be less than or equal to max"
        raise ValueError(msg)

    step_val: float | None = None

    if step is not None:
        step_val = _check_finite_float(step, "step")

        if step_val <= 0:
            msg = "step must be greater than 0"
            raise ValueError(msg)

    return min_val, max_val, step_val


def validate_float_value(
    value: object,
    *,
    name: str = "Value",
    min: float | None = None,  # noqa: A002
    max: float | None = None,  # noqa: A002
    step: float | None = None,
) -> float:
    """Validate a finite floating-point value against optional bounds and step."""
    val = _check_finite_float(value, name)

    if min is not None and val < min:
        msg = f"{name} must be >= {min}"
        raise ValueError(msg)

    if max is not None and val > max:
        msg = f"{name} must be <= {max}"
        raise ValueError(msg)

    if step is not None:
        base = min if min is not None else 0.0
        steps = (val - base) / step

        if not math.isclose(
            steps, round(steps), rel_tol=_STEP_REL_TOL, abs_tol=_STEP_ABS_TOL
        ):
            msg = f"{name} must align with step {step}"
            raise ValueError(msg)

    return val


def validate_str_constraints(*, max_length: object = None) -> int | None:
    """Validate optional string maximum length constraint."""
    if max_length is None:
        return None

    max_len = _check_int(max_length, "max_length")

    if max_len < 0:
        msg = "max_length must be non-negative"
        raise ValueError(msg)

    return max_len


def validate_str_value(
    value: object,
    *,
    name: str = "Value",
    max_length: int | None = None,
) -> str:
    """Validate a string value against an optional maximum length."""
    if not isinstance(value, str):
        msg = f"{name} must be a str"
        raise TypeError(msg)

    if max_length is not None and len(value) > max_length:
        msg = f"{name} must be at most {max_length} characters"
        raise ValueError(msg)

    return value


def validate_date_value(value: object, *, name: str = "Value") -> dt.date:
    """Validate that `value` is a `datetime.date` (excluding `datetime.datetime`)."""
    if isinstance(value, dt.datetime) or not isinstance(value, dt.date):
        msg = f"{name} must be a date"
        raise TypeError(msg)

    return value


def validate_time_value(value: object, *, name: str = "Value") -> dt.time:
    """Validate that `value` is a `datetime.time`."""
    if not isinstance(value, dt.time):
        msg = f"{name} must be a time"
        raise TypeError(msg)

    return value


def validate_datetime_value(value: object, *, name: str = "Value") -> dt.datetime:
    """Validate that `value` is a `datetime.datetime`."""
    if not isinstance(value, dt.datetime):
        msg = f"{name} must be a datetime"
        raise TypeError(msg)

    return value
