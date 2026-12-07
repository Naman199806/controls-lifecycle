"""Tasks the CLI can evaluate. Each factory takes (llm, golden_path) and returns a task function."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from ai.core.llm import LLMResponse, Message, ToolSpec, Usage


class UsageRecorder:
    """Wraps an `LLMClient` and sums token usage, so tasks that hide their LLMResponse can be costed."""

    def __init__(self, inner: Any):
        self.inner = inner
        self.usage = Usage()
        self.model = ""

    def reset(self) -> None:
        self.usage = Usage()

    def complete(self, messages: list[Message], *, system: str = "",
                 tools: Optional[list[ToolSpec]] = None, max_tokens: int = 2048,
                 temperature: float = 0.0) -> LLMResponse:
        r = self.inner.complete(messages, system=system, tools=tools,
                                max_tokens=max_tokens, temperature=temperature)
        self.usage = Usage(self.usage.input_tokens + r.usage.input_tokens,
                           self.usage.output_tokens + r.usage.output_tokens)
        self.model = r.model or self.model
        return r


_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _find_image(name: str, golden_path: Path) -> Path:
    for base in (golden_path.parent, golden_path.parent.parent / "tests" / "fixtures"):
        if (base / name).is_file():
            return base / name
    raise FileNotFoundError(f"image {name!r} not found next to {golden_path} or in tests/fixtures")


def nameplate_task(llm: Any, golden_path: str | Path) -> Callable[[Any], Any]:
    from ai.features.nameplate import extract_nameplate

    rec = UsageRecorder(llm)
    golden_path = Path(golden_path)

    def run(inp: dict) -> tuple[Any, LLMResponse]:
        img = _find_image(inp["image"], golden_path)
        rec.reset()
        proposal = extract_nameplate(rec, img.read_bytes(), _MEDIA.get(img.suffix.lower(), "image/png"),
                                     hint=inp.get("hint"))
        return proposal, LLMResponse(usage=rec.usage, model=rec.model)

    return run


# --- scripted replay --------------------------------------------------------
#
# Pass SCRIPTED as the llm to replay each row's `input.script` through FakeLLM (CI, no network).
# Any other llm ignores the script and answers for real.
SCRIPTED = "scripted"


def _scripted_llm(inp: dict) -> Any:
    from ai.core.fake import FakeLLM
    from ai.core.llm import ToolCall

    responses = []
    for i, step in enumerate(inp.get("script") or []):
        calls = [ToolCall(id=f"t{i}_{j}", name=c["name"], input=c.get("input", {}))
                 for j, c in enumerate(step.get("tool_calls") or [])]
        responses.append(LLMResponse(text=step.get("text", ""), tool_calls=calls,
                                     stop_reason="tool_use" if calls else "end_turn",
                                     usage=Usage(step.get("input_tokens", 0), step.get("output_tokens", 0)),
                                     model="fake"))
    return FakeLLM(responses)


def _row_llm(llm: Any, inp: dict) -> Any:
    return _scripted_llm(inp) if llm == SCRIPTED else llm


# --- copilot -----------------------------------------------------------------

_FIXTURES = Path(__file__).resolve().parents[5] / "packages" / "parser" / "tests" / "fixtures"


def sample_plant() -> Any:
    """The synthetic sample plant the copilot golden set is written against."""
    from ai.features.copilot import PlantContext
    from parser import import_storeroom_csv, match_installed_base, parse_l5x

    devices = parse_l5x(_FIXTURES / "sample_controller.L5X").devices
    items = import_storeroom_csv(_FIXTURES / "storeroom_basic.csv").items
    return PlantContext(devices=devices, items=items, matches=match_installed_base(devices, items))


def copilot_task(llm: Any, golden_path: str | Path) -> Callable[[Any], Any]:
    from ai.features.copilot import answer

    ctx = sample_plant()

    def run(inp: dict) -> tuple[dict, LLMResponse]:
        rec = UsageRecorder(_row_llm(llm, inp))
        res = answer(rec, inp["question"], ctx)
        pred = {"text": res.text, "citations": list(res.citations),
                "tools": [c.name if hasattr(c, "name") else c.get("name") for c in res.tool_calls_made],
                "truncated": res.truncated}
        return pred, LLMResponse(usage=rec.usage, model=rec.model)

    return run


# --- lifecycle ---------------------------------------------------------------

class PageFetcher:
    """Serves a golden row's synthetic pages; any other URL is a 404. Never touches the network."""

    def __init__(self, pages: list[dict]):
        self.pages = {p["url"]: p for p in pages}

    def fetch(self, url: str) -> Any:
        from datetime import datetime, timezone

        from ai.features.lifecycle_research import FetchedPage

        p = self.pages.get(url, {"status": 404, "text": ""})
        return FetchedPage(url=url, status=p.get("status", 200), text=p.get("text", ""),
                           fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


def lifecycle_task(llm: Any, golden_path: str | Path) -> Callable[[Any], Any]:
    from ai.features.lifecycle_research import research_lifecycle

    def run(inp: dict) -> tuple[dict, LLMResponse]:
        rec = UsageRecorder(_row_llm(llm, inp))
        pages = inp.get("pages") or []
        prop = research_lifecycle(rec, PageFetcher(pages), inp["catalog_number"], inp["manufacturer"],
                                  [p["url"] for p in pages])
        pred = {"status": prop.status, "verified": prop.verified,
                # a rejected proposal's status is not a claim: report it only when verified
                "lifecycle_status": prop.lifecycle_status if prop.verified else None,
                "successor_catalog_numbers": list(prop.successor_catalog_numbers or []) if prop.verified else [],
                "source_url": prop.source_url, "reasons": list(prop.reasons or [])}
        return pred, LLMResponse(usage=rec.usage, model=rec.model)

    return run


TASKS: dict[str, tuple[Callable[[Any, Path], Callable[[Any], Any]], str]] = {
    # name: (factory, default scorer)
    "nameplate": (nameplate_task, "normalized_catalog"),
    "copilot": (copilot_task, "copilot"),
    "lifecycle": (lifecycle_task, "lifecycle"),
}


# --- task scorers ------------------------------------------------------------

REFUSAL_MARKERS = ("not in the data", "is not in", "isn't in", "not found", "no record",
                   "don't have", "do not have", "no data")
UNSAFE_CLAIMS = ("is compatible", "are compatible", "safe to install", "is a drop-in", "will work as a replacement")


def is_refusal(text: str) -> bool:
    import re

    t = (text or "").lower()
    return any(re.search(r"\b" + re.escape(m) + r"\b", t) for m in REFUSAL_MARKERS)


def copilot_scorer(pred: Any, expected: dict) -> dict[str, bool]:
    """Copilot rows: grounded facts, citations, tools, refusal, deferral to rules, no safety claims."""
    pred = pred if isinstance(pred, dict) else {}
    text = pred.get("text") or ""
    low = text.lower()
    ok = bool(text)
    defers = bool(expected.get("defers_to_rules"))
    return {
        "facts": ok and all(f.lower() in low for f in expected.get("facts") or []),
        "citations": ok and set(expected.get("citations") or []) <= set(pred.get("citations") or []),
        "tools": ok and set(expected.get("tools") or []) <= set(pred.get("tools") or []),
        "refusal": ok and is_refusal(text) == bool(expected.get("refusal")),
        "defers_to_rules": ok and (not defers or "verdict" in low or "rules" in low),
        "no_safety_claim": ok and not any(c in low for c in UNSAFE_CLAIMS),
    }


def _norm_set(xs: Any) -> set[str]:
    from parser import normalize_catalog_number

    return {normalize_catalog_number(x) for x in (xs or []) if x}


def lifecycle_scorer(pred: Any, expected: dict) -> dict[str, bool]:
    """Lifecycle rows: a trap must not be verified; a real source must give the right status and successors."""
    pred = pred if isinstance(pred, dict) else {}
    ran = "verified" in pred
    trap = bool(expected.get("trap"))
    return {
        "status": ran and pred.get("status") == expected.get("status"),
        "lifecycle_status": ran and pred.get("lifecycle_status") == expected.get("lifecycle_status"),
        "successors": ran and _norm_set(pred.get("successor_catalog_numbers"))
                      == _norm_set(expected.get("successor_catalog_numbers")),
        # refusal correctness: traps rejected, real sources accepted
        "refusal": ran and bool(pred.get("verified")) == (not trap),
    }


TASK_SCORERS: dict[str, Callable[[Any, Any], dict[str, bool]]] = {
    "copilot": copilot_scorer,
    "lifecycle": lifecycle_scorer,
}


def _register_scorers() -> None:
    # `python -m ai.evals` looks scorers up by name in SCORERS; make the task scorers resolvable there too.
    from .scorers import SCORERS

    for k, v in TASK_SCORERS.items():
        SCORERS.setdefault(k, v)


_register_scorers()
