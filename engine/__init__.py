"""Edgerunners standard-library game engine package."""

from __future__ import annotations

from engine.game import TurnEvent, TurnResult, apply_turn, initial_state, legal_commands
from engine.persistence import load_state_file, save_state_atomic
from engine.validation import ValidationError, dumps_state, loads_state, parse_title, validate_state

__all__ = [
    "TurnEvent",
    "TurnResult",
    "ValidationError",
    "apply_turn",
    "dumps_state",
    "initial_state",
    "legal_commands",
    "load_state_file",
    "loads_state",
    "parse_title",
    "save_state_atomic",
    "validate_state",
]
