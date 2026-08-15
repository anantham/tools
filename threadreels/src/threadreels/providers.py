"""Provider contracts that keep public reel tooling independent of private pipelines."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    aspect: str = "portrait"
    reference: Path | None = None


class ImageProvider(Protocol):
    def generate(self, request: ImageRequest, output: Path) -> Path: ...


class BrowserLLMClient:
    """Small adapter for the public browser-llm ``POST /image`` contract."""

    def __init__(self, base_url: str = "http://127.0.0.1:8777", timeout: float = 900):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def generate(self, request: ImageRequest, output: Path) -> Path:
        prompt = request.prompt.strip()
        if not prompt:
            raise ProviderError("prompt cannot be empty")
        if request.aspect not in {"portrait", "square", "landscape"}:
            raise ProviderError(f"unsupported aspect: {request.aspect}")
        payload: dict[str, object] = {
            "prompt": prompt,
            "aspect": request.aspect,
            "attempts": 3,
        }
        if request.reference is not None:
            payload["ref"] = str(request.reference.resolve())
        req = Request(
            f"{self.base_url}/image",
            data=json.dumps(payload).encode("utf-8"),
            headers={"content-type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout) as response:
                body = response.read()
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise ProviderError(f"browser-llm returned HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError) as exc:
            raise ProviderError(f"browser-llm request failed: {exc}") from exc
        if not body:
            raise ProviderError("browser-llm returned an empty image")

        destination = Path(output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".part")
        temporary.write_bytes(body)
        temporary.replace(destination)
        return destination
