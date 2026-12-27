"""User-facing texts of the AI server in Spanish and English, keyed by a stable ``code``.

Every error the chat answers (HTTP errors and the ``error`` events of the stream) carries a ``code``
and its text in the language of the request: the profile locale, else ``Accept-Language``, else
Spanish. The frontend shows the text, or translates the ``code`` (with ``params``) itself.
"""
from dataclasses import dataclass

from fastapi import HTTPException, Request

SUPPORTED = ("es", "en")
DEFAULT_LOCALE = "es"


@dataclass(frozen=True)
class Message:
    es: str
    en: str


MESSAGES: dict[str, Message] = {
    "AUTH_INVALID_TOKEN": Message("Token inválido", "Invalid token"),
    "AUTH_VALIDATION_FAILED": Message("No se pudo validar el usuario", "Could not validate the user"),
    "AUTH_BACKEND_UNAVAILABLE": Message("Backend no disponible", "Backend unavailable"),
    "AUTH_USER_NOT_FOUND": Message("Usuario no encontrado", "User not found"),
    "MEMORY_FIELDS_REQUIRED": Message("key y value son obligatorios", "key and value are required"),
    "MEMORY_KEY_TOO_LONG": Message(
        "key supera los {max} caracteres", "key is longer than {max} characters"
    ),
    "MEMORY_VALUE_TOO_LONG": Message(
        "value supera los {max} caracteres", "value is longer than {max} characters"
    ),
    "MEMORY_SAVE_FAILED": Message("Error al guardar memoria", "Could not save the memory"),
    "MEMORY_NOT_FOUND": Message("Memoria no encontrada", "Memory not found"),
    "MEMORY_DELETE_FAILED": Message("Error al borrar memoria", "Could not delete the memory"),
    "HISTORY_DELETE_FAILED": Message("Error al borrar historial", "Could not delete the history"),
    "CHAT_LIMIT_REACHED": Message(
        "Límite de {limit} consultas alcanzado. Vuelve a intentarlo más tarde.",
        "Limit of {limit} queries reached. Try again later.",
    ),
    "CHAT_MESSAGE_EMPTY": Message("El mensaje no puede estar vacío", "The message cannot be empty"),
    "CHAT_MESSAGE_TOO_LONG": Message(
        "El mensaje supera los {max} caracteres", "The message is longer than {max} characters"
    ),
    "CHAT_MESSAGE_INVALID": Message("El mensaje no es válido", "The message is not valid"),
    "CHAT_NOT_CONFIGURED": Message(
        "El asistente de IA no está configurado", "The AI assistant is not configured"
    ),
    "CHAT_USAGE_UNVERIFIED": Message(
        "No se pudo verificar el límite de uso. Inténtalo de nuevo en unos segundos.",
        "Could not verify the usage limit. Try again in a few seconds.",
    ),
    "CHAT_COUNT_FAILED": Message(
        "No se pudo registrar tu mensaje. Inténtalo de nuevo en unos segundos.",
        "Could not register your message. Try again in a few seconds.",
    ),
    "CHAT_NO_ANSWER": Message(
        "El asistente no pudo generar una respuesta. Inténtalo de nuevo.",
        "The assistant could not generate an answer. Try again.",
    ),
    "CHAT_FAILED": Message(
        "El asistente ha fallado. Inténtalo de nuevo.", "The assistant failed. Try again."
    ),
}


def pick_locale(profile_locale: str | None, accept_language: str | None) -> str:
    """The profile locale, else the first supported ``Accept-Language`` tag, else Spanish."""
    if profile_locale in SUPPORTED:
        return profile_locale
    for part in (accept_language or "").split(","):
        tag = part.split(";")[0].strip().lower()
        if tag[:2] in SUPPORTED:
            return tag[:2]
    return DEFAULT_LOCALE


def request_locale(request: Request, profile_locale: str | None = None) -> str:
    return pick_locale(profile_locale, request.headers.get("accept-language"))


def render(code: str, locale: str, **params) -> str:
    message = MESSAGES[code]
    text = message.en if locale == "en" else message.es
    return text.format(**params) if params else text


def fields(code: str, locale: str, **params) -> dict:
    """``{"message", "code", "params"?}`` for an ``error`` event of the stream."""
    out: dict[str, object] = {"message": render(code, locale, **params), "code": code}
    if params:
        out["params"] = params
    return out


class ApiError(HTTPException):
    """An HTTP error with a ``code`` and its text in the request language."""

    def __init__(self, status_code: int, code: str, locale: str, **params):
        super().__init__(status_code=status_code, detail=render(code, locale, **params))
        self.code = code
        self.params = params
