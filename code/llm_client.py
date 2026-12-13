"""Pluggable LLM/VLM client (stdlib only).

Backends, selected by ``LLM_BACKEND`` (default ``auto``):
- ``http``: OpenAI-compatible chat completions (Groq, OpenAI, OpenRouter, local
  Ollama/vLLM...). Decoupled text/vision configuration:
    * Text LLM: ``LLM_BASE_URL`` (default ``https://api.groq.com/openai/v1``),
      ``LLM_API_KEY`` (fallback: ``GROQ_API_KEY`` -> ``OPENAI_API_KEY``),
      ``LLM_MODEL`` (default ``openai/gpt-oss-120b``), ``LLM_FALLBACK_MODELS``.
    * Vision VLM: ``VLM_BASE_URL`` (fallback: ``LLM_BASE_URL``),
      ``VLM_API_KEY`` (fallback: ``LLM_API_KEY`` -> ``GROQ_API_KEY`` -> ``OPENAI_API_KEY``),
      ``VLM_MODEL`` (default ``qwen/qwen3.8-27b``), ``VLM_FALLBACK_MODELS``.
- ``opencode-cli``: shells out to ``opencode run --format json``.
- ``codex-cli``: shells out to ``codex exec --json`` with native ``-i``
  image attachments and ``CODEX_REASONING_EFFORT``.
- ``antigravity-cli``: shells out to ``agy --print`` with JSON output
  (default ``gemini-4-hydrogen-low``, ``AGY_EFFORT`` optional).

``auto`` order: http when an API key/base URL is configured, else
opencode-cli, else codex-cli, else a local Ollama server.
No credentials are ever logged; usage and latency are returned per call.
"""

from __future__ import annotations

import base64
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class LLMError(RuntimeError):
    """Backend failure (network, provider error, CLI error event)."""


class LLMParseError(LLMError):
    """Model replied but no JSON object could be extracted."""


@dataclass
class LLMResult:
    text: str
    model: str
    backend: str
    usage: dict[str, Any] = field(default_factory=dict)
    latency_s: float = 0.0


def _extract_json(text: str) -> Any:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start >= 0 and end > start:
            return json.loads(stripped[start : end + 1])
        raise


