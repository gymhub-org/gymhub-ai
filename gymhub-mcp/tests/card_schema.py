"""The card schemas of the ai-server, loaded by path: a card tool is only right if they accept its card."""

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "ai_server_cards", Path(__file__).resolve().parents[2] / "ai-server" / "cards.py"
)
cards = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cards)

validate = cards.validate
