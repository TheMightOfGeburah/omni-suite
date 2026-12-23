"""Universal Dynamic Model Discovery, Weight Scanner & Adaptive Routing Engine (``omni_suite.models``).

Pure Python >=3.10 standard library engine with ZERO fixed model whitelists.
Dynamically discovers and adaptively routes across ANY, EVERY, and ALL models:
1. CLI Subscriptions & Catalogs (Codex ``model/list`` + cached catalogs, Antigravity ``agy models``,
   Claude Code, Gemini CLI, OpenCode, Ollama CLI).
2. Live Local & Gateway HTTP Model Servers (OmniRoute, Codex Router, Ollama, LM Studio,
   llama.cpp, vLLM, LocalAI, ComfyUI, and any user-configured OpenAI/Anthropic/Gemini endpoint).
3. Local Weight Files & Model Caches on Disk (``.gguf``, ``.safetensors``, ``.onnx``, ``.pt``,
   ``.pth``, ``.bin``, ``.ckpt``, ``.mlmodel``, ``.mlx``, HuggingFace Hub cache, Ollama manifests,
   LM Studio models, and any custom weight directories).
4. Zero-Hardcode Adaptive Lineage/Capability Scorer: dynamically parses semantic version tuples,
   model families & variants (Sol, Astra, Terra, Luna, Carbon, Hydrogen, Neon, Argon, Flash, Pro,
   Opus, Sonnet, Haiku, Grok, Kimi, DeepSeek, GLM, Qwen, Llama, Mistral, etc.), full reasoning
   effort ladders (including ``persistent``, ``ultra``, ``max``, ``xhigh``, ``high``, ``medium``,
   ``low``, ``minimal``, ``none``), and task capabilities (``coding``, ``reasoning``, ``vision``,
   ``computer_use``, ``fast``, ``free``, ``local_weights``, ``long_context``).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, get_omni_home, interchange

WEIGHT_EXTENSIONS: Tuple[str, ...] = (
    ".gguf",
    ".safetensors",
    ".onnx",
    ".pt",
    ".pth",
    ".bin",
    ".ckpt",
    ".mlmodel",
    ".mlx",
)

ALL_EFFORTS: Tuple[str, ...] = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
    "persistent",
)

EFFORT_RANK: Dict[str, int] = {name: idx for idx, name in enumerate(ALL_EFFORTS)}

DEFAULT_LOCAL_SERVERS: Tuple[Dict[str, str], ...] = (
    {"name": "omniroute", "url": "http://127.0.0.1:20128/v1/models", "kind": "openai"},
    {"name": "codexless", "url": "http://127.0.0.1:8766/api/v1/health", "kind": "codexless"},
    {"name": "codex-router", "url": "http://127.0.0.1:4202/v1/models", "kind": "openai"},
    {"name": "ollama", "url": "http://127.0.0.1:11434/api/tags", "kind": "ollama"},
    {"name": "lmstudio", "url": "http://127.0.0.1:1234/v1/models", "kind": "openai"},
    {"name": "llamacpp", "url": "http://127.0.0.1:8080/v1/models", "kind": "openai"},
    {"name": "vllm", "url": "http://127.0.0.1:8000/v1/models", "kind": "openai"},
    {"name": "comfyui", "url": "http://127.0.0.1:8188/object_info/CheckpointLoaderSimple", "kind": "comfyui"},
)

API_KEY_PROVIDERS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("openai", ("OPENAI_API_KEY",)),
    ("gemini", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    ("anthropic", ("ANTHROPIC_API_KEY",)),
    ("openrouter", ("OPENROUTER_API_KEY",)),
    ("opencode", ("OPENCODE_API_KEY", "ZEN_API_KEY")),
    ("deepseek", ("DEEPSEEK_API_KEY",)),
    ("groq", ("GROQ_API_KEY",)),
    ("xai", ("XAI_API_KEY",)),
    ("omniroute", ("OMNIROUTE_API_KEY", "OMNI_ROUTER_API_KEY", "ROUTER_API_KEY")),
)

_VERSION_RE = re.compile(r"(?:^|[^0-9])(\d+(?:\.\d+){0,2})(?:[^0-9]|$)")
_EFFORT_SUFFIX_RE = re.compile(r"-(none|minimal|low|medium|high|xhigh|max|ultra|persistent)$", re.IGNORECASE)

_KNOWN_FAMILIES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("gpt", ("gpt-", "o1", "o3", "o4", "codex")),
    ("gemini", ("gemini",)),
    ("claude", ("claude", "opus", "sonnet", "haiku")),
    ("grok", ("grok",)),
    ("kimi", ("kimi", "moonshot")),
    ("deepseek", ("deepseek",)),
    ("glm", ("glm",)),
    ("qwen", ("qwen", "qwq")),
    ("llama", ("llama",)),
    ("mistral", ("mistral", "mixtral", "devstral", "codestral")),
    ("mimo", ("mimo",)),
    ("nemotron", ("nemotron",)),
    ("gemma", ("gemma",)),
    ("phi", ("phi-", "phi3", "phi4")),
)

_VARIANT_ARCHETYPES: Dict[str, Tuple[str, ...]] = {
    "frontier": ("astra", "neon", "opus", "ultra", "max", "pro", "reasoning", "r1", "v4-pro"),
    "balanced": ("sol", "hydrogen", "sonnet", "argon", "codex", "coder", "code", "chat"),
    "vision_cua": ("terra", "vision", "vl", "multimodal", "omni", "computer"),
    "fast": ("luna", "carbon", "flash", "mini", "nano", "haiku", "lite", "lightning", "fast", "turbo", "small", "instant"),
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_model_metadata(
    model_id: str,
    *,
    provider: str = "unknown",
    source_kind: str = "unknown",
    source: str = "",
    description: str = "",
    efforts: Optional[Sequence[str]] = None,
    available: bool = True,
    endpoint: str = "",
    file_path: str = "",
    size_bytes: int = 0,
) -> Dict[str, Any]:
    """Dynamically infer family, version tuple, variant, efforts, and capabilities from ANY model ID."""
    mid = str(model_id or "").strip()
    low = mid.lower()
    desc_low = str(description or "").lower()
    combined = f"{low} {desc_low}"

    # Extract trailing effort suffix if embedded in model ID (e.g. gemini-4-neon-xhigh)
    embedded_effort: Optional[str] = None
    m_eff = _EFFORT_SUFFIX_RE.search(low)
    if m_eff:
        embedded_effort = m_eff.group(1).lower()

    # Family detection (falls back cleanly to prefix before first '/' or '-')
    family = ""
    for fam, needles in _KNOWN_FAMILIES:
        if any(n in low for n in needles):
            family = fam
            break
    if not family:
        tail = low.split("/")[-1]
        family = re.split(r"[-_:.]", tail)[0] or "custom"

    # Semantic version tuple (highest version number found in model ID)
    version_tuple: Tuple[int, ...] = (0,)
    best_ver: Tuple[int, ...] = (0,)
    # Strip date stamps like 20250514 before scanning version numbers
    ver_scan = re.sub(r"20\d{6}", " ", low)
    for m in _VERSION_RE.finditer(ver_scan):
        parts = tuple(int(p) for p in m.group(1).split("."))
        if parts[0] > 99:
            continue
        if parts > best_ver:
            best_ver = parts
    version_tuple = best_ver

    # Variant tag detection (astra, sol, terra, luna, carbon, hydrogen, neon, flash, opus, etc.)
    variant = ""
    for group_tokens in _VARIANT_ARCHETYPES.values():
        for tok in group_tokens:
            if re.search(rf"(?:^|[-_/:\s]){re.escape(tok)}(?:$|[-_/:\s])", low):
                variant = tok
                break
        if variant:
            break

    # Effort ladder
    eff_list: List[str] = []
    if efforts:
        for e in efforts:
            es = str(e).strip().lower()
            if es and es not in eff_list:
                eff_list.append(es)
    elif embedded_effort:
        eff_list = [embedded_effort]

    # Capabilities inference
    caps: List[str] = []
    if any(k in combined for k in ("code", "coding", "codex", "sol", "astra", "sonnet", "opus", "devstral", "deepseek", "kimi")):
        caps.append("coding")
    if any(k in combined for k in ("astra", "neon", "hydrogen", "opus", "reasoning", "r1", "o3", "o4", "pro", "max", "ultra", "persistent")) or any(
        e in eff_list for e in ("xhigh", "max", "ultra", "persistent")
    ):
        caps.append("reasoning")
    if any(k in combined for k in ("terra", "vision", "visual", "multimodal", "vl", "image", "computer use", "computer-use")):
        caps.append("vision")
    if any(k in combined for k in ("terra", "computer use", "computer-use", "cua")):
        caps.append("computer_use")
    if any(k in combined for k in ("luna", "carbon", "flash", "mini", "nano", "haiku", "fast", "lightning", "lite", "instant", "affordable")):
        caps.append("fast")
    if ":free" in low or low.endswith("-free") or "free" in low.split("/"):
        caps.append("free")
    if "1m" in desc_low or "1000k" in desc_low or "long context" in desc_low or family == "gemini":
        caps.append("long_context")
    if source_kind == "local_weight_file":
        caps.append("local_weights")
        caps.append("local")
    elif source_kind == "local_server":
        caps.append("local")
    if not caps:
        caps.append("general")

    return {
        "id": mid,
        "provider": str(provider or "unknown"),
        "source_kind": str(source_kind or "unknown"),
        "source": str(source or provider or "unknown"),
        "family": family,
        "variant": variant,
        "version": list(version_tuple),
        "efforts": eff_list,
        "embedded_effort": embedded_effort,
        "capabilities": caps,
        "description": str(description or "")[:240],
        "available": bool(available),
        "endpoint": str(endpoint or ""),
        "file_path": str(file_path or ""),
        "size_bytes": int(size_bytes or 0),
    }


def _http_get_json_safe(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 1.5,
) -> Optional[Any]:
    if not str(url).startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(url, headers=headers or {"User-Agent": "OmniSuite-ModelDiscovery/2.2"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - scheme validated as http/https above
            if resp.status != 200:
                return None
            raw = resp.read(8 * 1024 * 1024)
            return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None


def _resolve_local_gateway_token(home: Path) -> str:
    for env_name in ("OMNIROUTE_API_KEY", "OMNI_ROUTER_API_KEY", "ROUTER_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    for rel in (
        Path(".omniroute") / ".env",
        Path(".omniroute") / "server.env",
        Path(".omniroute") / "active_master_key.token",
    ):
        p = home / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace").strip()
            if p.name.endswith(".token") and text:
                return text.splitlines()[0].strip()
            for line in text.splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, _, v = s.partition("=")
                if k.strip() in ("OMNIROUTE_API_KEY", "ROUTER_API_KEY", "OMNIROUTE_MASTER_KEY"):
                    v = v.strip().strip('"').strip("'")
                    if v:
                        return v
        except OSError:
            continue
    return ""


def discover_local_server_models(
    *,
    servers: Optional[Sequence[Dict[str, str]]] = None,
    home_dir: Optional[Union[str, Path]] = None,
    timeout: float = 1.5,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Probe local & custom HTTP model servers (OmniRoute, Ollama, LM Studio, llama.cpp, vLLM, ComfyUI)."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    targets = list(servers) if servers is not None else list(DEFAULT_LOCAL_SERVERS)
    omniroute_tok = _resolve_local_gateway_token(home)

    models: List[Dict[str, Any]] = []
    server_statuses: List[Dict[str, Any]] = []

    for srv in targets:
        name = str(srv.get("name") or "custom-server")
        url = str(srv.get("url") or "").strip()
        kind = str(srv.get("kind") or "openai").lower()
        if not url:
            continue
        headers = {"User-Agent": "OmniSuite-ModelDiscovery/2.2"}
        if name == "omniroute" and omniroute_tok:
            headers["Authorization"] = f"Bearer {omniroute_tok}"
        elif srv.get("api_key"):
            headers["Authorization"] = f"Bearer {srv['api_key']}"

        data = _http_get_json_safe(url, headers=headers, timeout=timeout)
        if data is None:
            server_statuses.append({"name": name, "url": url, "live": False, "count": 0})
            continue

        found_here = 0
        if kind == "codexless":
            models.append(
                parse_model_metadata(
                    "codexless/zero-token-bridge",
                    provider="codexless",
                    source_kind="local_server",
                    source=name,
                    description="Zero-token local file, Excel, browser, and IDE bridge (0 model tokens)",
                    endpoint=url,
                )
            )
            found_here += 1
        elif kind == "ollama" and isinstance(data, dict) and isinstance(data.get("models"), list):
            for row in data["models"]:
                if not isinstance(row, dict):
                    continue
                mid = str(row.get("name") or row.get("model") or "").strip()
                if not mid:
                    continue
                models.append(
                    parse_model_metadata(
                        mid,
                        provider="ollama",
                        source_kind="local_server",
                        source=name,
                        size_bytes=int(row.get("size") or 0),
                        endpoint=url,
                    )
                )
                found_here += 1
        elif kind == "comfyui" and isinstance(data, dict):
            _raw_ckpt = data.get("CheckpointLoaderSimple")
            ckpt_node: Dict[str, Any] = _raw_ckpt if isinstance(_raw_ckpt, dict) else {}
            req_inp = (ckpt_node.get("input") or {}).get("required") or {}
            ckpt_list = req_inp.get("ckpt_name")
            names = ckpt_list[0] if isinstance(ckpt_list, list) and ckpt_list and isinstance(ckpt_list[0], list) else []
            for mid in names:
                if isinstance(mid, str) and mid.strip():
                    models.append(
                        parse_model_metadata(
                            mid.strip(),
                            provider="comfyui",
                            source_kind="local_server",
                            source=name,
                            description="Local ComfyUI diffusion checkpoint",
                            endpoint=url,
                        )
                    )
                    found_here += 1
        elif isinstance(data, dict) and isinstance(data.get("data"), list):
            for row in data["data"]:
                if not isinstance(row, dict):
                    continue
                mid = str(row.get("id") or row.get("model") or "").strip()
                if not mid:
                    continue
                effs = row.get("reasoningLevels") or row.get("reasoning_levels") or []
                desc = str(row.get("description") or "")
                models.append(
                    parse_model_metadata(
                        mid,
                        provider=name,
                        source_kind="local_server",
                        source=name,
                        description=desc,
                        efforts=effs if isinstance(effs, list) else None,
                        endpoint=url,
                    )
                )
                found_here += 1

        server_statuses.append({"name": name, "url": url, "live": True, "count": found_here})

    return models, server_statuses


def discover_local_weight_files(
    *,
    home_dir: Optional[Union[str, Path]] = None,
    extra_dirs: Optional[Sequence[Union[str, Path]]] = None,
    max_files: int = 300,
) -> List[Dict[str, Any]]:
    """Discover local model weight files (.gguf, .safetensors, .onnx, .pt, HF cache, Ollama manifests)."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    roots: List[Tuple[str, Path]] = [
        ("huggingface_cache", home / ".cache" / "huggingface" / "hub"),
        ("lmstudio_cache", home / ".cache" / "lm-studio" / "models"),
        ("lmstudio_home", home / ".lmstudio" / "models"),
        ("ollama_manifests", home / ".ollama" / "models" / "manifests"),
        ("gpt4all", home / "AppData" / "Local" / "nomic.ai" / "GPT4All"),
        ("local_models", home / ".local" / "share" / "models"),
    ]
    for idx, d in enumerate(extra_dirs or ()):
        if str(d).strip():
            roots.append((f"custom_weights_{idx}", Path(d).expanduser()))

    found: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    for label, root in roots:
        if not root.exists() or not root.is_dir():
            continue

        # 1. HuggingFace hub repos (models--org--repo)
        if label == "huggingface_cache":
            try:
                for child in sorted(root.iterdir()):
                    if child.is_dir() and child.name.startswith("models--"):
                        repo_id = child.name[len("models--") :].replace("--", "/")
                        if repo_id not in seen_ids:
                            seen_ids.add(repo_id)
                            found.append(
                                parse_model_metadata(
                                    repo_id,
                                    provider="huggingface-local",
                                    source_kind="local_weight_file",
                                    source=label,
                                    description="Cached local HuggingFace model repository",
                                    file_path=child.name,
                                )
                            )
                            if len(found) >= max_files:
                                return found
            except OSError:
                pass
            continue

        # 2. Ollama local manifests (stream without materializing entire tree)
        if label == "ollama_manifests":
            try:
                for mf in root.rglob("*"):
                    if not mf.is_file():
                        continue
                    rel_parts = mf.relative_to(root).parts
                    if len(rel_parts) >= 2:
                        mid = f"{rel_parts[-2]}:{rel_parts[-1]}"
                        if mid not in seen_ids:
                            seen_ids.add(mid)
                            found.append(
                                parse_model_metadata(
                                    mid,
                                    provider="ollama-local",
                                    source_kind="local_weight_file",
                                    source=label,
                                    description="Local Ollama manifest model",
                                    file_path="/".join(rel_parts),
                                )
                            )
                            if len(found) >= max_files:
                                return found
            except OSError:
                pass
            continue

        # 3. Direct weight files (.gguf, .safetensors, .onnx, .pt, .pth, .bin, .ckpt, .mlx) — streamed
        try:
            for item in root.rglob("*"):
                if not item.is_file():
                    continue
                if item.suffix.lower() not in WEIGHT_EXTENSIONS:
                    continue
                try:
                    sz = int(item.stat().st_size)
                except OSError:
                    sz = 0
                mid = item.stem
                key = f"{label}:{item.name}"
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                found.append(
                    parse_model_metadata(
                        mid,
                        provider=f"weights:{item.suffix.lower().lstrip('.')}",
                        source_kind="local_weight_file",
                        source=label,
                        description=f"Local {item.suffix.lower()} weight file ({sz:,} bytes)",
                        file_path=item.name,
                        size_bytes=sz,
                    )
                )
                if len(found) >= max_files:
                    return found
        except OSError:
            pass

    return found


