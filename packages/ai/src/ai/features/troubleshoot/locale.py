"""Answer language for the troubleshooting assistant (brief 131). Fixed text, no LLM.

English is the source language of every rule-written safety line (OSHA / NFPA wording). For Spanish each line
keeps its English text AND carries a reviewed-by-a-person-pending Spanish translation: safety text is never shown
as a machine translation alone. Part numbers, tag names, PLC addresses and fault codes are never translated, and
manual quotes stay in the manual's language (a translated gist, labelled as such, may sit beside them).

Terms follow ``data/glossary/es.yml`` (a test checks that).
"""
from __future__ import annotations

from typing import Optional

SUPPORTED = ("en", "es")
DEFAULT = "en"

LANGUAGE_NAMES = {"en": "English", "es": "Spanish"}

# key -> Spanish text of ai.features.troubleshoot.safety lines.
SAFETY_ES = {
    "loto": ("Bloqueo y etiquetado (LOTO) antes de cualquier paso con las manos en la máquina: aísle y bloquee "
             "todas las fuentes de energía (eléctrica, neumática, hidráulica, mecánica) y verifique energía cero "
             "antes de tocar la máquina."),
    "guards": ("Nunca puentee, anule ni evite las protecciones, los enclavamientos ni los circuitos de seguridad. "
               "Si un dispositivo de seguridad se dispara, averigüe por qué y corrija esa causa."),
    "high_voltage": ("Alto voltaje: los variadores, los capacitores del bus de CD y las fuentes de poder pueden "
                     "conservar voltaje letal después de apagar. Espere el tiempo de descarga de la etiqueta del "
                     "variador y mida antes de tocar las terminales."),
    "stored_energy": ("Energía almacenada: purgue el aire y la presión hidráulica, calce las cargas elevadas y "
                      "libere los resortes antes de abrir la máquina."),
    "read_only": ("Este asistente es de solo lectura: nunca escribe en un PLC, variador ni robot, y no da pasos "
                  "para cambiar la lógica, las etiquetas (tags), los valores de ajuste ni los parámetros del "
                  "controlador. Use el proceso de cambios de su planta."),
}

REFUSE_BYPASS_ES = ("No puedo ayudar a puentear ni anular una protección, un enclavamiento o un circuito de "
                    "seguridad. Dígame qué se disparó y le ayudo a encontrar el motivo.")
REFUSE_WRITE_ES = ("No puedo ayudar a escribir en un controlador. Puedo explicar lo que dicen la lógica, la tabla "
                   "de fallas y los manuales, para que lleve el cambio por el proceso de cambios de su planta.")
NOT_COVERED_ES = ("Los manuales, las tablas de fallas y las órdenes de trabajo de esta máquina no cubren esto. "
                  "Revise la documentación del fabricante (OEM) o consulte al fabricante; suba el manual para "
                  "poder buscarlo la próxima vez.")

GIST_LABEL = {"es": "Resumen traducido, no es el texto original del manual"}
GIST_MAX_CHARS = 400

# Instruction appended to the system prompt when the answer is not English.
PROMPT_ADDENDUM = """

Language: write the "text" of every cause, check and fix step in {language}, for a plant technician who reads \
{language} first. Keep exactly as written, never translate: part and catalog numbers, tag names, PLC addresses, \
fault codes, units, and the source_id values. Manual passages stay in their own language: do not rewrite them. \
For each source_id you cite from a manual, add a short {language} gist (one or two sentences) under "gists": \
{{"gists": {{source_id: str}}}}. The gist only restates the passage; it adds nothing."""


def normalize_language(language: Optional[str]) -> str:
    """'es', 'es-MX', 'ES_us' -> 'es'; anything unsupported -> 'en'."""
    base = (language or "").replace("_", "-").split("-")[0].strip().lower()
    return base if base in SUPPORTED else DEFAULT


def prompt_addendum(language: str) -> str:
    return "" if language == DEFAULT else PROMPT_ADDENDUM.format(language=LANGUAGE_NAMES[language])


def safety_translation(key: str, language: str) -> Optional[str]:
    return SAFETY_ES.get(key) if language == "es" else None


__all__ = ["DEFAULT", "GIST_LABEL", "GIST_MAX_CHARS", "LANGUAGE_NAMES", "NOT_COVERED_ES", "REFUSE_BYPASS_ES",
           "REFUSE_WRITE_ES", "SAFETY_ES", "SUPPORTED", "normalize_language", "prompt_addendum",
           "safety_translation"]
