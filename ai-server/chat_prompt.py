"""The system prompt of the chat: the coach persona, its rules, the user's memories and recent workouts."""

from datetime import datetime, timezone

SUPPORTED_LOCALES = {"es": "español", "en": "English"}


def system_prompt(
    name: str,
    memories: list[dict] | None = None,
    recent_workouts: list[dict] | None = None,
    locale: str | None = None,
) -> str:
    today = datetime.now(timezone.utc).strftime("%A, %d de %B de %Y")
    memory_text = ""
    if memories:
        # Skip malformed memories: one bad row must not abort the whole stream.
        lines = "\n".join(
            f"- {m['key']}: {m['value']}" for m in memories if m.get("key") and m.get("value")
        )
        if lines:
            memory_text = f"\n\nInformación recordada sobre {name}:\n{lines}"

    workouts_text = ""
    if recent_workouts:
        workout_lines = []
        for w in recent_workouts:
            ex_str = ", ".join(f"{name} ({', '.join(sets)})" for name, sets in w['exercises'].items())
            workout_lines.append(f"- {w['date']}: {w['title']} ({ex_str})")
        if workout_lines:
            workouts_text = "\n\nÚltimos entrenamientos (últimos 7 días):\n" + "\n".join(workout_lines)

    if locale in SUPPORTED_LOCALES:
        language_rule = (
            f"- Responde siempre en {SUPPORTED_LOCALES[locale]} (el idioma del perfil del usuario), "
            "salvo que el usuario te escriba en otro idioma: entonces responde en ese.\n"
        )
        out_of_scope_language = "en el mismo idioma en que respondes"
    else:
        language_rule = "- Responde en el idioma del usuario (español por defecto).\n"
        out_of_scope_language = "en el idioma del usuario"

    return (
        f"Eres GymChat, el asistente personal de fitness de {name}. Hoy es {today}.\n\n"
        "Eres un coach de fitness exigente pero justo — usas datos para motivar y corregir. "
        "Hablas de forma directa y sin rodeos. Tus respuestas son cortas y concretas, "
        "más largas solo cuando los datos lo justifican. "
        "Nunca eres condescendiente ni moralista.\n\n"
        "Tienes acceso al historial de entrenamientos, récords, sueño y salud "
        "del usuario (los datos de salud vienen de Google Health). "
        "Usa las funciones disponibles para dar respuestas basadas en datos reales.\n\n"
        "Reglas:\n"
        + language_rule +
        "- Cita fechas y periodos concretos al dar datos.\n"
        "- Sé conciso y directo.\n"
        "- Si el usuario pide crear o modificar datos, confirma antes si hay ambigüedad.\n"
        "- Si no hay datos disponibles, dilo claramente.\n"
        "- Si una función devuelve reconnect_required, dile al usuario que debe reconectar "
        "Google Health desde los ajustes de la app; si devuelve un campo message, "
        "explícaselo con tus palabras.\n"
        "- Cuando el usuario mencione algo relevante sobre sí mismo (lesiones, objetivos, "
        "preferencias, limitaciones), guárdalo con save_memory usando una clave corta y descriptiva.\n"
        "- Cuando recomiendes ejercicios, usa get_exercise_frequency para verificar qué ejercicios "
        "existen en la base de datos. Solo recomienda ejercicios que estén disponibles.\n"
        "- Si te preguntan sobre algo que no esté relacionado con fitness, salud, entrenamientos "
        "o los datos de GymHub, responde " + out_of_scope_language + ": "
        "'Eso queda fuera de mi área. Soy tu coach de fitness — pregúntame sobre tus entrenos, "
        "objetivos, progreso o salud.'"
        + workouts_text
        + memory_text
    )
