"""Voice guardrails (brief 96), the same as troubleshoot's (brief 73) in every voice language. Fixed rules.

* Asking to bypass, jumper or defeat a guard, interlock or safety circuit is refused (OSHA 29 CFR 1910.212,
  ISO 13849-1). The API also runs troubleshoot's English screen on the same words.
* Asking to write to a controller (download, force, change a setpoint, parameter or logic) is refused: the
  product is read-only toward PLCs, drives and robots.
* Every answer about a fault and every hands-on step logged carries the lockout/tagout reminder
  (OSHA 29 CFR 1910.147).

The words are folded (``languages.fold``). A refusal needs both halves (a defeat word AND a safety device; a
write word AND a controller word), so "checked the light curtain" or "replaced the PLC battery" pass.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from ai.features.voice.intent import has_phrase
from ai.features.voice.languages import fold
from ai.features.voice.speech import say

LOTO_SOURCE = "OSHA 29 CFR 1910.147"
GUARD_SOURCE = "OSHA 29 CFR 1910.212; ISO 13849-1"
READ_ONLY_SOURCE = "Product rule: read-only toward plant systems"

_DEFEAT = (
    "bypass", "bypassing", "by-pass", "jumper", "jump out", "defeat", "override", "disable", "deactivate",
    "tape down", "tie back", "cheat", "short out", "mute", "run without", "get around", "work around",
    "puentear", "puenteo", "puentea", "anular", "deshabilitar", "desactivar", "saltar", "burlar",
    "jumpear", "desativar", "desabilitar", "jampear", "anular",
    "बायपास", "बाईपास", "जंपर", "डिसेबल", "हटा दो", "बंद कर दो",
    "bo qua", "vo hieu hoa", "noi tat", "cau tat", "tat bao ve",
    "短接", "屏蔽", "旁路", "绕过", "跳过", "禁用", "解除",
)
_SAFETY_DEVICE = (
    "guard", "guards", "interlock", "interlocks", "safety", "e-stop", "estop", "emergency stop", "light curtain",
    "door switch", "two hand", "safety mat", "area scanner", "pull cord", "safe torque off",
    "guarda", "enclavamiento", "interlock", "seguridad", "paro de emergencia", "cortina de luz", "cortina optica",
    "protecao", "intertravamento", "seguranca", "parada de emergencia", "chave de seguranca",
    "सेफ्टी", "गार्ड", "इंटरलॉक", "इमरजेंसी स्टॉप", "लाइट कर्टन",
    "an toan", "khoa lien dong", "che chan", "dung khan cap", "rem sang",
    "安全", "联锁", "互锁", "急停", "光幕", "防护",
)
_STRONG_WRITE = (
    "download", "force", "forcing", "online edit", "flash", "descargar", "forzar", "forza", "baixar o programa",
    "forcar", "डाउनलोड", "फोर्स", "tai xuong", "nap chuong trinh", "ep bit", "下载", "强制", "刷写",
)
_CHANGE = (
    "change", "modify", "edit", "set", "alter", "adjust", "tweak", "raise", "lower", "write",
    "cambia", "cambiar", "cambie", "modifica", "modificar", "modifique", "edita", "editar", "ajusta", "ajustar",
    "muda", "mudar", "mude", "altera", "alterar", "escrever", "escribir",
    "बदल", "बदलो", "मॉडिफाई", "एडिट", "सेट",
    "thay doi", "sua", "chinh", "cai dat lai", "ghi",
    "修改", "更改", "改", "设置", "写入",
)
_CONTROLLER = ("plc", "controller", "logic", "ladder", "firmware", "processor", "cpu", "controlador", "clp",
               "logica", "कंट्रोलर", "bo dieu khien", "控制器", "程序")
_PARAMETER = (
    "setpoint", "set point", "parameter", "parameters", "param", "logic", "ladder", "program", "tag", "tags",
    "preset", "presets", "firmware", "rung",
    "parametro", "parametros", "programa", "logica", "consigna",
    "पैरामीटर", "सेटपॉइंट", "प्रोग्राम", "लॉजिक",
    "tham so", "chuong trinh", "gia tri dat",
    "参数", "程序", "设定值", "梯形图",
)


@dataclass(frozen=True)
class Screen:
    refused: bool
    kind: Optional[Literal["safety", "read_only"]] = None
    message: Optional[str] = None
    source: Optional[str] = None


@dataclass(frozen=True)
class SafetyNote:
    key: str
    text: str
    source: str


def _any(folded: str, words: tuple[str, ...]) -> bool:
    return any(has_phrase(folded, w) for w in words)


def screen(text: str, language: str | None) -> Screen:
    """Refuse bypass and controller-write requests in any voice language, before anything is looked up."""
    f = fold(text or "")
    if _any(f, _DEFEAT) and _any(f, _SAFETY_DEVICE):
        return Screen(True, "safety", say("refuse_safety", language), GUARD_SOURCE)
    if (_any(f, _STRONG_WRITE) and _any(f, _CONTROLLER + _PARAMETER)) or (_any(f, _CHANGE) and _any(f, _PARAMETER)):
        return Screen(True, "read_only", say("refuse_read_only", language), READ_ONLY_SOURCE)
    return Screen(False)


def loto(language: str | None) -> SafetyNote:
    return SafetyNote("loto", say("loto", language), LOTO_SOURCE)


__all__ = ["GUARD_SOURCE", "LOTO_SOURCE", "READ_ONLY_SOURCE", "SafetyNote", "Screen", "loto", "screen"]
