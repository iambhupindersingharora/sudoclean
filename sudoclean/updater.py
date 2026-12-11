"""Update checker against GitHub Releases (and optional local git origin remote)."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.request

from . import RELEASES_API_URL, WEBSITE_URL, __version__


@dataclass(slots=True)
class UpdateCheckResult:
    """Outcome of checking GitHub Releases for a newer SudoClean version."""

    status: str  # "up_to_date" | "update_available" | "unavailable"
    current_version: str
    latest_version: str = ""
    release_url: str = WEBSITE_URL
    notes: str = ""
    message: str = ""


def parse_version_tuple(version_text: str) -> tuple[int, ...]:
    """Extract numeric version segments from tags like 'v0.2.1' or '0.1.0'."""
    nums = [int(part) for part in re.findall(r"\d+", version_text)]
    return tuple(nums) if nums else (0,)


def _detect_releases_api_url() -> str:
    """If running inside a git clone with a GitHub origin remote, query that repo."""
    repo_root = Path(__file__).resolve().parent.parent
    if not (repo_root / ".git").exists():
        return RELEASES_API_URL
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        remote = res.stdout.strip()
        m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)(?:\.git)?$", remote)
        if m:
            owner, repo = m.group(1), m.group(2)
            return f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    except (OSError, subprocess.SubprocessError):
        pass
    return RELEASES_API_URL


def check_for_updates(api_url: str | None = None, current_version: str = __version__) -> UpdateCheckResult:
    """Query GitHub Releases API to see if a newer version of SudoClean exists."""
    target_url = api_url or _detect_releases_api_url()
    req = urllib.request.Request(
        target_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"SudoClean/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return UpdateCheckResult(
                status="up_to_date",
                current_version=current_version,
                latest_version=current_version,
                release_url=WEBSITE_URL,
                message=f"Running SudoClean v{current_version}. No published GitHub releases were found yet.",
            )
        return UpdateCheckResult(
            status="unavailable",
            current_version=current_version,
            release_url=WEBSITE_URL,
            message=f"Could not check for updates (HTTP {exc.code}).",
        )
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return UpdateCheckResult(
            status="unavailable",
            current_version=current_version,
            release_url=WEBSITE_URL,
            message=f"Unable to reach update server: {exc}",
        )

    tag = str(payload.get("tag_name") or payload.get("name") or "").strip()
    html_url = str(payload.get("html_url") or WEBSITE_URL)
    notes = str(payload.get("body") or "").strip()
    clean_latest = tag.lstrip("vV")

    if tag and parse_version_tuple(clean_latest) > parse_version_tuple(current_version):
        return UpdateCheckResult(
            status="update_available",
            current_version=current_version,
            latest_version=clean_latest,
            release_url=html_url,
            notes=notes,
            message=f"SudoClean v{clean_latest} is available (installed: v{current_version}).",
        )

    return UpdateCheckResult(
        status="up_to_date",
        current_version=current_version,
        latest_version=clean_latest or current_version,
        release_url=html_url,
        message=f"You are up to date (SudoClean v{current_version}).",
    )
