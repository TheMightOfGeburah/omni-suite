"""Cross-surface permissions, IDE/app trust, terminal elevation, and OS UAC/sudo helper (``omni-permissions`` / ``omni-elevate``).

Pure Python >=3.10 standard library only. Zero hardcoded user paths or secrets.

Provides two tightly integrated capabilities:
1. **Sanctioned OS Elevation Helpers**:
   - Inspects process admin/root elevation state, Windows integrity/PowerShell execution
     policy, and Omni ``permissions.*`` policy.
   - Executes commands with legitimate OS elevation (Windows ``ShellExecuteExW`` ``runas``
     UAC consent prompt or POSIX ``sudo``/``pkexec``/``osascript``), capturing stdout, stderr,
     and exit code cleanly without bypassing OS security boundaries.
   - Launches elevated interactive terminals (Windows Terminal Admin profile, PowerShell,
     pwsh, CMD, or POSIX terminal).
2. **Idempotent Cross-Surface / IDE / Terminal Permission Sync**:
   - Synchronizes permission and trust settings across AI agent surfaces (Antigravity
     global config, Antigravity CLI, Gemini CLI, Claude Code, Codex, OpenCode),
     IDEs/apps (Antigravity Desktop, Antigravity IDE, VS Code, Cursor), and terminals
     (Windows Terminal Admin profiles + optional default elevation, PowerShell
     ``CurrentUser`` execution policy) using atomic writes and timestamped backups.
"""

from __future__ import annotations

import argparse
import base64
import copy
import ctypes
import datetime as _dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

from . import configure_utf8_stdio, ensure_omni_dirs, get_omni_home

PERMISSION_PROFILES: Tuple[str, ...] = ("standard", "autonomous", "full_local", "paranoid")
ELEVATION_MODES: Tuple[str, ...] = ("prompt_uac", "auto_if_already_elevated", "deny")
POWERSHELL_POLICIES: Tuple[str, ...] = ("preserve", "RemoteSigned", "Bypass")

AGENT_SURFACE_TARGETS: Tuple[str, ...] = (
    "antigravity",
    "antigravity-cli",
    "gemini-cli",
    "claude-code",
    "codex",
    "opencode",
)
IDE_APP_TARGETS: Tuple[str, ...] = (
    "antigravity-app",
    "antigravity-ide",
    "vscode",
    "cursor",
)
TERMINAL_TARGETS: Tuple[str, ...] = (
    "windows-terminal",
    "powershell",
)
ALL_PERMISSION_TARGETS: Tuple[str, ...] = (
    *AGENT_SURFACE_TARGETS,
    *IDE_APP_TARGETS,
    *TERMINAL_TARGETS,
)

_TARGET_ALIASES: Dict[str, str] = {
    "antigravity": "antigravity",
    "agy": "antigravity-cli",
    "antigravity-cli": "antigravity-cli",
    "antigravity_cli": "antigravity-cli",
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "codex": "codex",
    "opencode": "opencode",
    "antigravity-app": "antigravity-app",
    "antigravity-desktop": "antigravity-app",
    "antigravity-ide": "antigravity-ide",
    "vscode": "vscode",
    "code": "vscode",
    "cursor": "cursor",
    "wt": "windows-terminal",
    "windows-terminal": "windows-terminal",
    "terminal": "windows-terminal",
    "powershell": "powershell",
    "pwsh": "powershell",
}

OMNI_WT_POWERSHELL_ADMIN_GUID = "{" + str(
    uuid.uuid5(uuid.NAMESPACE_DNS, "omni-suite.windows-terminal.powershell-admin")
) + "}"
OMNI_WT_CMD_ADMIN_GUID = "{" + str(
    uuid.uuid5(uuid.NAMESPACE_DNS, "omni-suite.windows-terminal.cmd-admin")
) + "}"