def discover_cli_and_cached_models(
    *,
    home_dir: Optional[Union[str, Path]] = None,
    cache_files: Optional[Sequence[Union[str, Path]]] = None,
    probe_live_clis: bool = False,
    timeout: float = 12.0,
) -> List[Dict[str, Any]]:
    """Discover models from cached/live CLI catalogs (Codex, Antigravity, Codex Router, Ollama CLI)."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    found: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str]] = set()

    def _add(entry: Dict[str, Any]) -> None:
        k = (entry["provider"], entry["id"])
        if entry["id"] and k not in seen:
            seen.add(k)
            found.append(entry)

    # 1. Inspect standard local cache files if present
    candidates: List[Tuple[str, Path]] = []
    if cache_files:
        for cf in cache_files:
            candidates.append(("custom_cache", Path(cf).expanduser()))
    else:
        candidates.extend(
            [
                ("codex", home / "Documents" / "Codex" / "2026-09-05" / "i" / "work" / "omni-collaboration" / "codex-models.json"),
                ("google", home / "Documents" / "Codex" / "2026-09-05" / "i" / "work" / "omni-collaboration" / "google-models.json"),
                ("codex-router", home / ".codex" / "codex-router" / "merged-models.json"),
                ("codex-router", home / ".codex" / "codex-router" / "user-models.json"),
                ("omni-registry", home / "Documents" / "OmniOrchestrator" / "config" / "discovered_models_registry.json"),
            ]
        )

    for prov_hint, path in candidates:
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        except Exception:
            continue
        if not isinstance(doc, dict):
            continue

        rows = doc.get("models")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, str) and row.strip():
                    _add(
                        parse_model_metadata(
                            row.strip(),
                            provider=prov_hint,
                            source_kind="cli_subscription",
                            source=path.name,
                        )
                    )
                elif isinstance(row, dict):
                    mid = str(row.get("model") or row.get("upstreamModel") or row.get("slug") or row.get("id") or "").strip()
                    if not mid:
                        continue
                    effs = row.get("efforts") or row.get("reasoningLevels") or row.get("supportedReasoningEfforts") or []
                    if effs and isinstance(effs[0], dict):
                        effs = [str(x.get("reasoningEffort") or "") for x in effs]
                    _add(
                        parse_model_metadata(
                            mid,
                            provider=str(row.get("provider") or prov_hint),
                            source_kind="cli_subscription",
                            source=path.name,
                            description=str(row.get("description") or ""),
                            efforts=effs if isinstance(effs, list) else None,
                        )
                    )

        # OmniOrchestrator discovered_models_registry.json layout
        for mid in doc.get("antigravity_cli_models") or []:
            if isinstance(mid, str) and mid.strip():
                _add(
                    parse_model_metadata(
                        mid.strip(),
                        provider="google",
                        source_kind="cli_subscription",
                        source=path.name,
                    )
                )

    # 2. Optional live CLI probes (agy models, ollama list)
    if probe_live_clis:
        agy_bin = shutil.which("agy")
        if agy_bin:
            try:
                proc = subprocess.run(
                    [agy_bin, "models"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
                )
                if proc.returncode == 0 and proc.stdout:
                    for line in proc.stdout.splitlines():
                        parts = re.split(r"\t+|\s{2,}", line.strip(), maxsplit=1)
                        if not parts:
                            continue
                        mid = parts[0].strip()
                        if (
                            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/+-]*", mid)
                            and mid.lower() not in ("id", "model", "model_id", "name")
                            and ("-" in mid or "/" in mid)
                        ):
                            disp = parts[1].strip() if len(parts) > 1 else ""
                            _add(
                                parse_model_metadata(
                                    mid,
                                    provider="google",
                                    source_kind="cli_subscription",
                                    source="agy_cli_live",
                                    description=disp,
                                )
                            )
            except Exception:
                pass

        ollama_bin = shutil.which("ollama")
        if ollama_bin:
            try:
                proc = subprocess.run(
                    [ollama_bin, "list"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=min(timeout, 6.0),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
                )
                if proc.returncode == 0 and proc.stdout:
                    for idx, line in enumerate(proc.stdout.splitlines()):
                        if idx == 0 and "NAME" in line.upper():
                            continue
                        toks = line.split()
                        if toks:
                            _add(
                                parse_model_metadata(
                                    toks[0],
                                    provider="ollama",
                                    source_kind="local_server",
                                    source="ollama_cli_live",
                                )
                            )
            except Exception:
                pass

    return found


def discover_all_models(
    *,
    home_dir: Optional[Union[str, Path]] = None,
    include_cli: bool = True,
    include_local_servers: bool = True,
    include_weights: bool = True,
    probe_live_clis: bool = False,
    extra_weight_dirs: Optional[Sequence[Union[str, Path]]] = None,
    custom_servers: Optional[Sequence[Dict[str, str]]] = None,
    cache_files: Optional[Sequence[Union[str, Path]]] = None,
    server_timeout: float = 1.5,
) -> Dict[str, Any]:
    """Run unified discovery across CLI subscriptions, local/gateway servers, and local weight files."""
    all_models: List[Dict[str, Any]] = []
    server_statuses: List[Dict[str, Any]] = []

    if include_cli:
        all_models.extend(
            discover_cli_and_cached_models(
                home_dir=home_dir,
                cache_files=cache_files,
                probe_live_clis=probe_live_clis,
            )
        )

    if include_local_servers:
        srv_list = list(DEFAULT_LOCAL_SERVERS) + list(custom_servers or ())
        s_models, server_statuses = discover_local_server_models(
            servers=srv_list,
            home_dir=home_dir,
            timeout=server_timeout,
        )
        all_models.extend(s_models)

    if include_weights:
        all_models.extend(
            discover_local_weight_files(
                home_dir=home_dir,
                extra_dirs=extra_weight_dirs,
            )
        )

    # Deduplicate by (provider, id), preserving richest metadata (e.g. efforts/description)
    merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for entry in all_models:
        key = (entry["provider"], entry["id"])
        existing = merged.get(key)
        if existing is None:
            merged[key] = entry
        else:
            if len(entry.get("efforts") or []) > len(existing.get("efforts") or []):
                existing["efforts"] = entry["efforts"]
            if len(entry.get("description") or "") > len(existing.get("description") or ""):
                existing["description"] = entry["description"]
            for c in entry.get("capabilities") or []:
                if c not in existing["capabilities"]:
                    existing["capabilities"].append(c)

    final_models = list(merged.values())
    by_source_kind: Dict[str, int] = {}
    by_family: Dict[str, int] = {}
    by_provider: Dict[str, int] = {}
    for m in final_models:
        by_source_kind[m["source_kind"]] = by_source_kind.get(m["source_kind"], 0) + 1
        by_family[m["family"]] = by_family.get(m["family"], 0) + 1
        by_provider[m["provider"]] = by_provider.get(m["provider"], 0) + 1

    return {
        "ok": True,
        "discovered_at": _utc_now_iso(),
        "total_models": len(final_models),
        "by_source_kind": by_source_kind,
        "by_family": dict(sorted(by_family.items(), key=lambda kv: kv[1], reverse=True)),
        "by_provider": dict(sorted(by_provider.items(), key=lambda kv: kv[1], reverse=True)),
        "servers": server_statuses,
        "models": final_models,
    }


def _score_model_for_request(
    entry: Dict[str, Any],
    *,
    tier: str = "balanced",
    capability: str = "any",
    prefer_effort: Optional[str] = None,
    prefer_family: str = "auto",
    privacy: str = "any",
) -> Tuple[float, str]:
    """Score ANY discovered model dynamically without hardcoded model name lists."""
    mid = entry["id"].lower()
    desc = str(entry.get("description") or "").lower()
    variant = str(entry.get("variant") or "").lower()
    family = str(entry.get("family") or "").lower()
    caps = set(entry.get("capabilities") or [])
    effs = [str(e).lower() for e in (entry.get("efforts") or [])]
    ver = entry.get("version") or [0]

    # Numeric semantic version score (e.g. 6.3 -> 630, 6.2 -> 620, 6.0 -> 600, 4.0 -> 400)
    ver_major = int(ver[0]) if len(ver) >= 1 else 0
    ver_minor = int(ver[1]) if len(ver) >= 2 else 0
    ver_patch = int(ver[2]) if len(ver) >= 3 else 0
    score = float(ver_major * 100 + ver_minor * 10 + ver_patch)

    # Penalize explicitly legacy/deprecated models gently so newer generations always win
    if "legacy" in desc or "previous generation" in desc or "deprecated" in desc:
        score -= 45.0

    # Prefer direct subscription/native IDs over third-party proxied slugs unless requested
    if "/" not in mid and entry.get("source_kind") == "cli_subscription":
        score += 35.0

    # Capability matching
    cap_req = str(capability or "any").strip().lower()
    if cap_req != "any":
        if cap_req in caps:
            score += 220.0
        if cap_req in ("vision", "computer_use") and (variant == "terra" or "terra" in mid or "vision" in mid):
            score += 180.0
        elif cap_req == "coding" and (variant in ("sol", "astra", "sonnet", "codex") or "code" in mid):
            score += 120.0
        elif cap_req == "free" and "free" in caps:
            score += 300.0
        elif cap_req == "local_weights" and entry.get("source_kind") == "local_weight_file":
            score += 300.0

    # Tier archetype matching (works across GPT Sol/Astra/Terra/Luna, Gemini Carbon/Hydrogen/Neon/Flash, Claude, etc.)
    t = str(tier or "balanced").strip().lower()
    if t == "fast":
        if variant in ("luna", "carbon"):
            score += 290.0
        elif variant in _VARIANT_ARCHETYPES["fast"] or "fast" in caps:
            score += 180.0
        if variant in ("flash", "mini", "haiku"):
            score += 60.0
        if variant in ("astra", "opus", "ultra"):
            score -= 25.0
    elif t == "balanced":
        if variant in ("sol", "hydrogen", "sonnet"):
            score += 260.0
        elif variant in _VARIANT_ARCHETYPES["balanced"]:
            score += 190.0
        if variant in ("carbon", "terra"):
            score += 40.0
    elif t == "deep":
        if variant in ("astra", "neon", "opus"):
            score += 270.0
        elif variant in _VARIANT_ARCHETYPES["frontier"]:
            score += 200.0
        elif variant in ("sol", "hydrogen"):
            score += 55.0
    elif t == "maximum":
        if variant in ("astra", "neon", "opus"):
            score += 310.0
        elif variant in _VARIANT_ARCHETYPES["frontier"]:
            score += 230.0
        if any(e in effs for e in ("persistent", "ultra", "max", "xhigh")):
            score += 60.0

    # Family or variant preference boost (e.g. "sol", "astra", "terra", "luna", "neon", "claude")
    pf = str(prefer_family or "auto").strip().lower()
    if pf and pf != "auto":
        if pf == mid:
            score += 1000.0
        elif pf == variant or pf == family or pf in mid:
            score += 450.0

    # Privacy preference
    priv = str(privacy or "any").strip().lower()
    if priv == "local_only":
        if entry.get("source_kind") in ("local_server", "local_weight_file"):
            score += 200.0
        else:
            score -= 1000.0
    elif priv == "free_only":
        if "free" in caps or entry.get("source_kind") in ("local_server", "local_weight_file"):
            score += 200.0
        else:
            score -= 1000.0

    # Effort resolution for this candidate
    desired_eff = str(prefer_effort or "").strip().lower()
    if not desired_eff or desired_eff == "auto":
        desired_eff = {"fast": "low", "balanced": "medium", "deep": "high", "maximum": "ultra"}.get(t, "medium")

    chosen_eff = desired_eff
    if entry.get("embedded_effort"):
        emb = str(entry["embedded_effort"]).lower()
        if emb == desired_eff:
            score += 95.0
        elif t == "maximum" and emb in ("xhigh", "max", "ultra", "high"):
            score += 80.0
        elif abs(EFFORT_RANK.get(emb, 3) - EFFORT_RANK.get(desired_eff, 3)) <= 1:
            score += 35.0
        chosen_eff = emb
    elif effs:
        if desired_eff in effs:
            score += 60.0
            chosen_eff = desired_eff
        else:
            # Pick closest supported effort (for maximum, prefer highest available including persistent/ultra/max/xhigh)
            if t == "maximum":
                ranked = sorted(effs, key=lambda e: EFFORT_RANK.get(e, 99), reverse=True)
                chosen_eff = ranked[0]
            else:
                target_r = EFFORT_RANK.get(desired_eff, 3)
                chosen_eff = min(effs, key=lambda e: abs(EFFORT_RANK.get(e, 3) - target_r))

    return score, chosen_eff


def select_adaptive_model(
    models: Sequence[Dict[str, Any]],
    *,
    tier: str = "balanced",
    capability: str = "any",
    provider: Optional[str] = None,
    explicit_model: Optional[str] = None,
    requested_effort: Optional[str] = None,
    prefer_family: str = "auto",
    privacy: str = "any",
) -> Dict[str, Any]:
    """Select the optimal model from ANY discovered catalog — enforcing privacy and provider boundaries strictly."""
    pool = list(models)
    priv_low = str(privacy or "any").strip().lower()

    # 1. Enforce privacy constraint FIRST (never fail open across local_only / free_only boundaries)
    if priv_low == "local_only":
        pool = [m for m in pool if m.get("source_kind") in ("local_server", "local_weight_file")]
    elif priv_low == "free_only":
        pool = [m for m in pool if "free" in (m.get("capabilities") or []) or m.get("source_kind") in ("local_server", "local_weight_file")]

    # 2. Enforce provider constraint strictly (do NOT fall back to unrelated providers when empty)
    if provider and str(provider).strip().lower() not in ("any", "auto"):
        p_low = str(provider).strip().lower()
        pool = [
            m
            for m in pool
            if str(m.get("provider") or "").lower() == p_low
            or (p_low == "google" and str(m.get("family") or "").lower() == "gemini")
            or (p_low == "codex" and str(m.get("provider") or "").lower() in ("codex", "openai"))
        ]

    # 3. Explicit model ID or fuzzy variant/family request (respecting privacy boundary!)
    if explicit_model and str(explicit_model).strip() and str(explicit_model).strip().lower() != "auto":
        req = str(explicit_model).strip()
        req_low = req.lower()
        exact = [m for m in pool if str(m.get("id") or "").lower() == req_low]
        if exact:
            chosen = exact[0]
            _, eff = _score_model_for_request(chosen, tier=tier, capability=capability, prefer_effort=requested_effort)
            return {
                "ok": True,
                "matched_by": "exact_discovered",
                "model": chosen["id"],
                "effort": eff,
                "entry": chosen,
                "alternatives": [],
            }
        fuzzy = [m for m in pool if req_low in str(m.get("id") or "").lower()]
        if fuzzy:
            scored_f = sorted(
                (
                    (_score_model_for_request(m, tier=tier, capability=capability, prefer_effort=requested_effort, prefer_family=req_low), m)
                    for m in fuzzy
                ),
                key=lambda item: item[0][0],
                reverse=True,
            )
            best_score_eff, best_entry = scored_f[0]
            return {
                "ok": True,
                "matched_by": "fuzzy_discovered",
                "model": best_entry["id"],
                "effort": best_score_eff[1],
                "entry": best_entry,
                "alternatives": [m["id"] for _, m in scored_f[1:5]],
            }
        if priv_low in ("local_only", "free_only"):
            return {
                "ok": False,
                "error": f"Explicit model '{req}' is not available under privacy='{priv_low}'.",
                "model": None,
                "effort": requested_effort or "medium",
                "alternatives": [],
            }
        # Pass-through explicit model ID when privacy allows external/newly released models
        synthetic = parse_model_metadata(req, provider=provider or "explicit", source_kind="explicit_override")
        _, eff = _score_model_for_request(synthetic, tier=tier, capability=capability, prefer_effort=requested_effort)
        return {
            "ok": True,
            "matched_by": "explicit_passthrough",
            "model": req,
            "effort": eff,
            "entry": synthetic,
            "alternatives": [],
        }

    if not pool:
        return {
            "ok": False,
            "error": "No matching models discovered for the requested provider/privacy constraints.",
            "model": None,
            "effort": requested_effort or "medium",
            "alternatives": [],
        }

    scored = sorted(
        (
            (
                _score_model_for_request(
                    m,
                    tier=tier,
                    capability=capability,
                    prefer_effort=requested_effort,
                    prefer_family=prefer_family,
                    privacy=privacy,
                ),
                m,
            )
            for m in pool
        ),
        key=lambda item: item[0][0],
        reverse=True,
    )
    best_pair, best_entry = scored[0]
    return {
        "ok": True,
        "matched_by": "adaptive_dynamic_score",
        "model": best_entry["id"],
        "effort": best_pair[1],
        "score": round(best_pair[0], 2),
        "entry": best_entry,
        "alternatives": [
            {"model": m["id"], "provider": m["provider"], "effort": sc[1], "score": round(sc[0], 2)}
            for sc, m in scored[1:6]
        ],
    }


def _read_env_key_names(env_path: Path) -> set[str]:
    """Return ONLY non-empty key names from a dotenv file (never reads or exposes secret values)."""
    present: set[str] = set()
    if not env_path.is_file():
        return present
    try:
        for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            k, _, v = line.partition("=")
            if k.strip() and v.strip().strip('"').strip("'"):
                present.add(k.strip())
    except OSError:
        pass
    return present


def _read_json_key_names(json_path: Path) -> set[str]:
    """Return ONLY non-empty key names from a local JSON vault (never exposes secret values)."""
    present: set[str] = set()
    if not json_path.is_file():
        return present
    try:
        doc = json.loads(json_path.read_text(encoding="utf-8-sig", errors="replace"))
        if isinstance(doc, dict):
            for k, v in doc.items():
                if isinstance(v, str) and v.strip():
                    present.add(str(k).strip())
    except Exception:
        pass
    return present


def detect_auth_and_backends(
    *,
    home_dir: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    probe_servers: bool = True,
    server_timeout: float = 1.2,
) -> Dict[str, Any]:
    """Detect subscriptions, API keys (booleans/sources only — NEVER values), Codexless, and local servers."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    o_home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()

    omni_env_keys = _read_env_key_names(o_home / ".env")
    omniroute_env_keys = _read_env_key_names(home / ".omniroute" / ".env") | _read_env_key_names(home / ".omniroute" / "server.env")
    commander_vault_keys = _read_json_key_names(home / ".omni-commander" / "api_keys.json")
    has_omniroute_token_file = (home / ".omniroute" / "active_master_key.token").is_file()

    api_keys: Dict[str, Dict[str, Any]] = {}
    for prov, env_names in API_KEY_PROVIDERS:
        sources: List[str] = []
        for ename in env_names:
            if os.environ.get(ename, "").strip():
                if "env" not in sources:
                    sources.append("env")
            if ename in omni_env_keys and "omni_env" not in sources:
                sources.append("omni_env")
            if ename in commander_vault_keys and "commander_vault" not in sources:
                sources.append("commander_vault")
            if ename in omniroute_env_keys and "omniroute_env" not in sources:
                sources.append("omniroute_env")
        if prov == "omniroute" and has_omniroute_token_file and "token_file" not in sources:
            sources.append("token_file")
        api_keys[prov] = {"configured": bool(sources), "sources": sources}

    # Also dynamically discover ANY & EVERY additional *_API_KEY / *_TOKEN across env & local key stores (names/sources only — NEVER values!)
    known_env_names = {en for _, envs in API_KEY_PROVIDERS for en in envs}
    _ignore_tokens = {"ANTIGRAVITY_CSRF_TOKEN", "SESSION_TOKEN", "SSH_AUTH_SOCK"}
    extra_keys: Dict[str, List[str]] = {}

    def _record_extra(key_name: str, src: str) -> None:
        kn = key_name.strip()
        if not kn or kn in known_env_names or kn in _ignore_tokens:
            return
        if not (kn.endswith("_API_KEY") or kn.endswith("_ACCESS_TOKEN") or kn.endswith("_AUTH_TOKEN")):
            return
        lst = extra_keys.setdefault(kn, [])
        if src not in lst:
            lst.append(src)

    for k, v in os.environ.items():
        if isinstance(v, str) and v.strip():
            _record_extra(k, "env")
    for k in omni_env_keys:
        _record_extra(k, "omni_env")
    for k in commander_vault_keys:
        _record_extra(k, "commander_vault")
    for k in omniroute_env_keys:
        _record_extra(k, "omniroute_env")

    for kn, srcs in sorted(extra_keys.items()):
        slug = re.sub(r"_(?:API_KEY|ACCESS_TOKEN|AUTH_TOKEN)$", "", kn).lower().replace("_", "-")
        if slug and slug not in api_keys:
            api_keys[slug] = {"configured": True, "sources": srcs, "env_var": kn, "custom": True}

    subscriptions: Dict[str, Dict[str, Any]] = {
        "codex": {
            "cli_installed": bool(shutil.which("codex")),
            "auth_detected": (home / ".codex" / "auth.json").is_file(),
            "ready": bool(shutil.which("codex")) and (home / ".codex" / "auth.json").is_file(),
        },
        "antigravity": {
            "cli_installed": bool(shutil.which("agy")),
            "auth_detected": bool(os.environ.get("ANTIGRAVITY_LS_ADDRESS")) or (home / ".gemini" / "antigravity" / "brain").is_dir(),
            "ready": bool(shutil.which("agy")) or bool(os.environ.get("ANTIGRAVITY_LS_ADDRESS")),
        },
        "claude_code": {
            "cli_installed": bool(shutil.which("claude")),
            "auth_detected": (home / ".claude" / ".credentials.json").is_file() or (home / ".claude.json").is_file(),
            "ready": bool(shutil.which("claude")) and ((home / ".claude" / ".credentials.json").is_file() or (home / ".claude.json").is_file()),
        },
        "gemini_cli": {
            "cli_installed": bool(shutil.which("gemini")),
            "auth_detected": (home / ".gemini" / "oauth_creds.json").is_file() or (home / ".gemini" / "settings.json").is_file(),
            "ready": bool(shutil.which("gemini")) and ((home / ".gemini" / "oauth_creds.json").is_file() or (home / ".gemini" / "settings.json").is_file()),
        },
        "opencode": {
            "cli_installed": bool(shutil.which("opencode")),
            "auth_detected": (home / ".local" / "share" / "opencode" / "auth.json").is_file() or (home / ".config" / "opencode" / "opencode.json").is_file(),
            "ready": bool(shutil.which("opencode")),
        },
    }

    servers: Dict[str, Dict[str, Any]] = {}
    if probe_servers:
        _, srv_list = discover_local_server_models(home_dir=home, timeout=server_timeout)
        for s in srv_list:
            servers[s["name"]] = {"live": bool(s["live"]), "url": s["url"], "models_count": int(s["count"])}

    # Check common config traps (e.g. ~/.gemini/settings.json forcing modelProvider=gemini without GEMINI_API_KEY)
    diagnostics: List[str] = []
    for sp in (home / ".gemini" / "settings.json", home / ".gemini" / "antigravity-cli" / "settings.json"):
        if sp.is_file():
            try:
                sdoc = json.loads(sp.read_text(encoding="utf-8-sig", errors="replace"))
                if isinstance(sdoc, dict) and str(sdoc.get("modelProvider") or "").lower() == "gemini" and not api_keys["gemini"]["configured"]:
                    diagnostics.append(
                        f"{sp.name} sets modelProvider='gemini' while GEMINI_API_KEY is unset; subscription CLI calls may fail until unset or GEMINI_API_KEY is provided."
                    )
            except Exception:
                pass

    return {
        "ok": True,
        "checked_at": _utc_now_iso(),
        "subscriptions": subscriptions,
        "api_keys": api_keys,
        "servers": servers,
        "codexless_live": bool((servers.get("codexless") or {}).get("live", False)),
        "omniroute_live": bool((servers.get("omniroute") or {}).get("live", False)),
        "diagnostics": diagnostics,
    }


