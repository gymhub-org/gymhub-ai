"""The set model on the tool side: one set is one row with separate numeric fields.

Which fields a set needs depends on the exercise's tracking type (``weight_reps``: reps and
weight_kg; ``reps``: reps; ``duration``: duration_s; ``weight_duration``: weight_kg and
duration_s; ``cardio``: duration_s and/or distance_m). The backend owns that validation and
answers a 422 that names the missing field; the tools only shape the payload and never guess
a type. The old ``value`` + ``measurement`` pair is still accepted and sent as it came.
"""

import math

SET_FIELDS = ("reps", "weight_kg", "duration_s", "distance_m")

_LABELS = {"reps": "{} reps", "weight_kg": "{} kg", "duration_s": "{} s", "distance_m": "{} m"}


def _number(name: str, raw):
    """``raw`` as a number (a decimal comma is fine); ``reps`` is an int when it is whole."""
    if isinstance(raw, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = float(str(raw).strip().replace(",", ".")) if isinstance(raw, str) else float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    if name == "reps" and number.is_integer():
        return int(number)
    return number


def build_set(entry: dict) -> dict:
    """The set fields to send for one set the model described.

    ``entry`` carries the set-model fields, or the legacy ``value`` (+ ``measurement``, ``kg``
    by default). Returns that part of the payload, or ``{"error": ...}`` when the set is empty,
    mixes both shapes or has a value that is not a number.
    """
    given = {k: entry[k] for k in SET_FIELDS if entry.get(k) not in (None, "")}
    value = entry.get("value")
    has_legacy = value not in (None, "")
    if given and has_legacy:
        return {"error": "A set takes either reps / weight_kg / duration_s / distance_m or value + measurement, not both."}
    if given:
        try:
            return {k: _number(k, v) for k, v in given.items()}
        except ValueError as exc:
            return {"error": str(exc)}
    if has_legacy:
        return {"value": str(value), "measurement": entry.get("measurement") or "kg"}
    return {"error": "A set needs its fields: reps, weight_kg, duration_s and/or distance_m, as the exercise's tracking type requires."}


# Per tracking type: the fields a set needs, and those it may also carry (backend ``set_model``).
_REQUIRED = {
    "weight_reps": ("reps", "weight_kg"),
    "reps": ("reps",),
    "duration": ("duration_s",),
    "weight_duration": ("weight_kg", "duration_s"),
    "cardio": (),
}
_OPTIONAL = {"reps": ("weight_kg",), "cardio": ("duration_s", "distance_m")}


def fields_taken(tracking_type: str) -> str:
    """The set fields of a tracking type in words, e.g. ``reps (optional: weight_kg)``."""
    if tracking_type == "cardio":
        return "duration_s and/or distance_m"
    required = " and ".join(_REQUIRED[tracking_type])
    optional = ", ".join(_OPTIONAL.get(tracking_type, ()))
    return f"{required} (optional: {optional})" if optional else required


def check_for_type(tracking_type, fields: dict) -> str | None:
    """Why set-model ``fields`` do not fit ``tracking_type``, or ``None`` when they do.

    An unknown or missing type is not checked (the backend decides); legacy pairs never are.
    """
    if tracking_type not in _REQUIRED or "value" in fields:
        return None
    given = {k for k in fields if k in SET_FIELDS}
    missing = [k for k in _REQUIRED[tracking_type] if k not in given]
    if missing:
        return f"{tracking_type} sets need {', '.join(missing)}."
    if tracking_type == "cardio" and not given & {"duration_s", "distance_m"}:
        return "cardio sets need duration_s or distance_m."
    extra = sorted(given - set(_REQUIRED[tracking_type]) - set(_OPTIONAL.get(tracking_type, ())))
    if extra:
        return f"{tracking_type} sets do not take {', '.join(extra)}."
    return None


def describe_set(fields: dict) -> str:
    """Short text of a set for the tool's answer: ``8 reps, 80 kg`` (or the legacy ``80 kg``)."""
    if "value" in fields:
        return f"{fields['value']} {fields['measurement']}".strip()
    return ", ".join(_LABELS[k].format(f"{fields[k]:g}") for k in SET_FIELDS if k in fields)


def _legacy_fields(value, measurement) -> dict:
    """What the backend derives from a legacy pair (mirror of its ``legacy_fields``)."""
    unit = str(measurement or "").strip().lower()
    try:
        number = float(str(value or "").strip().replace(",", "."))
    except ValueError:
        return {}
    if not math.isfinite(number) or number < 0:
        return {}
    if unit in ("kg", "kgs"):
        return {"weight_kg": number}
    if unit in ("s", "sec", "secs", "seg", "segs"):
        return {"duration_s": number}
    if unit in ("min", "mins"):
        return {"duration_s": number * 60}
    if unit in ("reps", "rep") and number.is_integer():
        return {"reps": int(number)}
    return {}


def resend_stored_set(stored: dict) -> dict:
    """Payload that re-sends a set read from the backend, losing nothing it holds.

    A row that only holds what its legacy pair implies (every backfilled row) goes back as the
    pair: it fits any tracking type, while set fields could fail the type's checks (a weighted
    row has no reps). A row with more (reps next to the weight, a distance) was written in the
    set model and goes back as its fields.
    """
    base = {"exercise_id": stored["exercise_id"], "is_completed": stored.get("is_completed", True)}
    present = {k: stored[k] for k in SET_FIELDS if stored.get(k) is not None}
    implied = _legacy_fields(stored.get("value"), stored.get("measurement"))
    same = set(present) == set(implied) and all(math.isclose(present[k], implied[k]) for k in present)
    if present and not same:
        return {**base, **present}
    return {**base, "value": stored.get("value", ""), "measurement": stored.get("measurement", "")}
