"""A proposed memory reaches the user as a ``memory_pending`` event and is stored only by their request."""

import json

from tests.test_chat_generate import FakeGemini, FakeSession, Turn, call, chunk, stack, text  # noqa: F401

INJURY = {"key": "injury", "value": "left shoulder since March"}
PENDING = json.dumps({"pending_confirmation": True, "saved": False, "memory": INJURY})


def _answer_with(monkeypatch, result: str):
    original_init = FakeSession.__init__

    def init(self, read, write):
        original_init(self, read, write)
        self.results["save_memory"] = result

    monkeypatch.setattr(FakeSession, "__init__", init)
    return FakeGemini([
        Turn(chunk(call("save_memory", INJURY))),
        Turn(chunk(text("¿Quieres que lo recuerde?"))),
    ])


async def test_mentioning_an_injury_stores_nothing_and_asks_the_user(stack, monkeypatch):  # noqa: F811
    stack.install(_answer_with(monkeypatch, PENDING))
    events = await stack.run(message="me duele el hombro izquierdo")

    assert [e for e in events if e["type"] == "memory_pending"] == [{"type": "memory_pending", "memory": INJURY}]
    assert stack.backend.memories == []


async def test_the_user_stores_it_by_accepting(async_client, test_user, fake_backend):
    response = await async_client.post("/chat/memory", json=INJURY, headers=test_user["headers"])
    assert response.status_code == 200
    assert [(m["key"], m["value"]) for m in fake_backend.memories] == [tuple(INJURY.values())]


async def test_a_refused_proposal_shows_nothing_to_accept(stack, monkeypatch):  # noqa: F811
    stack.install(_answer_with(monkeypatch, json.dumps({"error": "value is too long"})))
    assert "memory_pending" not in [e["type"] for e in await stack.run()]


async def test_the_prompt_asks_for_a_yes_before_proposing(stack):  # noqa: F811
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    await stack.run()
    prompt = gemini.requests[0][2].system_instruction
    assert "wait for a clear yes" in prompt and "never say it is saved" in prompt