def plan_course_correction(
    *,
    tier: str = "balanced",
    capability: str = "any",
    task_kind: str = "llm_reasoning",
    privacy: str = "any",
    prefer_model: str = "auto",
    failed_backend: Optional[str] = None,
    error_signal: Optional[str] = None,
    models: Optional[Sequence[Dict[str, Any]]] = None,
    auth_state: Optional[Dict[str, Any]] = None,
    home_dir: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Build a prioritized, course-corrected execution ladder across Codexless, subscriptions, gateways, APIs, and local weights."""
    auth = auth_state if auth_state is not None else detect_auth_and_backends(home_dir=home_dir, omni_home=omni_home)
    discovered = list(models) if models is not None else discover_all_models(home_dir=home_dir)["models"]

    failed_norm = str(failed_backend or "").strip().lower()
    err_norm = str(error_signal or "").strip().lower()
    priv_norm = str(privacy or "any").strip().lower()

    ladder: List[Dict[str, Any]] = []
    remediations: List[str] = list(auth.get("diagnostics") or [])

    # 1. Zero-token Codexless lane first for bulk file/Excel/browser/IDE operations
    if task_kind in ("zero_token_ops", "file_ops", "excel", "browser_fetch") and auth.get("codexless_live") and failed_norm != "codexless":
        ladder.append(
            {
                "rank": len(ladder) + 1,
                "backend": "codexless",
                "transport": "codexless-zero-token-http",
                "model": "codexless/zero-token-bridge",
                "effort": "none",
                "auth_source": "local_bridge",
                "reason": "Zero-token local execution via live Codexless bridge (:8766).",
            }
        )

    def _pick(prov_filter: Optional[str] = None, priv_filter: str = priv_norm) -> Tuple[str, str]:
        sel = select_adaptive_model(
            discovered,
            tier=tier,
            capability=capability,
            provider=prov_filter,
            explicit_model=None if prefer_model == "auto" else prefer_model,
            privacy=priv_filter,
        )
        return str(sel.get("model") or prefer_model or "auto"), str(sel.get("effort") or "medium")

    subs = auth.get("subscriptions") or {}
    apis = auth.get("api_keys") or {}
    srvs = auth.get("servers") or {}

    # 2. Subscription-first lanes (unless privacy == local_only)
    if priv_norm != "local_only":
        for sub_name, prov_hint in (("codex", "codex"), ("antigravity", "google"), ("claude_code", "claude"), ("opencode", "opencode")):
            if sub_name == failed_norm or prov_hint == failed_norm:
                continue
            if (subs.get(sub_name) or {}).get("ready"):
                m_id, eff = _pick(prov_hint)
                ladder.append(
                    {
                        "rank": len(ladder) + 1,
                        "backend": sub_name,
                        "transport": f"{sub_name}-subscription",
                        "model": m_id,
                        "effort": eff,
                        "auth_source": "subscription",
                        "reason": f"Healthy signed-in {sub_name} subscription (zero marginal API cost).",
                    }
                )

    # 3. Live local/gateway servers (OmniRoute, Codex Router, Ollama, LM Studio, llama.cpp, vLLM)
    for srv_name in ("omniroute", "codex-router", "ollama", "lmstudio", "llamacpp", "vllm"):
        if srv_name == failed_norm:
            continue
        if (srvs.get(srv_name) or {}).get("live"):
            if priv_norm == "local_only" and srv_name in ("omniroute", "codex-router"):
                continue
            m_id, eff = _pick(srv_name)
            ladder.append(
                {
                    "rank": len(ladder) + 1,
                    "backend": srv_name,
                    "transport": f"{srv_name}-http",
                    "model": m_id,
                    "effort": eff,
                    "auth_source": "local_gateway" if srv_name in ("omniroute", "codex-router") else "local_server",
                    "reason": f"Live {srv_name} server ({(srvs.get(srv_name) or {}).get('models_count', 0)} models).",
                }
            )

    # 4. Configured direct API key lanes (known + ANY custom *_API_KEY provider, only when not local_only)
    if priv_norm != "local_only":
        ordered_apis = list(("openai", "gemini", "anthropic", "openrouter", "opencode", "deepseek", "groq", "xai"))
        for k in sorted(apis.keys()):
            if k not in ordered_apis and k != "omniroute":
                ordered_apis.append(k)
        for api_prov in ordered_apis:
            if api_prov == failed_norm:
                continue
            info = apis.get(api_prov) or {}
            if info.get("configured"):
                m_id, eff = _pick(api_prov)
                ladder.append(
                    {
                        "rank": len(ladder) + 1,
                        "backend": f"{api_prov}-api",
                        "transport": f"{api_prov}-api-fallback",
                        "model": m_id,
                        "effort": eff,
                        "auth_source": ",".join(info.get("sources") or ["configured"]),
                        "reason": f"Verified {api_prov} API key detected ({', '.join(info.get('sources') or [])}).",
                    }
                )

    # 5. Local weight files on disk (for offline / local-only resilience)
    weight_models = [m for m in discovered if m.get("source_kind") == "local_weight_file"]
    if weight_models:
        w_sel = select_adaptive_model(weight_models, tier=tier, capability=capability, explicit_model=None if prefer_model == "auto" else prefer_model)
        if w_sel.get("ok"):
            ladder.append(
                {
                    "rank": len(ladder) + 1,
                    "backend": "local-weights",
                    "transport": "local-weight-runtime",
                    "model": str(w_sel["model"]),
                    "effort": str(w_sel["effort"]),
                    "auth_source": "local_disk",
                    "reason": f"Local weight file available on disk ({len(weight_models)} total discovered).",
                }
            )

    # Error-specific course-correction guidance
    if err_norm in ("context_overflow", "http_400", "context_length_exceeded"):
        remediations.append("Context overflow detected: trigger `omni-handoff rescue --spawn` to preserve Turn-1 mission and roll into a fresh window before retrying.")
    elif err_norm in ("rate_limit_429", "quota_exhausted"):
        remediations.append(f"Quota/rate-limit on '{failed_backend or 'primary'}': course-corrected automatically to next healthy subscription/gateway lane.")
    elif err_norm in ("auth_missing", "unauthorized", "401"):
        remediations.append(f"Auth missing on '{failed_backend or 'primary'}': course-corrected to verified active credentials; configure missing key via `omni-collab env-set`.")

    return {
        "ok": bool(ladder),
        "course_corrected": bool(failed_norm or err_norm),
        "failed_backend": failed_backend,
        "error_signal": error_signal,
        "recommended": ladder[0] if ladder else None,
        "fallback_chain": ladder,
        "codexless_available": bool(auth.get("codexless_live")),
        "remediations": remediations,
    }


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Emit JSON output.")
    common.add_argument("--format", choices=interchange.INTERCHANGE_FORMATS, default="json")
    p = argparse.ArgumentParser(
        prog="omni-models",
        parents=[common],
        description="Universal Dynamic Model Discovery, Weight Scanner & Adaptive Routing Engine.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser("discover", parents=[common], help="Discover all CLI, server, and local weight models.")
    p_disc.add_argument("--probe-clis", action="store_true", help="Also run live CLI probes (agy models, ollama list).")
    p_disc.add_argument("--no-servers", action="store_true")
    p_disc.add_argument("--no-weights", action="store_true")
    p_disc.add_argument("--limit", type=int, default=40)

    p_sel = sub.add_parser("select", parents=[common], help="Adaptively select the optimal model for any tier, capability, or family.")
    p_sel.add_argument("--tier", choices=("fast", "balanced", "deep", "maximum"), default="balanced")
    p_sel.add_argument("--capability", default="any", help="any | coding | reasoning | vision | computer_use | fast | free | local_weights")
    p_sel.add_argument("--provider", default="any")
    p_sel.add_argument("--model", default="auto", help="Exact model ID, variant/family query (sol/astra/terra/luna/neon), or auto.")
    p_sel.add_argument("--effort", default="auto", help="auto | none | minimal | low | medium | high | xhigh | max | ultra | persistent")
    p_sel.add_argument("--family", default="auto", help="Preferred family/variant boost.")
    p_sel.add_argument("--privacy", choices=("any", "local_only", "free_only"), default="any")

    p_w = sub.add_parser("weights", parents=[common], help="Scan local disk caches and custom directories for model weight files.")
    p_w.add_argument("--dir", action="append", default=[], help="Extra weight directory to scan (repeatable).")

    sub.add_parser("servers", parents=[common], help="Probe local & gateway model servers (OmniRoute, Codexless, Ollama, LM Studio, llama.cpp, vLLM, ComfyUI).")
    sub.add_parser("auth", parents=[common], help="Detect active subscriptions, API key stores (booleans only, never values), Codexless, and diagnostics.")
    p_cc = sub.add_parser("course-correct", parents=[common], help="Compute a course-corrected execution ladder across Codexless, subscriptions, gateways, APIs, and local weights.")
    p_cc.add_argument("--tier", choices=("fast", "balanced", "deep", "maximum"), default="balanced")
    p_cc.add_argument("--capability", default="any")
    p_cc.add_argument("--task-kind", default="llm_reasoning", help="llm_reasoning | zero_token_ops | coding | vision_cua")
    p_cc.add_argument("--privacy", choices=("any", "local_only", "free_only"), default="any")
    p_cc.add_argument("--model", default="auto")
    p_cc.add_argument("--failed-backend", default=None)
    p_cc.add_argument("--error-signal", default=None)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    args = build_parser().parse_args(argv)

    if args.command == "discover":
        res = discover_all_models(
            include_local_servers=not args.no_servers,
            include_weights=not args.no_weights,
            probe_live_clis=bool(args.probe_clis),
        )
        out = dict(res)
        if args.limit > 0:
            out["models"] = res["models"][: args.limit]
            out["truncated"] = len(res["models"]) > args.limit
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if args.command == "select":
        disc = discover_all_models(probe_live_clis=False)
        sel = select_adaptive_model(
            disc["models"],
            tier=args.tier,
            capability=args.capability,
            provider=None if args.provider == "any" else args.provider,
            explicit_model=None if args.model == "auto" else args.model,
            requested_effort=None if args.effort == "auto" else args.effort,
            prefer_family=args.family,
            privacy=args.privacy,
        )
        print(json.dumps(sel, indent=2, ensure_ascii=False))
        return 0 if sel.get("ok") else 1

    if args.command == "weights":
        weights = discover_local_weight_files(extra_dirs=args.dir)
        print(json.dumps({"ok": True, "count": len(weights), "weights": weights}, indent=2, ensure_ascii=False))
        return 0

    if args.command == "servers":
        s_models, statuses = discover_local_server_models()
        print(
            json.dumps(
                {"ok": True, "servers": statuses, "total_server_models": len(s_models), "sample": s_models[:25]},
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    if args.command == "auth":
        print(json.dumps(detect_auth_and_backends(), indent=2, ensure_ascii=False))
        return 0

    if args.command == "course-correct":
        plan = plan_course_correction(
            tier=args.tier,
            capability=args.capability,
            task_kind=args.task_kind,
            privacy=args.privacy,
            prefer_model=args.model,
            failed_backend=args.failed_backend,
            error_signal=args.error_signal,
        )
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0 if plan.get("ok") else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
