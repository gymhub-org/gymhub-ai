"""Answers of ``GET /exercises/resolve`` for the tests (shape: the backend ``ExerciseResolution``)."""

RESOLVE = "/exercises/resolve"


def entry(id_: str, name: str, display_name: str | None = None, muscle: str = "pecho") -> dict:
    """An ``ExerciseEntry``: the stored name plus its name in the request locale."""
    return {"id": id_, "name": name, "display_name": display_name, "slug": id_,
            "muscle_id": f"m-{muscle}", "muscle": {"id": f"m-{muscle}", "name": muscle}}


def matched(exercise: dict) -> dict:
    return {"status": "matched", "exercise": exercise}


def ambiguous(*candidates: dict) -> dict:
    return {"status": "ambiguous", "candidates": list(candidates)}


def unknown() -> dict:
    return {"status": "unknown"}


def resolve_calls(fake) -> list:
    """The ``text`` of every ``GET /exercises/resolve`` the tool made, in order."""
    return [params["text"] for _, _, params in fake.calls_for(RESOLVE)]
