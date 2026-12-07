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


TASKS: dict[str, tuple[Callable[[Any, Path], Callable[[Any], Any]], str]] = {
    # name: (factory, default scorer)
    "nameplate": (nameplate_task, "normalized_catalog"),
}
