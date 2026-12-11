"""Portable Context Window Guard (EMA-calibrated pessimistic estimator, tool-pair-safe
trimming, LRU branch memory) and OpenAI <-> Anthropic Messages dialect translator.
"""

from __future__ import annotations

import copy
import json
import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .token_reducer import estimate_tokens


def msg_tokens(msg: Dict[str, Any], *, ratio: float = 1.0) -> int:
    """Estimate token count for an OpenAI or Anthropic-style chat message."""
    if not isinstance(msg, dict):
        return max(1, math.ceil(estimate_tokens(str(msg)) * ratio))

    base = 4  # role + structural framing overhead
    content = msg.get("content")
    if isinstance(content, str):
        base += estimate_tokens(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                base += estimate_tokens(block)
            elif isinstance(block, dict):
                btype = block.get("type", "")
                if btype == "text":
                    base += estimate_tokens(str(block.get("text", "")))
                elif btype == "tool_use":
                    base += 12 + estimate_tokens(str(block.get("name", "")))
                    base += estimate_tokens(json.dumps(block.get("input", {}), ensure_ascii=False))
                elif btype == "tool_result":
                    base += 8 + estimate_tokens(str(block.get("tool_use_id", "")))
                    res_content = block.get("content", "")
                    if isinstance(res_content, str):
                        base += estimate_tokens(res_content)
                    else:
                        base += estimate_tokens(json.dumps(res_content, ensure_ascii=False))
                elif btype in ("image", "image_url"):
                    base += 256
                else:
                    base += estimate_tokens(json.dumps(block, ensure_ascii=False))
    elif content is not None:
        base += estimate_tokens(json.dumps(content, ensure_ascii=False))

    tool_calls = msg.get("tool_calls")
    if isinstance(tool_calls, list):
        for tc in tool_calls:
            base += 10 + estimate_tokens(json.dumps(tc, ensure_ascii=False))

    if msg.get("name"):
        base += estimate_tokens(str(msg["name"])) + 2
    if msg.get("tool_call_id"):
        base += 4

    return max(1, math.ceil(base * max(0.5, float(ratio))))


def _is_system_msg(msg: Dict[str, Any]) -> bool:
    return str(msg.get("role", "")).lower() in ("system", "developer")


def _has_tool_call(msg: Dict[str, Any]) -> bool:
    if str(msg.get("role", "")).lower() != "assistant":
        return False
    if msg.get("tool_calls"):
        return True
    content = msg.get("content")
    if isinstance(content, list):
        return any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)
    return False