def _parse_duration_seconds(raw: str | None) -> float | None:
    """Parse HTTP Retry-After / reset duration headers ('12', '450ms', '1m30s')."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    matches = re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", text.lower())
    if not matches:
        return None
    scale = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    total = 0.0
    for val, unit in matches:
        total += float(val) * scale[unit]
    return total


def _parse_retry_delay(headers: Any, detail: str = "") -> float | None:
    if headers is None:
        return None
    candidates: list[float] = []
    for key in ("Retry-After", "retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        val = headers.get(key) if hasattr(headers, "get") else None
        parsed = _parse_duration_seconds(val)
        if parsed is not None:
            candidates.append(parsed)
    return max(candidates) if candidates else None


def _is_daily_quota_error(detail: str) -> bool:
    low = (detail or "").lower()
    return any(
        tok in low
        for tok in ("tokens per day", "requests per day", "tpd", "rpd", "daily limit", "quota")
    )


def _has_image_parts(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in {"image_path", "image_url"}:
                    return True
    return False


def _split_models(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [m.strip() for m in str(raw).split(",") if m.strip()]


class LLMClient:
    def __init__(
        self,
        backend: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_s: float | None = None,
        opencode_bin: str | None = None,
        vlm_base_url: str | None = None,
        vlm_api_key: str | None = None,
        vlm_model: str | None = None,
    ) -> None:
        env = os.environ
        self.backend = (backend or env.get("LLM_BACKEND") or "auto").lower()
        self.timeout_s = float(timeout_s or env.get("LLM_TIMEOUT_S") or 300)
        self.opencode_bin = opencode_bin or shutil.which("opencode") or "opencode"
        self.base_url = (
            base_url or env.get("LLM_BASE_URL") or env.get("OPENAI_BASE_URL") or ""
        ).rstrip("/")
        self.api_key = (
            api_key
            or env.get("LLM_API_KEY")
            or env.get("GROQ_API_KEY")
            or env.get("OPENAI_API_KEY")
            or ""
        )
        self.model = model or env.get("LLM_MODEL") or ""
        self.llm_fallback_models = _split_models(env.get("LLM_FALLBACK_MODELS"))

        self.vlm_base_url = (vlm_base_url or env.get("VLM_BASE_URL") or "").rstrip("/")
        self.vlm_api_key = (
            vlm_api_key
            or env.get("VLM_API_KEY")
            or self.api_key
            or ""
        )
        self.vlm_model = vlm_model or env.get("VLM_MODEL") or ""
        self.vlm_fallback_models = _split_models(env.get("VLM_FALLBACK_MODELS"))

        if self.backend == "auto":
            if (
                self.api_key
                or self.base_url
                or self.vlm_base_url
                or env.get("VLM_API_KEY")
            ):
                self.backend = "http"
            elif shutil.which(self.opencode_bin):
                self.backend = "opencode-cli"
            elif shutil.which("codex"):
                self.backend = "codex-cli"
            elif self._ollama_reachable():
                self.backend = "http"
                self.base_url = "http://localhost:11434/v1"
            else:
                raise LLMError(
                    "No LLM backend configured: set LLM_API_KEY/GROQ_API_KEY/LLM_BASE_URL/LLM_MODEL "
                    "(http), install opencode (opencode-cli), or run ollama locally."
                )
        if self.backend == "http":
            if not self.base_url:
                self.base_url = "https://api.groq.com/openai/v1"
            if not self.vlm_base_url:
                self.vlm_base_url = self.base_url
            is_local_llm = "localhost" in self.base_url or "127.0.0.1" in self.base_url
            is_local_vlm = "localhost" in self.vlm_base_url or "127.0.0.1" in self.vlm_base_url
            if not self.model:
                self.model = "gemma4:e4b" if is_local_llm else "openai/gpt-oss-120b"
            if not self.vlm_model and not is_local_vlm:
                self.vlm_model = "qwen/qwen3.8-27b"
        elif self.backend == "opencode-cli":
            if not self.model:
                self.model = "opencode/muse-ember-1.1-free"
        elif self.backend == "antigravity-cli" and not self.model:
            self.model = env.get("ANTIGRAVITY_MODEL") or "gemini-4-hydrogen-low"

    def _ollama_reachable(self) -> bool:
        try:
            with urllib.request.urlopen("http://localhost:11434/v1/models", timeout=2) as resp:
                return resp.status == 200
        except Exception:
            return False

    def model_for(self, vision: bool = False) -> str:
        if vision and self.vlm_model:
            return self.vlm_model
        return self.model

    # -- public -------------------------------------------------------------
    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        vision: bool | None = None,
    ) -> LLMResult:
        is_vision = _has_image_parts(messages) if vision is None else bool(vision)
        if not is_vision and model and self.vlm_model and model == self.vlm_model:
            is_vision = True
        chosen = model or self.model_for(is_vision)
        if self.backend == "http":
            return self._chat_http(messages, chosen, json_mode, max_tokens, vision=is_vision)
        if self.backend == "codex-cli":
            return self._chat_codex_cli(messages, chosen, max_tokens)
        if self.backend == "antigravity-cli":
            return self._chat_antigravity_cli(messages, chosen, max_tokens)
        return self._chat_opencode_cli(messages, chosen, max_tokens)

    def chat_json(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        vision: bool | None = None,
    ) -> tuple[Any, LLMResult]:
        result = self.chat(messages, model=model, json_mode=True, max_tokens=max_tokens, vision=vision)
        try:
            return _extract_json(result.text), result
        except Exception as exc:
            raise LLMParseError(
                f"could not parse JSON from {self.backend}/{result.model} reply: {exc}; "
                f"reply starts: {result.text[:300]!r}"
            ) from exc

    # -- http backend ---------------------------------------------------------
    def _normalize_http_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert internal image_path parts to OpenAI image_url data URIs."""
        import base64 as _b64

        normalized: list[dict[str, Any]] = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                normalized.append(msg)
                continue
            parts: list[dict[str, Any]] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_path":
                    path = Path(str(part["path"]))
                    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
                    data = _b64.b64encode(path.read_bytes()).decode("ascii")
                    parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
                else:
                    parts.append(part)
            normalized.append({**msg, "content": parts})
        return normalized

    def _http_post(
        self,
        endpoint_url: str,
        api_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{endpoint_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _chat_http(
        self,
        messages: list[dict[str, Any]],
        model: str,
        json_mode: bool,
        max_tokens: int | None,
        *,
        vision: bool = False,
    ) -> LLMResult:
        endpoint_url = (self.vlm_base_url or self.base_url) if vision else self.base_url
        api_key = (self.vlm_api_key or self.api_key) if vision else self.api_key
        fallbacks = self.vlm_fallback_models if vision else self.llm_fallback_models
        candidates: list[str] = []
        for m in [model, *fallbacks]:
            if m and m not in candidates:
                candidates.append(m)

        norm_messages = self._normalize_http_messages(messages)
        last_error: str = "no candidate models configured"

        for candidate in candidates:
            use_json_format = bool(json_mode)
            for attempt in range(4):  # initial attempt + up to 3 retries
                payload: dict[str, Any] = {"model": candidate, "messages": norm_messages}
                if use_json_format:
                    payload["response_format"] = {"type": "json_object"}
                if max_tokens:
                    payload["max_tokens"] = max_tokens
                start = time.time()
                try:
                    body = self._http_post(endpoint_url, api_key, payload)
                    latency = time.time() - start
                except urllib.error.HTTPError as exc:
                    try:
                        detail = exc.read().decode("utf-8", "replace")[:500] if exc.fp else ""
                        delay = _parse_retry_delay(getattr(exc, "headers", None), detail)
                    finally:
                        exc.close()
                    last_error = f"http LLM {exc.code} ({candidate}): {detail}"
                    if exc.code == 400 and use_json_format and (
                        "response_format" in detail.lower()
                        or "json_object" in detail.lower()
                        or "structured" in detail.lower()
                    ):
                        # Retry immediately once without response_format if provider rejects it.
                        use_json_format = False
                        continue
                    if exc.code == 429:
                        if _is_daily_quota_error(detail):
                            break  # immediately fail over to next fallback model
                        if delay is not None and delay > 65.0:
                            break  # long reset: fail over instead of stalling
                        if attempt < 3:
                            wait_s = (delay if delay is not None else min(30.0, 2.0 * (attempt + 1)))
                            time.sleep(min(65.0, wait_s) + random.uniform(0.1, 0.5))
                            continue
                        break  # retries exhausted: fail over
                    if 500 <= exc.code < 600:
                        if attempt < 3:
                            time.sleep(min(15.0, 1.5 * (attempt + 1)) + random.uniform(0.1, 0.4))
                            continue
                        break
                    raise LLMError(last_error) from exc
                except (urllib.error.URLError, TimeoutError) as exc:
                    last_error = f"http LLM unreachable ({endpoint_url}, {candidate}): {exc}"
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    break

                try:
                    text = body["choices"][0]["message"]["content"] or ""
                except (KeyError, IndexError, TypeError) as exc:
                    raise LLMError(f"unexpected http LLM response shape: {str(body)[:300]}") from exc
                usage_raw = body.get("usage") or {}
                usage = {
                    "input_tokens": usage_raw.get("prompt_tokens"),
                    "output_tokens": usage_raw.get("completion_tokens"),
                    "total_tokens": usage_raw.get("total_tokens"),
                }
                return LLMResult(text=text, model=candidate, backend="http", usage=usage, latency_s=latency)

        raise LLMError(last_error)

    # -- opencode-cli backend ---------------------------------------------------
    def _chat_opencode_cli(self, messages, model, max_tokens) -> LLMResult:
        prompt_parts: list[str] = []
        files: list[Path] = []
        tmpdir = tempfile.TemporaryDirectory(prefix="llmcli-")
        try:
            for msg in messages:
                role = str(msg.get("role", "user")).upper()
                prompt_parts.append(f"[{role}]\n{self._flatten_content(msg.get('content'), files, Path(tmpdir.name))}")
            prompt = "\n\n".join(prompt_parts)
            cmd = [self.opencode_bin, "run", "--model", model, "--format", "json", "--archived"]
            for f in files:
                cmd += ["--file", str(f)]
            cmd.append(prompt)
            start = time.time()
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmpdir.name,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                )
            except subprocess.TimeoutExpired as exc:
                raise LLMError(f"opencode-cli timed out after {self.timeout_s}s") from exc
            latency = time.time() - start
            texts: list[str] = []
            usage = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost": 0.0}
            seen_tokens = False
            for line in proc.stdout.splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                etype = event.get("type")
                part = event.get("part") or {}
                if etype == "text" and isinstance(part.get("text"), str):
                    texts.append(part["text"])
                elif etype == "step_finish":
                    tokens = part.get("tokens") or {}
                    if tokens:
                        seen_tokens = True
                        usage["input_tokens"] += int(tokens.get("input") or 0)
                        usage["output_tokens"] += int(tokens.get("output") or 0)
                        usage["reasoning_tokens"] += int(tokens.get("reasoning") or 0)
                    usage["cost"] += float(part.get("cost") or 0.0)
                elif etype == "error":
                    raise LLMError(f"opencode-cli error: {str(event.get('error'))[:500]}")
            if proc.returncode != 0 and not texts:
                raise LLMError(
                    f"opencode-cli exited {proc.returncode}: {(proc.stderr or '')[:500]}"
                )
            if not seen_tokens:
                usage = {"input_tokens": None, "output_tokens": None}
            else:
                usage["total_tokens"] = (usage["input_tokens"] or 0) + (usage["output_tokens"] or 0)
            return LLMResult(
                text="".join(texts), model=model, backend="opencode-cli",
                usage=usage, latency_s=latency,
            )
        finally:
            tmpdir.cleanup()

    # -- codex-cli backend ------------------------------------------------------
    def _chat_codex_cli(self, messages, model, max_tokens) -> LLMResult:
        codex_bin = shutil.which("codex") or "codex"
        files: list[Path] = []
        tmpdir = tempfile.TemporaryDirectory(prefix="codexcli-")
        try:
            prompt_parts: list[str] = []
            for msg in messages:
                role = str(msg.get("role", "user")).upper()
                prompt_parts.append(
                    f"[{role}]\n{self._flatten_content(msg.get('content'), files, Path(tmpdir.name))}"
                )
            prompt = "\n\n".join(prompt_parts)
            cmd = [codex_bin, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json"]
            effort = os.environ.get("CODEX_REASONING_EFFORT")
            if effort:
                cmd += ["-c", f'model_reasoning_effort="{effort}"']
            if model:
                cmd += ["-m", model]
            for f in files:
                cmd += ["-i", str(f)]
            cmd.append("-")  # prompt via stdin (codex exec reads it when piped)
            start = time.time()
            try:
                proc = subprocess.run(
                    cmd, cwd=tmpdir.name, capture_output=True, text=True,
                    timeout=self.timeout_s, input=prompt,
                )
            except subprocess.TimeoutExpired as exc:
                raise LLMError(f"codex-cli timed out after {self.timeout_s}s") from exc
            latency = time.time() - start
            texts: list[str] = []
            usage: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
            errors: list[str] = []
            for line in proc.stdout.splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict) and "error" in event and "type" not in event:
                    errors.append(str(event["error"])[:500])
                    continue
                item = event.get("item") or {}
                if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    texts.append(item["text"])
                elif event.get("type") == "turn.completed":
                    raw = event.get("usage") or {}
                    usage = {
                        "input_tokens": raw.get("input_tokens"),
                        "output_tokens": raw.get("output_tokens"),
                        "reasoning_tokens": raw.get("reasoning_output_tokens"),
                        "cached_input_tokens": raw.get("cached_input_tokens"),
                        "total_tokens": (
                            (raw.get("input_tokens") or 0) + (raw.get("output_tokens") or 0)
                        ),
                    }
                elif item.get("type") == "error" and item.get("message"):
                    errors.append(str(item["message"])[:300])
            if not texts:
                detail = "; ".join(errors) or (proc.stderr or "")[:500]
                raise LLMError(f"codex-cli failed (exit {proc.returncode}): {detail}")
            return LLMResult(
                text="".join(texts),
                model=model or "codex-config-default",
                backend="codex-cli",
                usage=usage,
                latency_s=latency,
            )
        finally:
            tmpdir.cleanup()

    # -- antigravity-cli backend --------------------------------------------------
    def _chat_antigravity_cli(self, messages, model, max_tokens) -> LLMResult:
        agy_bin = os.environ.get("ANTIGRAVITY_BIN") or shutil.which("agy") or "agy"
        tmpdir = tempfile.TemporaryDirectory(prefix="agy-")
        try:
            workdir = Path(tmpdir.name)
            prompt_parts: list[str] = []
            image_names: list[str] = []
            for msg in messages:
                role = str(msg.get("role", "user")).upper()
                prompt_parts.append(f"[{role}]\n{self._flatten_content(msg.get('content'), [], workdir)}")
            # Copy any referenced images into the temp workspace by name.
            for msg in messages:
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "image_path":
                        src = Path(str(part["path"]))
                        if src.exists():
                            dest = workdir / f"image_{len(image_names)}{src.suffix or '.jpg'}"
                            dest.write_bytes(src.read_bytes())
                            image_names.append(dest.name)
                    elif part.get("type") == "image_url":
                        url = str((part.get("image_url") or {}).get("url", ""))
                        if url.startswith("data:"):
                            header, _, data = url.partition(",")
                            suffix = ".jpg" if "jpeg" in header or "jpg" in header else ".png"
                            dest = workdir / f"image_{len(image_names)}{suffix}"
                            dest.write_bytes(base64.b64decode(data))
                            image_names.append(dest.name)
            prompt = "\n\n".join(prompt_parts)
            if image_names:
                prompt += (
                    "\n\nAttached image files in this directory (view them): "
                    + ", ".join(image_names)
                )
            prompt += "\n\nDo not use shell commands. If you view files, only view the attached images."
            cmd = [
                agy_bin,
                "--model", model,
                f"--print={prompt}",
                "--output-format", "json",
                "--dangerously-skip-permissions",
                f"--print-timeout={int(self.timeout_s)}s",
            ]
            effort = os.environ.get("AGY_EFFORT")
            if effort:
                cmd += ["--effort", effort]
            start = time.time()
            try:
                proc = subprocess.run(
                    cmd, cwd=str(workdir), capture_output=True, text=True,
                    timeout=self.timeout_s + 30,
                )
            except subprocess.TimeoutExpired as exc:
                raise LLMError(f"antigravity-cli timed out after {self.timeout_s}s") from exc
            latency = time.time() - start
            envelope = None
            stdout = (proc.stdout or "").strip()
            try:
                envelope = json.loads(stdout)
            except json.JSONDecodeError:
                start_i, end_i = stdout.find("{"), stdout.rfind("}")
                if start_i >= 0 and end_i > start_i:
                    try:
                        envelope = json.loads(stdout[start_i : end_i + 1])
                    except json.JSONDecodeError:
                        envelope = None
            if not isinstance(envelope, dict) or envelope.get("status") == "ERROR":
                detail = ""
                if isinstance(envelope, dict):
                    detail = str(envelope.get("error") or "")[:500]
                raise LLMError(
                    f"antigravity-cli failed (exit {proc.returncode}): {detail or (proc.stderr or stdout)[:500]}"
                )
            usage_raw = envelope.get("usage") or {}
            usage = {
                "input_tokens": usage_raw.get("input_tokens"),
                "output_tokens": usage_raw.get("output_tokens"),
                "reasoning_tokens": usage_raw.get("thinking_tokens"),
                "cache_read_tokens": usage_raw.get("cache_read_tokens"),
                "total_tokens": usage_raw.get("total_tokens"),
            }
            return LLMResult(
                text=str(envelope.get("response") or ""),
                model=model,
                backend="antigravity-cli",
                usage=usage,
                latency_s=latency,
            )
        finally:
            tmpdir.cleanup()

    def _flatten_content(self, content: Any, files: list[Path], tmpdir: Path) -> str:
        if isinstance(content, str):
            return content
        parts: list[str] = []
        if isinstance(content, list):
            for idx, part in enumerate(content):
                if not isinstance(part, dict):
                    parts.append(str(part))
                elif part.get("type") == "text":
                    parts.append(str(part.get("text", "")))
                elif part.get("type") == "image_path":
                    files.append(Path(str(part["path"])))
                    parts.append(f"[attached image file: {Path(str(part['path'])).name}]")
                elif part.get("type") == "image_url":
                    url = str((part.get("image_url") or {}).get("url", ""))
                    if url.startswith("data:"):
                        header, _, data = url.partition(",")
                        suffix = ".jpg" if "jpeg" in header or "jpg" in header else ".png"
                        path = tmpdir / f"image_{len(files)}{suffix}"
                        path.write_bytes(base64.b64decode(data))
                        files.append(path)
                    parts.append("[attached image]")
                else:
                    parts.append(str(part))
        return "\n".join(parts)
