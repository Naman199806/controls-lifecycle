"""Hands-free voice on the floor (brief 96): words -> one of the app's existing actions, in six languages.

Fixed rules pick the intent (``parse``), screen out bypass and controller-write requests (``screen``) and
build what is read back (``say``, ``speakable``: numbers digit by digit). A model may propose an intent the
rules did not understand (``propose_intent``); its proposal keeps only what was actually said. Nothing here
decides a part is compatible or safe, and nothing writes: the API's confirm card hands the write to the
existing incident endpoints after a person confirms.
"""
from ai.features.voice.guard import GUARD_SOURCE, LOTO_SOURCE, READ_ONLY_SOURCE, SafetyNote, Screen, loto, screen
from ai.features.voice.intent import (
    INTENTS, NEEDS_MACHINE, WRITES, Intent, MachineName, find_catalog, find_fault_code, match_machine, parse,
    with_machine,
)
from ai.features.voice.languages import LANGUAGES, NAMES, SPEECH_LOCALES, fold, normalize_language
from ai.features.voice.propose import FEATURE, Proposed, propose_intent
from ai.features.voice.speech import TEMPLATES, say, speakable, spell

__all__ = [
    "FEATURE", "GUARD_SOURCE", "INTENTS", "LANGUAGES", "LOTO_SOURCE", "NAMES", "NEEDS_MACHINE", "READ_ONLY_SOURCE",
    "SPEECH_LOCALES", "TEMPLATES", "WRITES", "Intent", "MachineName", "Proposed", "SafetyNote", "Screen",
    "find_catalog", "find_fault_code", "fold", "loto", "match_machine", "normalize_language", "parse",
    "propose_intent", "say", "screen", "speakable", "spell", "with_machine",
]