def _is_tool_response(msg: Dict[str, Any]) -> bool:
    role = str(msg.get("role", "")).lower()
    if role == "tool":
        return True
    if role == "user":
        content = msg.get("content")
        if isinstance(content, list) and content:
            return all(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return False


def _group_atomic_turns(messages: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group assistant tool-call messages with their immediately following tool responses."""
    groups: List[List[Dict[str, Any]]] = []
    i = 0
    n = len(messages)
    while i < n:
        msg = messages[i]
        if _has_tool_call(msg):
            grp = [msg]
            j = i + 1
            while j < n and _is_tool_response(messages[j]):
                grp.append(messages[j])
                j += 1
            groups.append(grp)
            i = j
        else:
            groups.append([msg])
            i += 1
    return groups


class OmniContextGuard:
    """EMA-calibrated pessimistic context window guard with tool-pair-safe trimming and LRU branches."""

    def __init__(
        self,
        max_tokens: int = 128_000,
        safety_margin: float = 0.85,
        ema_alpha: float = 0.25,
        max_branches: int = 32,
        initial_ratio: float = 1.08,
    ) -> None:
        self.max_tokens = max(256, int(max_tokens))
        self.safety_margin = min(0.99, max(0.1, float(safety_margin)))
        self.ema_alpha = min(1.0, max(0.05, float(ema_alpha)))
        self.max_branches = max(1, int(max_branches))
        self.calibration_ratio = max(1.0, float(initial_ratio))
        self._branches: OrderedDict[str, Dict[str, Any]] = OrderedDict()

    @property
    def effective_cap(self) -> int:
        return max(128, int(self.max_tokens * self.safety_margin))

    def calibrate(self, estimated_tokens: int, actual_prompt_tokens: int) -> float:
        """Update the EMA calibration ratio pessimistically (never drops below 1.0)."""
        if estimated_tokens <= 0 or actual_prompt_tokens <= 0:
            return self.calibration_ratio
        observed = actual_prompt_tokens / float(estimated_tokens)
        updated = (self.ema_alpha * observed) + ((1.0 - self.ema_alpha) * self.calibration_ratio)
        # Stay pessimistic when actual tokens exceed prior estimate
        self.calibration_ratio = round(max(1.0, updated, observed if observed > self.calibration_ratio else 1.0), 4)
        return self.calibration_ratio

    def estimate_messages(self, messages: Sequence[Dict[str, Any]], max_tokens: Optional[int] = None) -> Dict[str, Any]:
        """Estimate total tokens across a message list under the calibrated ratio."""
        cap = int((max_tokens or self.max_tokens) * self.safety_margin)
        total = 3 + sum(msg_tokens(m, ratio=self.calibration_ratio) for m in messages)
        util = round((total / cap) * 100.0, 2) if cap > 0 else 100.0
        return {
            "estimated_tokens": total,
            "max_tokens": int(max_tokens or self.max_tokens),
            "effective_cap": cap,
            "utilization_pct": util,
            "needs_trim": total > cap,
            "calibration_ratio": self.calibration_ratio,
            "message_count": len(messages),
        }

    def trim_messages(
        self,
        messages: Sequence[Dict[str, Any]],
        max_tokens: Optional[int] = None,
        keep_recent: int = 4,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Trim oldest non-system atomic groups to fit under the context cap without breaking tool pairs."""
        cap = max(64, int((max_tokens or self.max_tokens) * self.safety_margin))
        system_msgs: List[Dict[str, Any]] = []
        body_msgs: List[Dict[str, Any]] = []

        idx = 0
        while idx < len(messages) and _is_system_msg(messages[idx]):
            system_msgs.append(messages[idx])
            idx += 1
        body_msgs.extend(messages[idx:])

        groups = _group_atomic_turns(body_msgs)
        sys_tokens = 3 + sum(msg_tokens(m, ratio=self.calibration_ratio) for m in system_msgs)
        group_tokens = [sum(msg_tokens(m, ratio=self.calibration_ratio) for m in grp) for grp in groups]

        total_before = sys_tokens + sum(group_tokens)
        kept_groups = list(groups)
        kept_costs = list(group_tokens)
        dropped_groups = 0
        dropped_messages = 0

        min_keep = max(1, min(len(kept_groups), int(keep_recent)))
        while (sys_tokens + sum(kept_costs)) > cap and len(kept_groups) > 1:
            # Prefer honoring keep_recent first, but still drop down to 1 group if needed to fit cap
            if len(kept_groups) <= min_keep and (sys_tokens + sum(kept_costs)) <= cap:
                break
            dropped = kept_groups.pop(0)
            kept_costs.pop(0)
            dropped_groups += 1
            dropped_messages += len(dropped)

        trimmed: List[Dict[str, Any]] = list(system_msgs)
        for grp in kept_groups:
            trimmed.extend(grp)

        total_after = sys_tokens + sum(kept_costs)
        stats = {
            "tokens_before": total_before,
            "tokens_after": total_after,
            "effective_cap": cap,
            "dropped_groups": dropped_groups,
            "dropped_messages": dropped_messages,
            "messages_before": len(messages),
            "messages_after": len(trimmed),
            "within_cap": total_after <= cap,
        }
        return trimmed, stats

    def save_branch(
        self,
        branch_id: str,
        messages: Sequence[Dict[str, Any]],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Store a deep-copied conversation branch in LRU memory."""
        key = str(branch_id).strip()
        if not key:
            raise ValueError("branch_id must be non-empty")
        if key in self._branches:
            self._branches.move_to_end(key)
        self._branches[key] = {
            "branch_id": key,
            "messages": copy.deepcopy(list(messages)),
            "metadata": dict(metadata or {}),
            "estimated_tokens": self.estimate_messages(messages)["estimated_tokens"],
        }
        while len(self._branches) > self.max_branches:
            self._branches.popitem(last=False)
        return self._branches[key]

    def get_branch(self, branch_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a branch and refresh its LRU recency."""
        key = str(branch_id).strip()
        if key not in self._branches:
            return None
        self._branches.move_to_end(key)
        return copy.deepcopy(self._branches[key])

    def list_branches(self) -> List[Dict[str, Any]]:
        """List stored branch summaries ordered from most recently used to oldest."""
        return [
            {
                "branch_id": v["branch_id"],
                "message_count": len(v["messages"]),
                "estimated_tokens": v["estimated_tokens"],
                "metadata": dict(v["metadata"]),
            }
            for v in reversed(self._branches.values())
        ]

    def delete_branch(self, branch_id: str) -> bool:
        return self._branches.pop(str(branch_id).strip(), None) is not None


class OmniDialectTranslator:
    """Lossless structural translator between OpenAI Chat Completions and Anthropic Messages formats."""

    @staticmethod
    def openai_to_anthropic(messages: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        """Convert OpenAI-style messages into ``{"system": str, "messages": list}`` for Anthropic."""
        system_parts: List[str] = []
        out: List[Dict[str, Any]] = []

        for msg in messages:
            role = str(msg.get("role", "user")).lower()
            content = msg.get("content", "")

            if role in ("system", "developer"):
                if isinstance(content, str) and content.strip():
                    system_parts.append(content.strip())
                elif isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "text":
                            system_parts.append(str(part.get("text", "")))
                continue

            if role == "tool":
                tool_block = {
                    "type": "tool_result",
                    "tool_use_id": str(msg.get("tool_call_id", "call_0")),
                    "content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                }
                # Merge consecutive tool results into a single user message
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    if all(isinstance(b, dict) and b.get("type") == "tool_result" for b in out[-1]["content"]):
                        out[-1]["content"].append(tool_block)
                        continue
                out.append({"role": "user", "content": [tool_block]})
                continue

            if role == "assistant":
                blocks: List[Dict[str, Any]] = []
                if isinstance(content, str) and content:
                    blocks.append({"type": "text", "text": content})
                elif isinstance(content, list):
                    blocks.extend(copy.deepcopy(content))
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments", "{}")
                    if isinstance(raw_args, str):
                        try:
                            parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                        except json.JSONDecodeError:
                            parsed_args = {"raw": raw_args}
                    elif isinstance(raw_args, dict):
                        parsed_args = raw_args
                    else:
                        parsed_args = {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": str(tc.get("id", "toolu_0")),
                            "name": str(fn.get("name", "unknown")),
                            "input": parsed_args,
                        }
                    )
                if len(blocks) == 1 and blocks[0].get("type") == "text":
                    out.append({"role": "assistant", "content": blocks[0]["text"]})
                else:
                    out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": ""}]})
                continue

            # Default user role
            if isinstance(content, str):
                out.append({"role": "user", "content": content})
            elif isinstance(content, list):
                out.append({"role": "user", "content": copy.deepcopy(content)})
            else:
                out.append({"role": "user", "content": str(content)})

        return {"system": "\n\n".join(system_parts), "messages": out}

    @staticmethod
    def anthropic_to_openai(
        messages: Sequence[Dict[str, Any]],
        system: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Convert Anthropic Messages payload into OpenAI Chat Completions messages."""
        out: List[Dict[str, Any]] = []
        if system and system.strip():
            out.append({"role": "system", "content": system.strip()})

        for msg in messages:
            role = str(msg.get("role", "user")).lower()
            content = msg.get("content", "")

            if isinstance(content, str):
                out.append({"role": role, "content": content})
                continue

            if not isinstance(content, list):
                out.append({"role": role, "content": str(content)})
                continue

            if role == "assistant":
                text_parts: List[str] = []
                tool_calls: List[Dict[str, Any]] = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "text":
                        text_parts.append(str(block.get("text", "")))
                    elif btype == "tool_use":
                        tool_calls.append(
                            {
                                "id": str(block.get("id", "call_0")),
                                "type": "function",
                                "function": {
                                    "name": str(block.get("name", "unknown")),
                                    "arguments": json.dumps(block.get("input", {}), ensure_ascii=False),
                                },
                            }
                        )
                entry: Dict[str, Any] = {"role": "assistant", "content": "\n".join(text_parts) if text_parts else None}
                if tool_calls:
                    entry["tool_calls"] = tool_calls
                elif entry["content"] is None:
                    entry["content"] = ""
                out.append(entry)
                continue

            # User message may carry tool_result blocks and/or text blocks
            user_texts: List[str] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "tool_result":
                    raw_res = block.get("content", "")
                    res_str = raw_res if isinstance(raw_res, str) else json.dumps(raw_res, ensure_ascii=False)
                    out.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(block.get("tool_use_id", "call_0")),
                            "content": res_str,
                        }
                    )
                elif btype == "text":
                    user_texts.append(str(block.get("text", "")))
            if user_texts:
                out.append({"role": "user", "content": "\n".join(user_texts)})

        return out


__all__ = ["msg_tokens", "OmniContextGuard", "OmniDialectTranslator"]
