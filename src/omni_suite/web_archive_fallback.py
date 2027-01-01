"""Sanctioned External Web Capture Policy & Wayback Machine Archival Fallback.

Part of TheMightOfGeburah/omni-suite (v2.13.1+).

Respects platform boundaries strictly:
  - Open academic, documentation, official product, and encyclopedia sites: direct fetch ok.
  - Login-walled or bot-gated platforms (X/Twitter, Facebook, Discord, Instagram, Threads,
    and Cloudflare Turnstile-protected endpoints): NEVER bypass CAPTCHAs, Turnstile, or login
    walls; route automatically to official Wayback Machine archival snapshots (archive.org) or
    flag explicitly for manual user capture.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

LOGIN_WALLED_HOSTS = frozenset({
    "x.com",
    "www.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "discord.com",
    "discordapp.com",
    "instagram.com",
    "www.instagram.com",
    "threads.net",
    "www.threads.net",
})

OFTEN_BOT_GATED_SUFFIXES = (
    ".fandom.com",
    "fandom.com",
)


def classify_capture_policy(url: str) -> dict[str, Any]:
    """Classify a target URL's automated capture policy honestly before attempting headless fetch."""
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host in LOGIN_WALLED_HOSTS:
        return {
            "url": url,
            "host": host,
            "policy": "manual_or_wayback_only",
            "reason": "Login-walled or anti-bot social/chat platform; never attempt automated login or CAPTCHA bypass.",
            "recommend_wayback": True,
        }
    if any(host == s or host.endswith(s) for s in OFTEN_BOT_GATED_SUFFIXES):
        return {
            "url": url,
            "host": host,
            "policy": "wayback_preferred_fallback",
            "reason": "Host frequently blocks automated headless browsers with HTTP 403/bot checks; prefer Wayback Machine snapshot if direct capture is blocked.",
            "recommend_wayback": True,
        }
    return {
        "url": url,
        "host": host,
        "policy": "direct_open_web",
        "reason": "Open-web resource eligible for standard polite capture with Wayback fallback on HTTP 403/404/timeout.",
        "recommend_wayback": False,
    }


def lookup_wayback_snapshot(url: str, timeout_s: int = 12) -> dict[str, Any]:
    """Query the official Internet Archive Wayback Availability API for the closest archived snapshot."""
    policy = classify_capture_policy(url)
    api_url = "https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe="")
    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "OmniSuite-WebArchiveFallback/2.13.1 (+https://github.com/TheMightOfGeburah/omni-suite)"},
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        closest = (data.get("archived_snapshots") or {}).get("closest") or {}
        if closest.get("available") and closest.get("url"):
            return {
                "ok": True,
                "original_url": url,
                "policy": policy["policy"],
                "wayback_available": True,
                "snapshot_url": closest["url"].replace("http://web.archive.org/", "https://web.archive.org/"),
                "timestamp": closest.get("timestamp", ""),
                "status": closest.get("status", ""),
            }
        return {
            "ok": True,
            "original_url": url,
            "policy": policy["policy"],
            "wayback_available": False,
            "snapshot_url": None,
            "note": "No Wayback snapshot indexed; manual capture recommended.",
        }
    except Exception as e:
        return {
            "ok": False,
            "original_url": url,
            "policy": policy["policy"],
            "wayback_available": False,
            "error": str(e),
        }
