"""Rate limit: a message must be counted reliably, before the answer is streamed."""

import asyncio

import pytest

import chat


@pytest.fixture
def streamed(monkeypatch):
    """Replace the Gemini/MCP stream with a stub that only records that it ran."""
    runs: list[str] = []

    async def fake_generate(message, user, http_request, history=None):
        runs.append(message)
        yield "data: {}\n\n"

    monkeypatch.setattr(chat, "_generate", fake_generate)
    return runs


async def _chat(client, user, message="hola"):
    return await client.post("/chat", headers=user["headers"], json={"message": message})


async def test_a_message_is_counted_when_the_request_is_accepted(async_client, test_user, fake_backend, streamed):
    resp = await _chat(async_client, test_user)
    assert resp.status_code == 200
    assert fake_backend.usage_count == 1
    assert fake_backend.history == [{"role": "user", "content": "hola"}]


async def test_history_sent_to_the_model_does_not_repeat_the_new_message(
        async_client, test_user, fake_backend, monkeypatch):
    fake_backend.history = [{"role": "user", "content": "antes"}, {"role": "assistant", "content": "ok"}]
    seen = {}

    async def fake_generate(message, user, http_request, history=None):
        seen["history"] = history
        yield "data: {}\n\n"

    monkeypatch.setattr(chat, "_generate", fake_generate)
    await _chat(async_client, test_user, "ahora")
    assert [m["content"] for m in seen["history"]] == ["antes", "ok"]


async def test_a_message_that_cannot_be_counted_is_rejected(async_client, test_user, fake_backend, streamed):
    fake_backend.history_post_status = 500
    resp = await _chat(async_client, test_user)
    assert resp.status_code == 503
    assert streamed == []
    assert fake_backend.usage_count == 0


async def test_the_backend_can_refuse_the_message_with_429(async_client, test_user, fake_backend, streamed):
    # The backend is the place to enforce the limit atomically; honour its answer.
    fake_backend.history_post_status = 429
    resp = await _chat(async_client, test_user)
    assert resp.status_code == 429
    assert streamed == []


async def test_parallel_requests_cannot_exceed_the_limit(async_client, test_user, fake_backend, streamed):
    fake_backend.usage_limit = 5
    fake_backend.usage_count = 4  # one message left
    fake_backend.latency = 0.05
    responses = await asyncio.gather(_chat(async_client, test_user, "a"), _chat(async_client, test_user, "b"))
    assert sorted(r.status_code for r in responses) == [200, 429]
    assert fake_backend.usage_count == 5
    assert len(streamed) == 1


async def test_one_message_below_the_limit_is_accepted(async_client, test_user, fake_backend, streamed):
    fake_backend.usage_count = fake_backend.usage_limit - 1
    assert (await _chat(async_client, test_user)).status_code == 200


async def test_at_the_limit_is_rejected(async_client, test_user, fake_backend, streamed):
    fake_backend.usage_count = fake_backend.usage_limit
    assert (await _chat(async_client, test_user)).status_code == 429
    assert streamed == []


async def test_root_is_never_limited(async_client, test_user, fake_backend, streamed):
    fake_backend.is_root = True
    fake_backend.usage_count = 10_000
    assert (await _chat(async_client, test_user)).status_code == 200