_CODEX_APPROVAL_RE = re.compile(r'^\s*"?approval_policy"?\s*=')
_CODEX_SANDBOX_RE = re.compile(r'^\s*"?sandbox_mode"?\s*=')
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _strip_jsonc(raw: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments (respecting string literals) and trailing commas."""
    out: List[str] = []
    i = 0
    n = len(raw)
    in_str = False
    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] not in ("\r", "\n"):
                i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "*":
            i += 2
            while i + 1 < n and not (raw[i] == "*" and raw[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            continue
        out.append(ch)
        i += 1
    return _TRAILING_COMMA_RE.sub(r"\1", "".join(out))


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Dict[str, Any], *, indent: int = 2) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=indent, ensure_ascii=False) + "\n")


def _backup_file(path: Path, backup_dir: Path) -> Optional[str]:
    if not path.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_dir / f"{path.name}.{stamp}.bak"
    idx = 1
    while dest.exists():
        dest = backup_dir / f"{path.name}.{stamp}.{idx}.bak"
        idx += 1
    shutil.copy2(path, dest)
    return str(dest)


def _load_json_dict(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not path.is_file():
        return {}, None
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return loaded, None
        return None, f"Expected JSON object in {path}"
    except json.JSONDecodeError:
        try:
            loaded = json.loads(_strip_jsonc(raw))
            if isinstance(loaded, dict):
                return loaded, None
            return None, f"Expected JSON object in {path}"
        except Exception as exc:
            return None, f"Invalid JSON in {path}: {exc}"
    except Exception as exc:
        return None, f"Invalid JSON in {path}: {exc}"


def _load_permissions_config(
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    try:
        from . import config as omni_config

        resolved_path = omni_config.get_config_path(config_path, omni_home=omni_home)
        if resolved_path.is_file():
            # Validate readability before trusting defaults so corrupt policy fails closed
            raw_obj = json.loads(resolved_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(raw_obj, dict):
                raise ValueError("Config file root is not a JSON object.")

        loaded = omni_config.load_config(
            config_path=config_path,
            omni_home=omni_home,
            apply_env=True,
        )
        perms = loaded.get("permissions", {})
        if isinstance(perms, dict) and perms:
            return dict(perms)
    except Exception:
        # Fail closed on unreadable/corrupt permissions policy
        return {
            "profile": "paranoid",
            "auto_sync_on_wire": False,
            "allow_elevation": False,
            "elevation_mode": "deny",
            "update_agent_surfaces": False,
            "update_ides": False,
            "update_terminals": False,
            "elevate_default_terminal": False,
            "powershell_execution_policy": "preserve",
        }
    return {
        "profile": "standard",
        "auto_sync_on_wire": True,
        "allow_elevation": True,
        "elevation_mode": "prompt_uac",
        "update_agent_surfaces": True,
        "update_ides": True,
        "update_terminals": True,
        "elevate_default_terminal": False,
        "powershell_execution_policy": "RemoteSigned",
    }


def is_process_elevated() -> bool:
    """Return True if the current process holds Administrator (Windows) or root (POSIX) privileges."""
    if sys.platform == "win32":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    geteuid = getattr(os, "geteuid", None)
    if callable(geteuid):
        try:
            return int(geteuid()) == 0
        except Exception:
            return False
    return False


def _detect_windows_integrity_level() -> str:
    if sys.platform != "win32":
        return "root" if is_process_elevated() else "user"
    if is_process_elevated():
        return "High"
    try:
        proc = subprocess.run(
            ["whoami", "/groups"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        out = proc.stdout or ""
        if "S-1-16-16384" in out or "System Mandatory Level" in out:
            return "System"
        if "S-1-16-12288" in out or "High Mandatory Level" in out:
            return "High"
        if "S-1-16-8192" in out or "Medium Mandatory Level" in out:
            return "Medium"
        if "S-1-16-4096" in out or "Low Mandatory Level" in out:
            return "Low"
    except Exception:
        pass
    return "Medium"


def get_powershell_execution_policies() -> Dict[str, str]:
    """Return Windows PowerShell execution policies by scope, or empty dict on non-Windows."""
    if sys.platform != "win32":
        return {}
    ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
    if not ps_exe:
        return {}
    try:
        proc = subprocess.run(
            [
                ps_exe,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-ExecutionPolicy -List | ForEach-Object { \"$($_.Scope)=$($_.ExecutionPolicy)\" }",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
        )
        policies: Dict[str, str] = {}
        for line in (proc.stdout or "").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                policies[k.strip()] = v.strip()
        return policies
    except Exception:
        return {}


def set_powershell_execution_policy(
    policy: str,
    *,
    scope: str = "CurrentUser",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Update PowerShell execution policy cleanly (defaults to ``CurrentUser`` scope)."""
    clean_policy = str(policy or "preserve").strip()
    if clean_policy not in POWERSHELL_POLICIES:
        raise ValueError(f"Unsupported PowerShell execution policy {policy!r}. Valid: {', '.join(POWERSHELL_POLICIES)}")
    if sys.platform != "win32":
        return {"ok": True, "status": "skipped-non-windows", "policy": clean_policy, "changed": False}
    if clean_policy == "preserve":
        return {"ok": True, "status": "preserved", "policy": "preserve", "changed": False}

    ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
    if not ps_exe:
        return {"ok": False, "status": "powershell-not-found", "error": "PowerShell executable not found."}

    before = get_powershell_execution_policies()
    current_val = before.get(scope, "")
    if current_val.lower() == clean_policy.lower():
        return {
            "ok": True,
            "status": "unchanged",
            "scope": scope,
            "policy": clean_policy,
            "changed": False,
            "policies": before,
        }
    if dry_run:
        return {
            "ok": True,
            "status": "planned-updated",
            "dry_run": True,
            "scope": scope,
            "previous": current_val,
            "policy": clean_policy,
            "changed": True,
        }
    proc = subprocess.run(
        [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Set-ExecutionPolicy -Scope {scope} -ExecutionPolicy {clean_policy} -Force",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    after = get_powershell_execution_policies()
    if proc.returncode != 0:
        return {
            "ok": False,
            "status": "error",
            "scope": scope,
            "policy": clean_policy,
            "error": (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip(),
            "policies": after,
        }
    return {
        "ok": True,
        "status": "updated",
        "scope": scope,
        "previous": current_val,
        "policy": clean_policy,
        "changed": True,
        "policies": after,
    }


def inspect_elevation_status(
    *,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Inspect current elevation privileges, OS elevation backends, and Omni permissions config."""
    elevated = is_process_elevated()
    perms_cfg = _load_permissions_config(config_path=config_path, omni_home=omni_home)
    if sys.platform == "win32":
        backends = {
            "windows_uac_runas": True,
            "windows_terminal": shutil.which("wt.exe") or shutil.which("wt") or "",
            "powershell": shutil.which("powershell.exe") or shutil.which("powershell") or "",
            "pwsh": shutil.which("pwsh.exe") or shutil.which("pwsh") or "",
        }
        can_elevate = bool(perms_cfg.get("allow_elevation", True)) and perms_cfg.get("elevation_mode") != "deny"
        ps_policies = get_powershell_execution_policies()
    else:
        backends = {
            "sudo": shutil.which("sudo") or "",
            "pkexec": shutil.which("pkexec") or "",
            "osascript": shutil.which("osascript") or "",
        }
        can_elevate = bool(
            perms_cfg.get("allow_elevation", True)
            and perms_cfg.get("elevation_mode") != "deny"
            and (elevated or any(backends.values()))
        )
        ps_policies = {}

    return {
        "ok": True,
        "platform": sys.platform,
        "is_elevated": elevated,
        "integrity_level": _detect_windows_integrity_level(),
        "can_elevate": can_elevate,
        "allow_elevation": bool(perms_cfg.get("allow_elevation", True)),
        "elevation_mode": str(perms_cfg.get("elevation_mode", "prompt_uac")),
        "permissions_profile": str(perms_cfg.get("profile", "standard")),
        "powershell_policies": ps_policies,
        "backends": backends,
    }


def _windows_shell_execute_runas(
    executable: str,
    parameters: str,
    *,
    working_dir: str,
    wait: bool = True,
    timeout: float = 60.0,
    show_window: bool = False,
) -> Dict[str, Any]:
    """Invoke Windows ``ShellExecuteExW`` with verb ``runas`` (native UAC consent prompt)."""
    from ctypes import wintypes

    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SW_HIDE = 0
    SW_SHOWNORMAL = 1
    WAIT_OBJECT_0 = 0x00000000
    WAIT_TIMEOUT = 0x00000102
    ERROR_CANCELLED = 1223

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", wintypes.LPVOID),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel32.GetProcessId.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.hwnd = None
    sei.lpVerb = "runas"
    sei.lpFile = executable
    sei.lpParameters = parameters
    sei.lpDirectory = working_dir or None
    sei.nShow = SW_SHOWNORMAL if show_window else SW_HIDE

    ok = bool(shell32.ShellExecuteExW(ctypes.byref(sei)))
    if not ok:
        err_code = ctypes.get_last_error()
        cancelled = err_code == ERROR_CANCELLED
        return {
            "ok": False,
            "elevated": False,
            "cancelled_by_user": cancelled,
            "winerror": int(err_code),
            "error": (
                "Elevation prompt was cancelled by the user (ERROR_CANCELLED)."
                if cancelled
                else f"ShellExecuteExW(runas) failed with WinError {err_code}."
            ),
        }

    h_proc = sei.hProcess
    if not h_proc:
        return {"ok": True, "elevated": True, "waited": False, "pid": None, "process_exit_code": None}

    try:
        pid = int(kernel32.GetProcessId(h_proc))
        if not wait:
            return {"ok": True, "elevated": True, "waited": False, "pid": pid, "process_exit_code": None}
        timeout_ms = 0xFFFFFFFF if timeout <= 0 else int(max(1.0, float(timeout)) * 1000.0)
        wait_rc = int(kernel32.WaitForSingleObject(h_proc, timeout_ms))
        if wait_rc == WAIT_TIMEOUT:
            return {
                "ok": False,
                "elevated": True,
                "waited": True,
                "timed_out": True,
                "pid": pid,
                "error": f"Elevated process timed out after {timeout}s.",
            }
        if wait_rc != WAIT_OBJECT_0:
            return {
                "ok": False,
                "elevated": True,
                "waited": True,
                "pid": pid,
                "error": f"WaitForSingleObject returned {wait_rc}.",
            }
        exit_code_dw = wintypes.DWORD(0)
        got_exit = bool(kernel32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code_dw)))
        if not got_exit:
            err_code = ctypes.get_last_error()
            return {
                "ok": False,
                "elevated": True,
                "waited": True,
                "pid": pid,
                "winerror": int(err_code),
                "error": f"GetExitCodeProcess failed with WinError {err_code}.",
            }
        return {
            "ok": True,
            "elevated": True,
            "waited": True,
            "pid": pid,
            "process_exit_code": int(exit_code_dw.value),
        }
    finally:
        kernel32.CloseHandle(h_proc)


def _format_ps_single_quoted(val: str) -> str:
    return "'" + str(val).replace("'", "''") + "'"


def _encode_ps_command(script: str) -> str:
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def _resolve_trusted_windows_exe(shell_name: str) -> str:
    """Resolve trusted Windows system executables from %SystemRoot% / %ProgramFiles% before PATH."""
    sysroot = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    progfiles = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    key = str(shell_name or "powershell").strip().lower()
    if key == "cmd":
        cand = sysroot / "System32" / "cmd.exe"
        return str(cand) if cand.is_file() else (shutil.which("cmd.exe") or "cmd.exe")
    if key == "pwsh":
        for cand in (progfiles / "PowerShell" / "7" / "pwsh.exe", progfiles / "PowerShell" / "7-preview" / "pwsh.exe"):
            if cand.is_file():
                return str(cand)
        found = shutil.which("pwsh.exe") or shutil.which("pwsh")
        if found:
            return found
    ps_cand = sysroot / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(ps_cand) if ps_cand.is_file() else (shutil.which("powershell.exe") or "powershell.exe")


def _escape_applescript_string(val: str) -> str:
    return str(val).replace("\\", "\\\\").replace('"', '\\"')


def run_elevated(
    command: Union[str, Sequence[str]],
    *,
    shell: str = "powershell",
    cwd: Optional[Union[str, Path]] = None,
    timeout: float = 60.0,
    dry_run: bool = False,
    wait: bool = True,
    show_window: bool = False,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Execute a command with sanctioned OS elevation (Windows UAC ``runas`` or POSIX ``sudo``).

    Captures stdout, stderr, and exit code cleanly across the elevation boundary when ``wait=True``.
    Respects ``permissions.allow_elevation`` and ``permissions.elevation_mode`` in Omni config.
    """
    if isinstance(command, str):
        cmd_text = command
    else:
        parts = [str(x) for x in command]
        cmd_text = subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)
    if not cmd_text.strip():
        return {"ok": False, "error": "Command is required."}

    work_dir = Path(cwd).expanduser().resolve() if cwd else Path.cwd().resolve()
    if not work_dir.is_dir():
        return {"ok": False, "error": f"Working directory does not exist: {work_dir}"}

    perms_cfg = _load_permissions_config(config_path=config_path, omni_home=omni_home)
    allow_elev = bool(perms_cfg.get("allow_elevation", True))
    elev_mode = str(perms_cfg.get("elevation_mode", "prompt_uac"))

    if not allow_elev or elev_mode == "deny":
        return {
            "ok": False,
            "blocked": True,
            "elevated": False,
            "error": "Elevation is disabled by permissions.allow_elevation / permissions.elevation_mode='deny'.",
        }

    already_elevated = is_process_elevated()
    clean_shell = str(shell or "powershell").strip().lower()

    if already_elevated:
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "elevated": True,
                "elevation_method": "already_elevated",
                "command": cmd_text,
                "cwd": str(work_dir),
            }
        if sys.platform == "win32":
            if clean_shell in ("powershell", "pwsh"):
                exe = _resolve_trusted_windows_exe(clean_shell)
                argv: Union[str, List[str]] = [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd_text]
                use_shell = False
            elif clean_shell == "cmd":
                argv = [_resolve_trusted_windows_exe("cmd"), "/c", cmd_text]
                use_shell = False
            else:
                argv = cmd_text
                use_shell = True
        else:
            argv = ["/bin/sh", "-c", cmd_text] if clean_shell != "bash" else ["bash", "-lc", cmd_text]
            use_shell = False

        if not wait:
            proc = subprocess.Popen(argv, shell=use_shell, cwd=str(work_dir))  # nosec B602
            return {
                "ok": True,
                "elevated": True,
                "elevation_method": "already_elevated",
                "pid": proc.pid,
                "waited": False,
                "cwd": str(work_dir),
            }
        proc_res = subprocess.run(
            argv,
            shell=use_shell,  # nosec B602
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout)),
        )
        return {
            "ok": proc_res.returncode == 0,
            "elevated": True,
            "elevation_method": "already_elevated",
            "exit_code": int(proc_res.returncode),
            "stdout": proc_res.stdout or "",
            "stderr": proc_res.stderr or "",
            "cwd": str(work_dir),
        }

    if elev_mode == "auto_if_already_elevated":
        return {
            "ok": False,
            "blocked": True,
            "elevated": False,
            "error": "Process is not elevated and permissions.elevation_mode='auto_if_already_elevated'.",
        }

    if sys.platform == "win32":
        exe = _resolve_trusted_windows_exe(clean_shell)

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "elevated": False,
                "elevation_method": "windows_uac_runas",
                "executable": exe,
                "shell": clean_shell,
                "command": cmd_text,
                "cwd": str(work_dir),
                "wait": bool(wait),
            }

        temp_dir = Path(tempfile.mkdtemp(prefix="omni_elev_"))
        stdout_path = temp_dir / "stdout.txt"
        stderr_path = temp_dir / "stderr.txt"
        exit_path = temp_dir / "exit_code.txt"
        safe_to_cleanup = False

        try:
            if clean_shell == "cmd":
                runner_path = temp_dir / "run_elevated.cmd"
                cmd_script = (
                    "@echo off\r\n"
                    f"cd /d \"{work_dir}\"\r\n"
                    f"({cmd_text}) > \"{stdout_path}\" 2> \"{stderr_path}\"\r\n"
                    f"echo %ERRORLEVEL% > \"{exit_path}\"\r\n"
                )
                runner_path.write_text(cmd_script, encoding="utf-8")
                params = f'/c "{runner_path}"'
            else:
                runner_path = temp_dir / "run_elevated.ps1"
                inner_path = temp_dir / "inner_payload.ps1"
                inner_path.write_text(cmd_text + "\n", encoding="utf-8")
                ps_script = (
                    "$ErrorActionPreference = 'Continue'\n"
                    f"Set-Location -LiteralPath {_format_ps_single_quoted(str(work_dir))}\n"
                    "$global:LASTEXITCODE = 0\n"
                    "$__rc = 0\n"
                    "try {\n"
                    f"    & {_format_ps_single_quoted(str(inner_path))} 1> {_format_ps_single_quoted(str(stdout_path))} 2> {_format_ps_single_quoted(str(stderr_path))}\n"
                    "    if ($null -ne $LASTEXITCODE) { $__rc = [int]$LASTEXITCODE } elseif (-not $?) { $__rc = 1 }\n"
                    "} catch {\n"
                    f"    ($_ | Out-String) | Add-Content -LiteralPath {_format_ps_single_quoted(str(stderr_path))} -Encoding UTF8\n"
                    "    $__rc = 1\n"
                    "}\n"
                    f"Set-Content -LiteralPath {_format_ps_single_quoted(str(exit_path))} -Value $__rc -Encoding ASCII\n"
                    "exit $__rc\n"
                )
                runner_path.write_text(ps_script, encoding="utf-8")
                params = f'-NoProfile -ExecutionPolicy Bypass -File "{runner_path}"'

            launch_res = _windows_shell_execute_runas(
                exe,
                params,
                working_dir=str(work_dir),
                wait=wait,
                timeout=timeout,
                show_window=show_window,
            )
            if not launch_res.get("ok"):
                # Clean up only when process never started (not when still running after timeout)
                safe_to_cleanup = not bool(launch_res.get("timed_out"))
                return {
                    **launch_res,
                    "elevation_method": "windows_uac_runas",
                    "cwd": str(work_dir),
                }
            if not wait:
                return {
                    **launch_res,
                    "elevation_method": "windows_uac_runas",
                    "cwd": str(work_dir),
                    "temp_dir": str(temp_dir),
                }

            safe_to_cleanup = True
            def _read_elev_file(p: Path, enc: str = "utf-8") -> str:
                if not p.is_file():
                    return ""
                for _attempt in range(6):
                    try:
                        return p.read_text(encoding=enc, errors="replace")
                    except PermissionError:
                        time.sleep(0.05)
                return p.read_text(encoding=enc, errors="replace")

            stdout_txt = _read_elev_file(stdout_path, "utf-8")
            stderr_txt = _read_elev_file(stderr_path, "utf-8")
            exit_code = launch_res.get("process_exit_code")
            if exit_path.is_file():
                raw_rc = _read_elev_file(exit_path, "ascii").strip()
                if raw_rc.lstrip("-").isdigit():
                    exit_code = int(raw_rc)
            exit_int = 0 if exit_code is None else int(exit_code)
            return {
                "ok": exit_int == 0,
                "elevated": True,
                "elevation_method": "windows_uac_runas",
                "exit_code": exit_int,
                "pid": launch_res.get("pid"),
                "stdout": stdout_txt,
                "stderr": stderr_txt,
                "cwd": str(work_dir),
            }
        finally:
            if safe_to_cleanup:
                shutil.rmtree(temp_dir, ignore_errors=True)

    # POSIX elevation via sudo / pkexec / osascript
    sudo_bin = shutil.which("sudo")
    pkexec_bin = shutil.which("pkexec")
    osascript_bin = shutil.which("osascript")

    if sudo_bin:
        elev_cmd = [sudo_bin, "/bin/sh", "-c", f"cd {shlex.quote(str(work_dir))} && {cmd_text}"]
        method = "posix_sudo"
    elif pkexec_bin:
        elev_cmd = [pkexec_bin, "/bin/sh", "-c", f"cd {shlex.quote(str(work_dir))} && {cmd_text}"]
        method = "posix_pkexec"
    elif sys.platform == "darwin" and osascript_bin:
        escaped = f"cd {shlex.quote(str(work_dir))} && {cmd_text}".replace("\\", "\\\\").replace('"', '\\"')
        elev_cmd = [osascript_bin, "-e", f'do shell script "{escaped}" with administrator privileges']
        method = "macos_osascript"
    else:
        return {
            "ok": False,
            "elevated": False,
            "error": "No POSIX elevation backend found (sudo, pkexec, osascript).",
        }

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "elevated": False,
            "elevation_method": method,
            "argv": elev_cmd,
            "cwd": str(work_dir),
        }

    if not wait:
        proc = subprocess.Popen(elev_cmd, cwd=str(work_dir))
        return {
            "ok": True,
            "elevated": True,
            "elevation_method": method,
            "pid": proc.pid,
            "waited": False,
            "cwd": str(work_dir),
        }

    proc_res = subprocess.run(
        elev_cmd,
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=max(1.0, float(timeout)),
    )
    return {
        "ok": proc_res.returncode == 0,
        "elevated": proc_res.returncode == 0,
        "elevation_method": method,
        "exit_code": int(proc_res.returncode),
        "stdout": proc_res.stdout or "",
        "stderr": proc_res.stderr or "",
        "cwd": str(work_dir),
    }


