"""Tool results that carry a card, turned into ``card`` events (spec ``chat-generative-ui`` 5.1).

A card tool answers ``{"summary": ..., "card": {kind, version, data}}``. If the card validates it is shown and
stored; the model only gets the summary (it cannot "improve" the numbers and the tokens are saved). If it does
not validate, the card is dropped and the model is told, so it answers in text.
"""

import json
import logging
import uuid
from datetime import datetime, timezone

import card_texts
import cards as card_schemas

logger = logging.getLogger(__name__)

# Tools that produce cards: not listed to the model while ``CHAT_CARDS_ENABLED`` is off.
CARD_TOOLS = frozenset({"show_chart", "propose_weekly_plan", "show_pr", "show_workout_summary", "suggest_replies"})

# Status code per tool, sent before it runs; the frontend maps the code to a label.
STATUS_BY_TOOL = {"show_chart": "building_chart", "propose_weekly_plan": "building_plan"}
DEFAULT_STATUS = "reading_data"
MAX_SUMMARY_CHARS = 500


def status_code(tool_name: str) -> str:
    return STATUS_BY_TOOL.get(tool_name, DEFAULT_STATUS)


class CardCollector:
    """The cards of one chat turn: validates, caps and remembers them for the stored message."""

    def __init__(self, enabled: bool, locale: str = card_texts.DEFAULT_LOCALE):
        self.enabled = enabled
        self.locale = locale
        self.cards: list[dict] = []

    def handle(self, tool_name: str, result_text: str) -> tuple[str, dict | None]:
        """Return ``(text for the model, card event or None)`` for one tool result."""
        if not self.enabled:
            return result_text, None
        try:
            result = json.loads(result_text)
        except ValueError:
            return result_text, None
        if not isinstance(result, dict) or "card" not in result:
            return result_text, None

        summary = str(result.get("summary", ""))[:MAX_SUMMARY_CHARS]
        card = self._accept(tool_name, result["card"])
        if card is None:
            return json.dumps({"summary": summary, "card_shown": False}, ensure_ascii=False), None
        self.cards.append(card)
        shown = {"summary": summary, "card_shown": True, "card_kind": card["kind"]}
        return json.dumps(shown, ensure_ascii=False), {"type": "card", "card": card}

    def _accept(self, tool_name: str, raw) -> dict | None:
        if len(self.cards) >= card_schemas.MAX_CARDS_PER_TURN:
            logger.warning("Card from %s dropped: more than %d cards in a turn", tool_name, card_schemas.MAX_CARDS_PER_TURN)
            return None
        try:
            valid = card_schemas.validate(self._with_default_texts(raw))
        except (card_schemas.CardError, TypeError) as exc:
            # The problems name fields and error types only: card data is health data and stays out of logs.
            logger.warning("Card from %s dropped: %s", tool_name, exc)
            return None
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"id": str(uuid.uuid4()), **valid, "created_at": created}

    def _with_default_texts(self, raw):
        """A chart without title or alt gets them in the user's language (the tool knows no locale)."""
        data = raw.get("data") if isinstance(raw, dict) else None
        if not (isinstance(raw, dict) and raw.get("kind") == "chart" and isinstance(data, dict)):
            return raw
        title = data.get("title") or card_texts.chart_title(str(data.get("chart_id")), self.locale)
        days = data.get("period_days")
        filled = {**data, **({"title": title} if title else {})}
        if title and not data.get("alt") and isinstance(days, int):
            filled["alt"] = card_texts.chart_alt(title, days, self.locale)
        return {**raw, "data": filled}

    def fallback_content(self) -> str:
        """Text for a message that has cards but no text: a short line in the user's language, never empty."""
        return card_texts.shown_line(self.locale)
