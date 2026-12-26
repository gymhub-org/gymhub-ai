"""Card schemas: what the chat may show besides text (spec ``chat-generative-ui`` 3.3 and 3.4).

A card is data, never UI code: ``{kind, version, data}`` validated here before it is sent or stored, and again
in the browser. Every model is ``extra="forbid"``; text is plain (no HTML, no URLs); sizes are capped. A card
that does not validate does not exist (``validate`` raises ``CardError``).
"""

import json
import re
from typing import Any, Annotated, Literal, Union
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)

MAX_CARD_BYTES = 16 * 1024
# Room for the ``id`` and ``created_at`` the server adds after validating, so the stored card stays <= 16 KB.
ENVELOPE_RESERVE_BYTES = 128
MAX_CARDS_PER_TURN = 4
MAX_CHART_POINTS = 400

_MARKUP = re.compile(r"<[A-Za-z/!?]|https?://|www\.", re.IGNORECASE)


class CardError(ValueError):
    """The card is not valid; the message names fields and error types, never the values."""


def _plain(value: str) -> str:
    if _MARKUP.search(value):
        raise ValueError("markup and URLs are not allowed")
    return value


Text = Annotated[str, StringConstraints(max_length=200), AfterValidator(_plain)]
Notes = Annotated[str, StringConstraints(max_length=500), AfterValidator(_plain)]
Id = Annotated[str, AfterValidator(lambda v: str(UUID(v)))]
IsoDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Scalar = Union[Text, int, float, bool, None]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- chart -----------------------------------------------------------------

ChartId = Literal[
    "weight_progress", "volume_trend", "muscle_balance", "workout_frequency", "session_duration", "sleep"
]


class ChartData(_Strict):
    chart_id: ChartId
    title: Text
    alt: Text
    period_days: int = Field(ge=1, le=365)
    as_of: IsoDate
    unit: Text | None = None
    metric: Text | None = None
    # The same shape the analytics endpoint of that chart returns; the browser guards each chart's fields.
    points: list[dict[Text, Scalar]] = Field(max_length=MAX_CHART_POINTS)


# --- weekly plan -----------------------------------------------------------

class PlanSet(_Strict):
    reps: int | None = Field(None, ge=0, le=10_000)
    weight_kg: float | None = Field(None, ge=0, le=2_000)
    duration_s: int | None = Field(None, ge=0, le=86_400)
    distance_m: float | None = Field(None, ge=0, le=1_000_000)


class PlanExercise(_Strict):
    exercise_id: Id
    name: Text
    muscle: Text | None = None
    tracking_type: Text
    sets: list[PlanSet] = Field(min_length=1, max_length=10)


class PlanDay(_Strict):
    label: Text | None = None
    date: IsoDate
    start_time: Clock
    end_time: Clock
    title: Text
    exercises: list[PlanExercise] = Field(min_length=1, max_length=12)


class WeeklyPlanData(_Strict):
    title: Text
    notes: Notes | None = None
    days: list[PlanDay] = Field(min_length=1, max_length=7)


# --- small cards -----------------------------------------------------------

class PreviousValue(_Strict):
    value: float
    achieved_at: IsoDate


class PrData(_Strict):
    exercise_id: Id
    name: Text
    metric: Text
    value: float
    unit: Text
    achieved_at: IsoDate
    previous: PreviousValue | None = None


class SummaryExercise(_Strict):
    name: Text
    sets_text: Text
    is_pr: bool = False


class WorkoutSummaryData(_Strict):
    workout_id: Id
    title: Text
    date: IsoDate
    duration_min: int | None = Field(None, ge=0, le=1_440)
    exercises: list[SummaryExercise] = Field(max_length=30)
    volume_kg: float | None = Field(None, ge=0)


class QuickReply(_Strict):
    label: Annotated[str, StringConstraints(min_length=1, max_length=40), AfterValidator(_plain)]
    message: Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(_plain)]


class QuickRepliesData(_Strict):
    items: list[QuickReply] = Field(min_length=1, max_length=4)


# --- envelope --------------------------------------------------------------

class ChartCard(_Strict):
    kind: Literal["chart"]
    version: Literal[1]
    data: ChartData


class WeeklyPlanCard(_Strict):
    kind: Literal["weekly_plan"]
    version: Literal[1]
    data: WeeklyPlanData


class PrCard(_Strict):
    kind: Literal["pr"]
    version: Literal[1]
    data: PrData


class WorkoutSummaryCard(_Strict):
    kind: Literal["workout_summary"]
    version: Literal[1]
    data: WorkoutSummaryData


class QuickRepliesCard(_Strict):
    kind: Literal["quick_replies"]
    version: Literal[1]
    data: QuickRepliesData


_CARD: TypeAdapter[Any] = TypeAdapter(
    Annotated[
        Union[ChartCard, WeeklyPlanCard, PrCard, WorkoutSummaryCard, QuickRepliesCard],
        Field(discriminator="kind"),
    ]
)


def validate(card: dict) -> dict:
    """Return the validated card ``{kind, version, data}``; raise ``CardError`` if it is not valid."""
    try:
        valid = _CARD.validate_python(card)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in exc.errors()[:5])
        raise CardError(problems) from None
    dumped = valid.model_dump(exclude_none=True)
    size = len(json.dumps(dumped, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    if size + ENVELOPE_RESERVE_BYTES > MAX_CARD_BYTES:
        raise CardError(f"card too large: {size} bytes")
    return dumped
