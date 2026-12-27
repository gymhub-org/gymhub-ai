"""Texts the server itself puts on a card, in the user's language (Spanish, English and Turkish).

The model writes the title and the alt of a chart in the user's language; when it gives none, these fill in.
The same goes for the line stored as the message text when the model writes no text, so the history never
shows English to a Spanish or Turkish user. ``messages.py`` covers errors in Spanish and English only; the
frontend also speaks Turkish, so the cards do.
"""

CARD_LOCALES = ("es", "en", "tr")
DEFAULT_LOCALE = "es"

CHART_TITLES = {
    "volume_trend": {"es": "Volumen de entrenamiento", "en": "Training volume", "tr": "Antrenman hacmi"},
    "muscle_balance": {"es": "Equilibrio muscular", "en": "Muscle balance", "tr": "Kas dengesi"},
    "workout_frequency": {"es": "Entrenamientos por semana", "en": "Workouts per week", "tr": "Haftalık antrenman"},
    "session_duration": {"es": "Duración de las sesiones", "en": "Session duration", "tr": "Seans süresi"},
    "weight_progress": {"es": "Progresión del ejercicio", "en": "Exercise progress", "tr": "Egzersiz gelişimi"},
    "sleep": {"es": "Sueño", "en": "Sleep", "tr": "Uyku"},
}
# "{title}: last {days} days"
ALT_PERIOD = {
    "es": "{title}: últimos {days} días",
    "en": "{title}: last {days} days",
    "tr": "{title}: son {days} gün",
}
# Stored as the text of a message that has cards but no text.
SHOWN_LINE = {"es": "Aquí lo tienes.", "en": "Here it is.", "tr": "İşte burada."}


def pick_locale(profile_locale: str | None, accept_language: str | None) -> str:
    """The profile language, else the first supported ``Accept-Language`` tag, else Spanish."""
    if profile_locale in CARD_LOCALES:
        return profile_locale
    for part in (accept_language or "").split(","):
        tag = part.split(";")[0].strip().lower()[:2]
        if tag in CARD_LOCALES:
            return tag
    return DEFAULT_LOCALE


def chart_title(chart_id: str, locale: str) -> str | None:
    texts = CHART_TITLES.get(chart_id)
    return texts[locale] if texts else None


def chart_alt(title: str, period_days: int, locale: str) -> str:
    return ALT_PERIOD[locale].format(title=title, days=period_days)


def shown_line(locale: str) -> str:
    return SHOWN_LINE[locale]