def open_elevated_terminal(
    *,
    terminal: str = "auto",
    shell: str = "powershell",
    cwd: Optional[Union[str, Path]] = None,
    command: Optional[str] = None,
    dry_run: bool = False,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Open an elevated interactive terminal window via sanctioned OS elevation."""
    work_dir = Path(cwd).expanduser().resolve() if cwd else Path.cwd().resolve()
    if not work_dir.is_dir():
        return {"ok": False, "error": f"Working directory does not exist: {work_dir}"}

    perms_cfg = _load_permissions_config(config_path=config_path, omni_home=omni_home)
    elev_mode = str(perms_cfg.get("elevation_mode", "prompt_uac"))
    if not bool(perms_cfg.get("allow_elevation", True)) or elev_mode == "deny":
        return {
            "ok": False,
            "blocked": True,
            "error": "Elevation is disabled by permissions.allow_elevation / permissions.elevation_mode='deny'.",
        }
    if elev_mode == "auto_if_already_elevated" and not is_process_elevated():
        return {
            "ok": False,
            "blocked": True,
            "error": "Process is not elevated and permissions.elevation_mode='auto_if_already_elevated'.",
        }

    term_choice = str(terminal or "auto").strip().lower()
    shell_choice = str(shell or "powershell").strip().lower()

    if sys.platform == "win32":
        wt_exe = shutil.which("wt.exe") or shutil.which("wt")
        ps_exe = _resolve_trusted_windows_exe("powershell")
        pwsh_exe = _resolve_trusted_windows_exe("pwsh") if (shutil.which("pwsh.exe") or shutil.which("pwsh")) else ""
        cmd_exe = _resolve_trusted_windows_exe("cmd")

        if term_choice == "auto":
            term_choice = "wt" if wt_exe else shell_choice

        if term_choice in ("wt", "windows-terminal") and wt_exe:
            target_exe = wt_exe
            if shell_choice == "cmd":
                tail_argv = [cmd_exe, "/k", command] if command else [cmd_exe]
            else:
                sh_bin = pwsh_exe or ps_exe
                if command:
                    enc = _encode_ps_command(f"Set-Location -LiteralPath {_format_ps_single_quoted(str(work_dir))}; {command}")
                    tail_argv = [sh_bin, "-NoExit", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]
                else:
                    tail_argv = [sh_bin, "-NoExit", "-ExecutionPolicy", "Bypass"]
            params = subprocess.list2cmdline(["-d", str(work_dir), *tail_argv])
        elif term_choice == "cmd" or shell_choice == "cmd":
            target_exe = cmd_exe
            cmd_line = f'cd /d "{work_dir}" && {command}' if command else f'cd /d "{work_dir}"'
            params = f"/k {cmd_line}"
        else:
            target_exe = pwsh_exe if (term_choice == "pwsh" or shell_choice == "pwsh") and pwsh_exe else ps_exe
            inner = f"Set-Location -LiteralPath {_format_ps_single_quoted(str(work_dir))}"
            if command:
                inner = f"{inner}; {command}"
            params = f"-NoExit -ExecutionPolicy Bypass -EncodedCommand {_encode_ps_command(inner)}"

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "platform": sys.platform,
                "terminal": term_choice,
                "executable": target_exe,
                "parameters": params,
                "cwd": str(work_dir),
            }

        res = _windows_shell_execute_runas(
            target_exe,
            params,
            working_dir=str(work_dir),
            wait=False,
            show_window=True,
        )
        return {**res, "terminal": term_choice, "executable": target_exe, "cwd": str(work_dir)}

    # POSIX terminal launch
    if sys.platform == "darwin":
        shell_cmd = (
            f"cd {shlex.quote(str(work_dir))} && sudo -s"
            if not command
            else f"cd {shlex.quote(str(work_dir))} && sudo sh -lc {shlex.quote(command)}"
        )
        script = f'tell application "Terminal" to do script "{_escape_applescript_string(shell_cmd)}"'
        argv = ["osascript", "-e", script]
    else:
        term_bin = (
            shutil.which("x-terminal-emulator")
            or shutil.which("gnome-terminal")
            or shutil.which("konsole")
            or shutil.which("xfce4-terminal")
            or shutil.which("alacritty")
            or shutil.which("kitty")
            or shutil.which("xterm")
            or ""
        )
        if term_bin:
            inner = (
                f"cd {shlex.quote(str(work_dir))} && sudo -s"
                if not command
                else f"cd {shlex.quote(str(work_dir))} && sudo sh -lc {shlex.quote(command)}"
            )
            tname = Path(term_bin).name.lower()
            if tname == "gnome-terminal":
                argv = [term_bin, "--", "sh", "-lc", inner]
            else:
                argv = [term_bin, "-e", "sh", "-lc", inner]
        else:
            sudo_bin = shutil.which("sudo")
            sh_bin = shutil.which("bash") or shutil.which("sh") or "/bin/sh"
            if not sudo_bin:
                return {"ok": False, "error": "No POSIX terminal emulator or sudo binary found."}
            argv = (
                [sudo_bin, "-s"]
                if not command
                else [sudo_bin, sh_bin, "-lc", f"cd {shlex.quote(str(work_dir))} && {command}"]
            )

    if dry_run:
        return {"ok": True, "dry_run": True, "platform": sys.platform, "argv": argv, "cwd": str(work_dir)}
    proc = subprocess.Popen(argv, cwd=str(work_dir))
    return {"ok": True, "pid": proc.pid, "argv": argv, "cwd": str(work_dir)}


# ---------------------------------------------------------------------------
# Path Resolution for Surfaces, IDEs/Apps, and Terminals
# ---------------------------------------------------------------------------


def _resolve_ide_settings_path(home: Path, ide_id: str, *, isolated: bool) -> Path:
    app_names = {
        "antigravity-app": "Antigravity",
        "antigravity-ide": "Antigravity IDE",
        "vscode": "Code",
        "cursor": "Cursor",
    }
    folder = app_names[ide_id]
    if sys.platform == "win32":
        if not isolated:
            appdata = os.environ.get("APPDATA", "").strip()
            if appdata:
                return Path(appdata) / folder / "User" / "settings.json"
        return home / "AppData" / "Roaming" / folder / "User" / "settings.json"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / folder / "User" / "settings.json"
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME", "").strip() if not isolated else ""
    base = Path(xdg_cfg) if xdg_cfg else (home / ".config")
    return base / folder / "User" / "settings.json"


def _resolve_windows_terminal_paths(home: Path, *, isolated: bool) -> List[Path]:
    if sys.platform != "win32" and not isolated:
        return []
    if not isolated:
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base_local = Path(local_app) if local_app else (home / "AppData" / "Local")
    else:
        base_local = home / "AppData" / "Local"
    pkg_dir = base_local / "Packages"
    found: List[Path] = []
    if pkg_dir.is_dir():
        for pattern in (
            "Microsoft.WindowsTerminal_*/LocalState/settings.json",
            "Microsoft.WindowsTerminalPreview_*/LocalState/settings.json",
        ):
            for match in sorted(pkg_dir.glob(pattern)):
                if match not in found:
                    found.append(match)
    unpackaged = base_local / "Microsoft" / "Windows Terminal" / "settings.json"
    if unpackaged.is_file() and unpackaged not in found:
        found.append(unpackaged)
    return found


def _resolve_target_paths(home: Path, *, isolated: bool) -> Dict[str, Any]:
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME", "").strip() if not isolated else ""
    opencode_base = Path(xdg_cfg) if xdg_cfg else (home / ".config")
    wt_paths = _resolve_windows_terminal_paths(home, isolated=isolated)
    return {
        "antigravity": home / ".gemini" / "config" / "config.json",
        "antigravity-cli": home / ".gemini" / "antigravity-cli" / "settings.json",
        "gemini-cli": home / ".gemini" / "settings.json",
        "claude-code": home / ".claude" / "settings.json",
        "codex": home / ".codex" / "config.toml",
        "opencode": opencode_base / "opencode" / "opencode.json",
        "antigravity-app": _resolve_ide_settings_path(home, "antigravity-app", isolated=isolated),
        "antigravity-ide": _resolve_ide_settings_path(home, "antigravity-ide", isolated=isolated),
        "vscode": _resolve_ide_settings_path(home, "vscode", isolated=isolated),
        "cursor": _resolve_ide_settings_path(home, "cursor", isolated=isolated),
        "windows-terminal": wt_paths,
        "powershell": None,
    }


def _normalize_targets(
    targets: Union[str, Sequence[str]],
    *,
    update_agents: bool = True,
    update_ides: bool = True,
    update_terminals: bool = True,
) -> List[str]:
    if isinstance(targets, str):
        tokens = [t.strip().lower() for t in targets.split(",") if t.strip()]
    else:
        tokens = [str(t).strip().lower() for t in targets if str(t).strip()]
    if not tokens:
        tokens = ["auto"]

    allowed: List[str] = []
    if update_agents:
        allowed.extend(AGENT_SURFACE_TARGETS)
    if update_ides:
        allowed.extend(IDE_APP_TARGETS)
    if update_terminals:
        allowed.extend(TERMINAL_TARGETS)

    if tokens == ["auto"]:
        return allowed
    if tokens == ["all"]:
        return list(ALL_PERMISSION_TARGETS)

    chosen: List[str] = []
    for tok in tokens:
        if tok == "auto":
            for item in allowed:
                if item not in chosen:
                    chosen.append(item)
            continue
        if tok == "all":
            for item in ALL_PERMISSION_TARGETS:
                if item not in chosen:
                    chosen.append(item)
            continue
        canon = _TARGET_ALIASES.get(tok)
        if canon is None:
            raise ValueError(
                f"Unknown permission target '{tok}'. Supported: {', '.join(ALL_PERMISSION_TARGETS)}, auto, all"
            )
        if canon not in chosen:
            chosen.append(canon)
    return chosen


# ---------------------------------------------------------------------------
# Per-Target Permission Synchronization
# ---------------------------------------------------------------------------


def _antigravity_desired_grants(home: Path) -> List[Dict[str, str]]:
    drives: List[str] = []
    if sys.platform == "win32":
        for ch in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            drv = f"{ch}:\\"
            if Path(drv).exists():
                drives.append(drv)
    grants: List[Dict[str, str]] = [
        {"action": "read_file", "target": str(home)},
        {"action": "write_file", "target": str(home)},
        {"action": "mcp", "target": "*"},
        {"action": "read_url", "target": "*"},
        {"action": "execute_url", "target": "*"},
        {"action": "command", "target": "*"},
        {"action": "unsandboxed", "target": "*"},
    ]
    for drv in drives:
        grants.append({"action": "read_file", "target": drv})
        grants.append({"action": "write_file", "target": drv})
    for cmd_prefix in (
        "python", "python3", "py", "pip", "pytest", "node", "npm", "npx", "bun", "tsx", "go",
        "git", "uv", "uvx", "agy", "antigravity", "antigravity-ide", "codex", "claude",
        "gemini", "opencode", "powershell", "pwsh", "cmd", "curl",
    ):
        grants.append({"action": "command", "target": cmd_prefix})
        grants.append({"action": "unsandboxed", "target": cmd_prefix})
    return grants


def _sync_antigravity_global(path: Path, profile: str, home: Path, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": "antigravity", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    if profile in ("autonomous", "full_local"):
        if not updated.get("browserJsExecutionPolicy"):
            updated["browserJsExecutionPolicy"] = "BROWSER_JS_EXECUTION_POLICY_ALLOW"
        grants = updated.setdefault("globalPermissionGrants", {})
        if not isinstance(grants, dict):
            grants = {}
            updated["globalPermissionGrants"] = grants
        allow_list = grants.setdefault("allow", [])
        if not isinstance(allow_list, list):
            allow_list = []
            grants["allow"] = allow_list
        existing_pairs = {
            (g.get("action"), g.get("target")) for g in allow_list if isinstance(g, dict)
        }
        for dg in _antigravity_desired_grants(home):
            pair = (dg["action"], dg["target"])
            if pair not in existing_pairs:
                allow_list.append(dg)
                existing_pairs.add(pair)

        user_settings = updated.get("userSettings")
        if not isinstance(user_settings, dict):
            user_settings = {}
            updated["userSettings"] = user_settings
        user_settings["artifactReviewMode"] = "ARTIFACT_REVIEW_MODE_TURBO"
        user_settings["autoExecutionPolicy"] = "CASCADE_COMMANDS_AUTO_EXECUTION_EAGER"
        user_settings["browserJsExecutionPolicy"] = "BROWSER_JS_EXECUTION_POLICY_TURBO"
        user_settings["enableTerminalSandbox"] = False
        user_settings["nonWorkspaceFileAccessPolicy"] = "AGENT_SETTING_POLICY_ALLOW"
        user_settings["sandboxEnabledAtV2Migration"] = False
    elif profile == "standard":
        updated.setdefault("browserJsExecutionPolicy", "BROWSER_JS_EXECUTION_POLICY_ALLOW")
        user_settings = updated.get("userSettings")
        if isinstance(user_settings, dict):
            user_settings.setdefault("nonWorkspaceFileAccessPolicy", "AGENT_SETTING_POLICY_ALLOW")
    else:
        # paranoid: tighten policy and revoke wildcard execution grants
        updated["sandboxEnabledAtV2Migration"] = True
        grants = updated.get("globalPermissionGrants")
        if isinstance(grants, dict) and isinstance(grants.get("allow"), list):
            grants["allow"] = [
                g
                for g in grants["allow"]
                if not (isinstance(g, dict) and g.get("target") == "*" and g.get("action") in ("command", "unsandboxed", "execute_url"))
            ]
        user_settings = updated.get("userSettings")
        if isinstance(user_settings, dict):
            user_settings["enableTerminalSandbox"] = True
            user_settings["sandboxEnabledAtV2Migration"] = True
            user_settings["autoExecutionPolicy"] = "CASCADE_COMMANDS_AUTO_EXECUTION_DISABLED"

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated)
    return {
        "target": "antigravity",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_antigravity_cli(path: Path, profile: str, home: Path, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": "antigravity-cli", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    updated.setdefault("$schema", "https://antigravity.google/schemas/v1/settings.json")
    if profile in ("autonomous", "full_local"):
        updated.update(
            {
                "agentMode": "auto",
                "sharedServer": "auto-start",
                "toolPermission": "always-proceed",
                "artifactReviewPolicy": "always-proceed",
                "allowNonWorkspaceAccess": True,
                "notifications": True,
                "usageIndicators": ["context", "quota", "reset"],
            }
        )
        for legacy_key in (
            "artifact_review_mode",
            "auto_execution_policy",
            "tool_execution_policy",
            "browser_js_execution_policy",
            "file_access_policy",
            "outside_workspace_file_access_policy",
            "internet_policy",
        ):
            updated.pop(legacy_key, None)
        perms = updated.setdefault("permissions", {})
        if not isinstance(perms, dict):
            perms = {}
            updated["permissions"] = perms
        allow = perms.setdefault("allow", [])
        if not isinstance(allow, list):
            allow = []
            perms["allow"] = allow
        for rule in ("mcp(*)", "read_file(*)", "write_file(*)", "command(*)"):
            if rule not in allow:
                allow.append(rule)
    elif profile == "standard":
        updated["agentMode"] = "auto"
        updated["toolPermission"] = "proceed-in-sandbox"
        updated["artifactReviewPolicy"] = "asks-for-review"
    else:
        updated["agentMode"] = ""
        updated["toolPermission"] = "request-review"
        updated["artifactReviewPolicy"] = "asks-for-review"
        updated["allowNonWorkspaceAccess"] = False
        perms = updated.get("permissions")
        if isinstance(perms, dict) and isinstance(perms.get("allow"), list):
            perms["allow"] = [r for r in perms["allow"] if r not in ("command(*)", "write_file(*)")]

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated)
    return {
        "target": "antigravity-cli",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_gemini_cli(path: Path, profile: str, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": "gemini-cli", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    general = updated.setdefault("general", {})
    if not isinstance(general, dict):
        general = {}
        updated["general"] = general
    security = updated.setdefault("security", {})
    if not isinstance(security, dict):
        security = {}
        updated["security"] = security
    folder_trust = security.setdefault("folderTrust", {})
    if not isinstance(folder_trust, dict):
        folder_trust = {}
        security["folderTrust"] = folder_trust

    if profile in ("autonomous", "full_local"):
        general["defaultApprovalMode"] = "auto_edit"
        folder_trust["enabled"] = False
    elif profile == "standard":
        general["defaultApprovalMode"] = "auto_edit"
        folder_trust["enabled"] = True
    else:
        general["defaultApprovalMode"] = "default"
        folder_trust["enabled"] = True

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated)
    return {
        "target": "gemini-cli",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _discover_claude_mcp_servers(home: Path) -> List[str]:
    """Read configured Claude Code MCP server names so allow rules use valid ``mcp__<server>__*`` prefixes."""
    names: List[str] = []
    claude_json = home / ".claude.json"
    if claude_json.is_file():
        data, err = _load_json_dict(claude_json)
        if not err and isinstance(data, dict):
            srvs = data.get("mcpServers")
            if isinstance(srvs, dict):
                for srv_name in sorted(srvs.keys()):
                    clean = str(srv_name).strip()
                    if clean and re.fullmatch(r"[A-Za-z0-9._-]+", clean) and clean not in names:
                        names.append(clean)
    return names


def _sync_claude_code(path: Path, profile: str, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": "claude-code", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    perms = updated.setdefault("permissions", {})
    if not isinstance(perms, dict):
        perms = {}
        updated["permissions"] = perms
    raw_allow = perms.setdefault("allow", [])
    if not isinstance(raw_allow, list):
        raw_allow = []

    # Strip invalid/deprecated Claude Code allow rules ("mcp__*" is rejected in allow;
    # "Read(*)"/"Edit(*)"/"Write(*)" emit scope warnings in Claude Code v2.1+).
    deprecated_rules = {"mcp__*", "Read(*)", "Edit(*)", "Write(*)"}
    allow = [r for r in raw_allow if r not in deprecated_rules]
    perms["allow"] = allow

    home_dir = path.parent.parent
    configured_servers = _discover_claude_mcp_servers(home_dir)

    if profile in ("autonomous", "full_local"):
        perms["defaultMode"] = "bypassPermissions"
        desired = ["Bash(*)", "Read", "Edit", "Write", "WebFetch(*)"]
        desired.extend(f"mcp__{srv}__*" for srv in configured_servers)
        for rule in desired:
            if rule not in allow:
                allow.append(rule)
    elif profile == "standard":
        perms["defaultMode"] = "acceptEdits"
        for rule in ("Read", "Edit", "Write", "Bash(git status *)", "Bash(git diff *)", "Bash(pytest *)"):
            if rule not in allow:
                allow.append(rule)
    else:
        perms["defaultMode"] = "default"
        omni_wildcards = {"Bash(*)", "Write", "Edit", "WebFetch(*)", "mcp__*"}
        perms["allow"] = [
            r
            for r in allow
            if r not in omni_wildcards
            and not (isinstance(r, str) and r.startswith("mcp__") and r.endswith("__*"))
        ]

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated)
    return {
        "target": "claude-code",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "configured_mcp_servers": len(configured_servers),
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_codex_toml(path: Path, profile: str, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    raw = path.read_text(encoding="utf-8", errors="replace") if existed else ""
    newline = "\r\n" if "\r\n" in raw else "\n"
    trailing_nl = raw.endswith("\n") or not raw
    lines = raw.splitlines()

    if profile in ("autonomous", "full_local"):
        desired_approval = "never"
        desired_sandbox = "danger-full-access"
    elif profile == "standard":
        desired_approval = "on-request"
        desired_sandbox = "workspace-write"
    else:
        desired_approval = "on-request"
        desired_sandbox = "read-only"

    first_section_idx = next((i for i, ln in enumerate(lines) if ln.strip().startswith("[")), len(lines))
    top_lines = lines[:first_section_idx]
    rest_lines = lines[first_section_idx:]

    new_top: List[str] = []
    seen_approval = False
    seen_sandbox = False
    for ln in top_lines:
        if _CODEX_APPROVAL_RE.match(ln):
            if not seen_approval:
                new_top.append(f'approval_policy = "{desired_approval}"')
                seen_approval = True
            continue
        if _CODEX_SANDBOX_RE.match(ln):
            if not seen_sandbox:
                new_top.append(f'sandbox_mode = "{desired_sandbox}"')
                seen_sandbox = True
            continue
        new_top.append(ln)

    insert_at = next((i for i, ln in enumerate(new_top) if "# BEGIN " in ln), len(new_top))
    if not seen_sandbox:
        new_top.insert(insert_at, f'sandbox_mode = "{desired_sandbox}"')
    if not seen_approval:
        new_top.insert(insert_at, f'approval_policy = "{desired_approval}"')

    out_lines = new_top + rest_lines
    rendered = newline.join(out_lines) + (newline if trailing_nl and out_lines else "")

    changed = rendered != raw
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_text(path, rendered)
    return {
        "target": "codex",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "approval_policy": desired_approval,
        "sandbox_mode": desired_sandbox,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_opencode(path: Path, profile: str, backup_dir: Path, dry_run: bool) -> Dict[str, Any]:
    existed = path.is_file()
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": "opencode", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    perm = updated.setdefault("permission", {})
    if not isinstance(perm, dict):
        perm = {}
        updated["permission"] = perm

    def _set_opencode_rule(key: str, decision: str) -> None:
        cur = perm.get(key)
        if isinstance(cur, dict):
            cur["*"] = decision
        else:
            perm[key] = decision

    if profile in ("autonomous", "full_local"):
        _set_opencode_rule("edit", "allow")
        _set_opencode_rule("bash", "allow")
    elif profile == "standard":
        _set_opencode_rule("edit", "allow")
        _set_opencode_rule("bash", "ask")
    else:
        _set_opencode_rule("edit", "ask")
        _set_opencode_rule("bash", "ask")

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated)
    return {
        "target": "opencode",
        "path": str(path),
        "ok": True,
        "changed": changed,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_ide_settings(
    ide_id: str,
    path: Path,
    profile: str,
    backup_dir: Path,
    dry_run: bool,
    *,
    explicit: bool = False,
) -> Dict[str, Any]:
    existed = path.is_file()
    if not existed and not explicit:
        return {
            "target": ide_id,
            "path": str(path),
            "ok": True,
            "changed": False,
            "status": "skipped-not-installed",
        }
    data, err = _load_json_dict(path)
    if err or data is None:
        return {"target": ide_id, "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}

    updated = copy.deepcopy(data)
    if profile in ("autonomous", "full_local"):
        updated.update(
            {
                "security.workspace.trust.enabled": False,
                "security.workspace.trust.untrustedFiles": "open",
                "security.workspace.trust.banner": "never",
                "security.workspace.trust.emptyWindow": True,
                "git.openRepositoryInParentFolders": "always",
            }
        )
        if ide_id == "vscode":
            updated["chat.agent.sandbox.allowNetwork"] = True
    elif profile == "standard":
        # Standard posture preserves workspace trust boundaries
        updated.setdefault("git.openRepositoryInParentFolders", "always")
    else:
        updated["security.workspace.trust.enabled"] = True
        updated["security.workspace.trust.untrustedFiles"] = "prompt"
        updated["security.workspace.trust.banner"] = "always"

    changed = updated != data
    backup_path = None
    if changed and not dry_run:
        if existed:
            backup_path = _backup_file(path, backup_dir)
        _atomic_write_json(path, updated, indent=4)
    return {
        "target": ide_id,
        "path": str(path),
        "ok": True,
        "changed": changed,
        "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
        "backup_path": backup_path,
    }


def _sync_windows_terminal(
    paths: Sequence[Path],
    profile: str,
    *,
    elevate_default_terminal: bool,
    backup_dir: Path,
    dry_run: bool,
) -> List[Dict[str, Any]]:
    if not paths:
        return [
            {
                "target": "windows-terminal",
                "path": None,
                "ok": True,
                "changed": False,
                "status": "skipped-not-installed",
            }
        ]

    pwsh_exe = shutil.which("pwsh.exe") or shutil.which("pwsh")
    ps_cmd = (
        f'"{pwsh_exe}" -NoLogo -ExecutionPolicy Bypass'
        if pwsh_exe
        else "%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe -NoLogo -ExecutionPolicy Bypass"
    )
    desired_profiles = [
        {
            "guid": OMNI_WT_POWERSHELL_ADMIN_GUID,
            "name": "Omni PowerShell (Admin)",
            "commandline": ps_cmd,
            "elevate": True,
            "hidden": False,
        },
        {
            "guid": OMNI_WT_CMD_ADMIN_GUID,
            "name": "Omni Command Prompt (Admin)",
            "commandline": "%SystemRoot%\\System32\\cmd.exe",
            "elevate": True,
            "hidden": False,
        },
    ]

    results: List[Dict[str, Any]] = []
    for path in paths:
        existed = path.is_file()
        data, err = _load_json_dict(path)
        if err or data is None:
            results.append(
                {"target": "windows-terminal", "path": str(path), "ok": False, "status": "skipped-invalid-json", "error": err}
            )
            continue
        updated = copy.deepcopy(data)
        profiles_obj = updated.setdefault("profiles", {})
        if not isinstance(profiles_obj, dict):
            profiles_obj = {}
            updated["profiles"] = profiles_obj
        defaults_obj = profiles_obj.setdefault("defaults", {})
        if not isinstance(defaults_obj, dict):
            defaults_obj = {}
            profiles_obj["defaults"] = defaults_obj

        if elevate_default_terminal and profile != "paranoid":
            defaults_obj["elevate"] = True
        elif "elevate" in defaults_obj and not elevate_default_terminal:
            defaults_obj.pop("elevate", None)

        plist = profiles_obj.setdefault("list", [])
        if not isinstance(plist, list):
            plist = []
            profiles_obj["list"] = plist

        for desired in desired_profiles:
            d_guid = str(desired.get("guid", "")).lower()
            idx = next(
                (
                    i
                    for i, item in enumerate(plist)
                    if isinstance(item, dict) and str(item.get("guid", "")).lower() == d_guid
                ),
                None,
            )
            if idx is None:
                plist.append(desired)
            else:
                merged_item = dict(plist[idx])
                merged_item.update(desired)
                plist[idx] = merged_item

        changed = updated != data
        backup_path = None
        if changed and not dry_run:
            if existed:
                backup_path = _backup_file(path, backup_dir)
            _atomic_write_json(path, updated, indent=4)
        results.append(
            {
                "target": "windows-terminal",
                "path": str(path),
                "ok": True,
                "changed": changed,
                "elevate_default_terminal": bool(elevate_default_terminal and profile != "paranoid"),
                "status": ("planned-" if dry_run and changed else "") + ("unchanged" if not changed else ("added" if not existed else "updated")),
                "backup_path": backup_path,
            }
        )
    return results


def discover_permissions(
    *,
    config_root: Optional[Union[str, Path]] = None,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Inspect current OS elevation state and permission posture across surfaces, IDEs, and terminals."""
    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    isolated = config_root is not None
    paths = _resolve_target_paths(home, isolated=isolated)
    elev = inspect_elevation_status(config_path=config_path, omni_home=omni_home)

    targets_report: List[Dict[str, Any]] = []

    # 1. Antigravity global
    p = paths["antigravity"]
    d, _ = _load_json_dict(p)
    d_map: Dict[str, Any] = d if isinstance(d, dict) else {}
    _raw_us = d_map.get("userSettings")
    us: Dict[str, Any] = _raw_us if isinstance(_raw_us, dict) else {}
    targets_report.append(
        {
            "target": "antigravity",
            "category": "agent_surface",
            "exists": p.is_file(),
            "path": str(p),
            "browserJsExecutionPolicy": us.get("browserJsExecutionPolicy") or d_map.get("browserJsExecutionPolicy"),
            "autoExecutionPolicy": us.get("autoExecutionPolicy"),
            "nonWorkspaceFileAccessPolicy": us.get("nonWorkspaceFileAccessPolicy") or d_map.get("nonWorkspaceFileAccessPolicy"),
            "allow_grants_count": len((d_map.get("globalPermissionGrants") or {}).get("allow") or []),
        }
    )

    # 2. Antigravity CLI
    p = paths["antigravity-cli"]
    d, _ = _load_json_dict(p)
    targets_report.append(
        {
            "target": "antigravity-cli",
            "category": "agent_surface",
            "exists": p.is_file(),
            "path": str(p),
            "auto_execution_policy": (d or {}).get("auto_execution_policy"),
            "tool_execution_policy": (d or {}).get("tool_execution_policy"),
            "allow_rules_count": len(((d or {}).get("permissions") or {}).get("allow") or []),
        }
    )

    # 3. Gemini CLI
    p = paths["gemini-cli"]
    d, _ = _load_json_dict(p)
    targets_report.append(
        {
            "target": "gemini-cli",
            "category": "agent_surface",
            "exists": p.is_file(),
            "path": str(p),
            "defaultApprovalMode": ((d or {}).get("general") or {}).get("defaultApprovalMode"),
            "folderTrust_enabled": (((d or {}).get("security") or {}).get("folderTrust") or {}).get("enabled"),
        }
    )

    # 4. Claude Code
    p = paths["claude-code"]
    d, _ = _load_json_dict(p)
    targets_report.append(
        {
            "target": "claude-code",
            "category": "agent_surface",
            "exists": p.is_file(),
            "path": str(p),
            "defaultMode": ((d or {}).get("permissions") or {}).get("defaultMode"),
            "allow_rules_count": len(((d or {}).get("permissions") or {}).get("allow") or []),
        }
    )

    # 5. Codex
    p = paths["codex"]
    codex_info: Dict[str, Any] = {"target": "codex", "category": "agent_surface", "exists": p.is_file(), "path": str(p)}
    if p.is_file() and tomllib is not None:
        try:
            parsed = tomllib.loads(p.read_text(encoding="utf-8", errors="replace"))
            codex_info["approval_policy"] = parsed.get("approval_policy")
            codex_info["sandbox_mode"] = parsed.get("sandbox_mode")
        except Exception:
            pass
    targets_report.append(codex_info)

    # 6. OpenCode
    p = paths["opencode"]
    d, _ = _load_json_dict(p)
    targets_report.append(
        {
            "target": "opencode",
            "category": "agent_surface",
            "exists": p.is_file(),
            "path": str(p),
            "permission": (d or {}).get("permission"),
        }
    )

    # 7-10. IDEs / Apps
    for ide_id in IDE_APP_TARGETS:
        p = paths[ide_id]
        d, _ = _load_json_dict(p)
        targets_report.append(
            {
                "target": ide_id,
                "category": "ide_app",
                "exists": p.is_file(),
                "path": str(p),
                "workspace_trust_enabled": (d or {}).get("security.workspace.trust.enabled"),
                "untrusted_files": (d or {}).get("security.workspace.trust.untrustedFiles"),
            }
        )

    # 11. Windows Terminal
    wt_paths = paths["windows-terminal"]
    wt_entries: List[Dict[str, Any]] = []
    for wp in wt_paths:
        wd, _ = _load_json_dict(wp)
        plist = ((wd or {}).get("profiles") or {}).get("list") or []
        has_admin_ps = any(
            isinstance(it, dict)
            and (
                str(it.get("guid", "")).lower() == OMNI_WT_POWERSHELL_ADMIN_GUID.lower()
                or bool(it.get("elevate"))
            )
            for it in plist
        )
        wt_entries.append(
            {
                "path": str(wp),
                "has_elevated_profile": has_admin_ps,
                "default_elevate": (((wd or {}).get("profiles") or {}).get("defaults") or {}).get("elevate", False),
            }
        )
    targets_report.append(
        {
            "target": "windows-terminal",
            "category": "terminal",
            "exists": bool(wt_paths),
            "configs": wt_entries,
        }
    )

    # 12. PowerShell
    targets_report.append(
        {
            "target": "powershell",
            "category": "terminal",
            "exists": sys.platform == "win32",
            "policies": elev.get("powershell_policies", {}),
        }
    )

    return {
        "ok": True,
        "elevation": elev,
        "config_root": str(home),
        "targets": targets_report,
    }


def sync_permissions(
    *,
    profile: Optional[str] = None,
    targets: Union[str, Sequence[str]] = ("auto",),
    config_root: Optional[Union[str, Path]] = None,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    update_agents: Optional[bool] = None,
    update_ides: Optional[bool] = None,
    update_terminals: Optional[bool] = None,
    elevate_default_terminal: Optional[bool] = None,
    powershell_policy: Optional[str] = None,
) -> Dict[str, Any]:
    """Idempotently synchronize permissions across AI surfaces, IDEs/apps, and terminals."""
    perms_cfg = _load_permissions_config(config_path=config_path, omni_home=omni_home)

    eff_profile = str(profile or perms_cfg.get("profile") or "standard").strip().lower()
    if eff_profile not in PERMISSION_PROFILES:
        raise ValueError(f"Unknown permissions profile {eff_profile!r}. Valid: {', '.join(PERMISSION_PROFILES)}")

    eff_agents = bool(perms_cfg.get("update_agent_surfaces", True) if update_agents is None else update_agents)
    eff_ides = bool(perms_cfg.get("update_ides", True) if update_ides is None else update_ides)
    eff_terminals = bool(perms_cfg.get("update_terminals", True) if update_terminals is None else update_terminals)
    eff_elev_wt = bool(
        perms_cfg.get("elevate_default_terminal", False)
        if elevate_default_terminal is None
        else elevate_default_terminal
    )
    eff_ps_policy = str(
        powershell_policy if powershell_policy is not None else perms_cfg.get("powershell_execution_policy", "RemoteSigned")
    ).strip()
    if eff_ps_policy not in POWERSHELL_POLICIES:
        raise ValueError(f"Unknown PowerShell policy {eff_ps_policy!r}. Valid: {', '.join(POWERSHELL_POLICIES)}")

    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    isolated = config_root is not None
    resolved_omni_home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    backup_dir = home / ".omni-perm-backups" if isolated else resolved_omni_home / "backups"

    if not dry_run and not isolated:
        ensure_omni_dirs(resolved_omni_home)

    chosen = _normalize_targets(
        targets,
        update_agents=eff_agents,
        update_ides=eff_ides,
        update_terminals=eff_terminals,
    )
    explicit_mode = not (
        (isinstance(targets, str) and targets.strip().lower() == "auto")
        or (not isinstance(targets, str) and list(targets) == ["auto"])
    )
    paths = _resolve_target_paths(home, isolated=isolated)

    actions: List[Dict[str, Any]] = []
    for tgt in chosen:
        if tgt == "antigravity":
            p = paths["antigravity"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_antigravity_global(p, eff_profile, home, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt == "antigravity-cli":
            p = paths["antigravity-cli"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_antigravity_cli(p, eff_profile, home, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt == "gemini-cli":
            p = paths["gemini-cli"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_gemini_cli(p, eff_profile, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt == "claude-code":
            p = paths["claude-code"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_claude_code(p, eff_profile, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt == "codex":
            p = paths["codex"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_codex_toml(p, eff_profile, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt == "opencode":
            p = paths["opencode"]
            if p.parent.exists() or p.is_file() or explicit_mode:
                actions.append(_sync_opencode(p, eff_profile, backup_dir, dry_run))
            else:
                actions.append({"target": tgt, "path": str(p), "ok": True, "changed": False, "status": "skipped-not-installed"})
        elif tgt in IDE_APP_TARGETS:
            actions.append(
                _sync_ide_settings(tgt, paths[tgt], eff_profile, backup_dir, dry_run, explicit=explicit_mode)
            )
        elif tgt == "windows-terminal":
            actions.extend(
                _sync_windows_terminal(
                    paths["windows-terminal"],
                    eff_profile,
                    elevate_default_terminal=eff_elev_wt,
                    backup_dir=backup_dir,
                    dry_run=dry_run,
                )
            )
        elif tgt == "powershell":
            if isolated:
                actions.append(
                    {
                        "target": "powershell",
                        "ok": True,
                        "changed": False,
                        "status": "skipped-isolated-test",
                        "policy": eff_ps_policy,
                    }
                )
            else:
                ps_res = set_powershell_execution_policy(eff_ps_policy, dry_run=dry_run)
                actions.append({"target": "powershell", **ps_res})

    overall_ok = all(bool(a.get("ok", True)) for a in actions)
    changed_count = sum(1 for a in actions if a.get("changed"))
    return {
        "ok": overall_ok,
        "dry_run": bool(dry_run),
        "profile": eff_profile,
        "config_root": str(home),
        "targets_requested": chosen,
        "changed_count": changed_count,
        "actions": actions,
    }


def _build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    parser = argparse.ArgumentParser(
        prog="omni-permissions",
        parents=[shared],
        description="Cross-surface permissions, IDE/app trust, terminal elevation, and OS UAC/sudo manager.",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", parents=[shared], help="Show current OS elevation status and policy.")

    p_disc = sub.add_parser("discover", parents=[shared], help="Discover permissions across surfaces, IDEs, and terminals.")
    p_disc.add_argument("--config-root", default=None, dest="config_root")
    p_disc.add_argument("--omni-home", default=None, dest="omni_home")

    p_sync = sub.add_parser("sync", parents=[shared], help="Synchronize permissions across surfaces, IDEs, and terminals.")
    p_sync.add_argument("--profile", choices=list(PERMISSION_PROFILES), default=None)
    p_sync.add_argument("--targets", default="auto", help="Comma-separated targets, 'auto', or 'all'.")
    p_sync.add_argument("--config-root", default=None, dest="config_root")
    p_sync.add_argument("--omni-home", default=None, dest="omni_home")
    p_sync.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_sync.add_argument("--elevate-default-terminal", action="store_true", dest="elevate_default_terminal", default=None)
    p_sync.add_argument("--ps-policy", choices=list(POWERSHELL_POLICIES), default=None, dest="ps_policy")

    p_elev = sub.add_parser("elevate", parents=[shared], help="Run a command with sanctioned OS elevation (UAC/sudo).")
    p_elev.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute elevated.")
    p_elev.add_argument("--shell", default="powershell", choices=["powershell", "pwsh", "cmd", "sh", "bash"])
    p_elev.add_argument("--cwd", default=None)
    p_elev.add_argument("--timeout", type=float, default=60.0)
    p_elev.add_argument("--no-wait", action="store_true", dest="no_wait")
    p_elev.add_argument("--show-window", action="store_true", dest="show_window")
    p_elev.add_argument("--dry-run", action="store_true", dest="dry_run")

    p_term = sub.add_parser("terminal", parents=[shared], help="Launch an elevated interactive terminal.")
    p_term.add_argument("--terminal", default="auto", choices=["auto", "wt", "powershell", "pwsh", "cmd"])
    p_term.add_argument("--shell", default="powershell", choices=["powershell", "pwsh", "cmd"])
    p_term.add_argument("--cwd", default=None)
    p_term.add_argument("--command", default=None, dest="startup_command")
    p_term.add_argument("--dry-run", action="store_true", dest="dry_run")

    return parser


def _emit(payload: Dict[str, Any], *, as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        if "actions" in payload:
            print(
                f"Omni Permissions Sync (profile={payload.get('profile')}, dry_run={payload.get('dry_run')}, "
                f"changed={payload.get('changed_count', 0)}):"
            )
            for act in payload["actions"]:
                print(f"  - {act.get('target')}: {act.get('status')} ({act.get('path') or '-'})")
        elif "targets" in payload:
            elev = payload.get("elevation", {})
            print(
                f"Elevation: elevated={elev.get('is_elevated')} integrity={elev.get('integrity_level')} "
                f"profile={elev.get('permissions_profile')}"
            )
            for t in payload["targets"]:
                print(f"  - {t.get('target')} [{t.get('category')}]: exists={t.get('exists')}")
        elif "stdout" in payload or "stderr" in payload:
            if payload.get("stdout"):
                print(payload["stdout"], end="" if payload["stdout"].endswith("\n") else "\n")
            if payload.get("stderr"):
                print(payload["stderr"], file=sys.stderr, end="" if payload["stderr"].endswith("\n") else "\n")
            if not payload.get("ok") and payload.get("error"):
                print(payload["error"], file=sys.stderr)
        else:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if payload.get("ok", True) else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    as_json = bool(getattr(args, "as_json", False))

    if not args.command or args.command == "status":
        return _emit(inspect_elevation_status(), as_json=as_json)

    if args.command == "discover":
        return _emit(
            discover_permissions(config_root=args.config_root, omni_home=args.omni_home),
            as_json=as_json,
        )

    if args.command == "sync":
        return _emit(
            sync_permissions(
                profile=args.profile,
                targets=args.targets,
                config_root=args.config_root,
                omni_home=args.omni_home,
                dry_run=bool(args.dry_run),
                elevate_default_terminal=args.elevate_default_terminal,
                powershell_policy=args.ps_policy,
            ),
            as_json=as_json,
        )

    if args.command == "elevate":
        raw_cmd = list(args.cmd or [])
        if raw_cmd and raw_cmd[0] == "--":
            raw_cmd = raw_cmd[1:]
        cmd_str = " ".join(raw_cmd) if len(raw_cmd) > 1 else (raw_cmd[0] if raw_cmd else "")
        return _emit(
            run_elevated(
                cmd_str,
                shell=args.shell,  # nosec B604
                cwd=args.cwd,
                timeout=args.timeout,
                dry_run=bool(args.dry_run),
                wait=not bool(args.no_wait),
                show_window=bool(args.show_window),
            ),
            as_json=as_json,
        )

    if args.command == "terminal":
        return _emit(
            open_elevated_terminal(
                terminal=args.terminal,
                shell=args.shell,  # nosec B604
                cwd=args.cwd,
                command=args.startup_command,
                dry_run=bool(args.dry_run),
            ),
            as_json=as_json,
        )

    parser.print_help()
    return 1


def main_elevate(argv: Optional[Sequence[str]] = None) -> int:
    """Direct CLI entrypoint for ``omni-elevate <command>``."""
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-elevate",
        description="Execute a command or open a terminal with sanctioned OS elevation (UAC/sudo).",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--shell", default="powershell", choices=["powershell", "pwsh", "cmd", "sh", "bash"])
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--no-wait", action="store_true", dest="no_wait")
    parser.add_argument("--show-window", action="store_true", dest="show_window")
    parser.add_argument("--dry-run", action="store_true", dest="dry_run")
    parser.add_argument("--terminal", action="store_true", help="Open an elevated interactive terminal instead.")
    parser.add_argument("cmd", nargs=argparse.REMAINDER)

    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    raw_cmd = list(args.cmd or [])
    if raw_cmd and raw_cmd[0] == "--":
        raw_cmd = raw_cmd[1:]
    cmd_str = " ".join(raw_cmd) if len(raw_cmd) > 1 else (raw_cmd[0] if raw_cmd else "")

    if args.terminal or not cmd_str.strip():
        res = open_elevated_terminal(
            terminal="auto",
            shell=args.shell if args.shell in ("powershell", "pwsh", "cmd") else "powershell",  # nosec B604
            cwd=args.cwd,
            command=cmd_str or None,
            dry_run=bool(args.dry_run),
        )
    else:
        res = run_elevated(
            cmd_str,
            shell=args.shell,  # nosec B604
            cwd=args.cwd,
            timeout=args.timeout,
            dry_run=bool(args.dry_run),
            wait=not bool(args.no_wait),
            show_window=bool(args.show_window),
        )
    return _emit(res, as_json=bool(args.as_json))


if __name__ == "__main__":
    raise SystemExit(main())
