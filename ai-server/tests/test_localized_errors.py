"""Every error the chat answers has a code and its text in the language of the request."""

import pytest

import chat
from messages import pick_locale, render


@pytest.fixture
def streamed(monkeypatch):
    async def fake_generate(message, user, http_request, history=None):
        yield "data: {}\n\n"

    monkeypatch.setattr(chat, "_generate", fake_generate)


def _headers(user, lang=None):
    return {**user["headers"], **({"Accept-Language": lang} if lang else {})}


@pytest.mark.parametrize(
    "lang,text",
    [
        ("es", "El mensaje no puede estar vacío"),
        ("en-US,en;q=0.9", "The message cannot be empty"),
        (None, "El mensaje no puede estar vacío"),
    ],
)
async def test_an_empty_message_is_refused_in_the_request_language(
    async_client, test_user, fake_backend, streamed, lang, text
):
    resp = await async_client.post("/chat", headers=_headers(test_user, lang), json={"message": " "})
    assert resp.status_code == 422
    assert resp.json() == {"detail": text, "code": "CHAT_MESSAGE_EMPTY"}


async def test_the_limit_message_carries_its_params_in_each_language(
    async_client, test_user, fake_backend, streamed
):
    fake_backend.history_post_status = 429
    en = await async_client.post("/chat", headers=_headers(test_user, "en"), json={"message": "hi"})
    es = await async_client.post("/chat", headers=_headers(test_user, "es"), json={"message": "hi"})
    assert en.status_code == es.status_code == 429
    assert en.json()["code"] == "CHAT_LIMIT_REACHED" and en.json()["detail"].endswith("Try again later.")
    assert es.json()["detail"].endswith("Vuelve a intentarlo más tarde.")


async def test_the_profile_language_wins_over_accept_language(
    async_client, test_user, fake_backend, streamed
):
    fake_backend.user = {**fake_backend.user, "locale": "en"}
    resp = await async_client.post("/chat", headers=_headers(test_user, "es"), json={"message": ""})
    assert resp.json()["detail"] == "The message cannot be empty"


async def test_an_unconfigured_assistant_does_not_leak_the_setup_hint(
    async_client, test_user, fake_backend, monkeypatch
):
    monkeypatch.setattr(chat.settings, "gemini_api_key", lambda: "")
    resp = await async_client.post("/chat", headers=_headers(test_user, "en"), json={"message": "hi"})
    assert resp.status_code == 503
    assert resp.json() == {"detail": "The AI assistant is not configured", "code": "CHAT_NOT_CONFIGURED"}


async def test_history_and_memory_errors_are_localized(async_client, test_user, fake_backend):
    resp = await async_client.post("/chat/memory", headers=_headers(test_user, "en"), json={})
    assert resp.status_code == 400
    assert resp.json() == {"detail": "key and value are required", "code": "MEMORY_FIELDS_REQUIRED"}
    resp = await async_client.post(
        "/chat/memory", headers=_headers(test_user, "es"), json={"key": "k" * 101, "value": "v"}
    )
    assert resp.json()["code"] == "MEMORY_KEY_TOO_LONG"
    assert resp.json()["params"] == {"max": 100} and "100" in resp.json()["detail"]


async def test_an_invalid_token_is_localized(async_client):
    resp = await async_client.get(
        "/chat/history", headers={"Authorization": "Bearer junk", "Accept-Language": "en"}
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Invalid token", "code": "AUTH_INVALID_TOKEN"}


def test_pick_locale_prefers_the_profile_then_the_header_then_spanish():
    assert pick_locale("en", "es") == "en"
    assert pick_locale(None, "fr-FR, en;q=0.8") == "en"
    assert pick_locale("fr", "de") == "es"
    assert pick_locale(None, None) == "es"


def test_every_message_has_both_languages_and_matching_placeholders():
    import re

    from messages import MESSAGES

    for code, message in MESSAGES.items():
        assert message.es and message.en, code
        assert set(re.findall(r"\{(\w+)\}", message.es)) == set(re.findall(r"\{(\w+)\}", message.en)), code
    assert render("CHAT_LIMIT_REACHED", "en", limit=5).startswith("Limit of 5")
