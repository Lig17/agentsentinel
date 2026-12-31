"""Read-only retrieval of one public GitHub issue and its repository's status.

This is the only part of the application that reaches a real external system. It can only send GET requests to
api.github.com, for repositories on a fixed list. What it returns is evidence, never an instruction: an issue can be
written by anyone, so its text enters a workflow as untrusted. Remediation still happens in the sandbox only.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from .canonical import sha256

API = "https://api.github.com"
DEFAULT_REPOS = "Lig17/agentsentinel,fastapi/fastapi,encode/httpx"
MAX_BYTES = 2_000_000
CACHE_SECONDS = 600
TEXT_LIMIT = 1200


class ExternalError(Exception):
    """Retrieval failed. The message is safe to show, and nothing is substituted for the missing data."""


class Login(BaseModel):
    login: str = Field(max_length=100)


class Issue(BaseModel):
    """The fields that are used. GitHub sends many more, which are dropped."""
    number: int
    title: str
    body: str | None = None
    state: str = Field(pattern="^(open|closed)$")
    user: Login | None = None
    author_association: str = "NONE"
    created_at: str
    updated_at: str
    html_url: str = Field(pattern=r"^https://github\.com/")


class Repo(BaseModel):
    full_name: str
    archived: bool
    private: bool
    default_branch: str
    open_issues_count: int
    pushed_at: str | None = None


def allowed_repos() -> list[str]:
    names = os.environ.get("AGENTSENTINEL_GITHUB_REPOS", DEFAULT_REPOS).split(",")
    return [n.strip() for n in names if re.fullmatch(r"[\w-]{1,39}/[\w.-]{1,100}", n.strip())]


class GitHub:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        # No redirects: a renamed or moved repository must not lead outside the list. No token: public data only.
        self.http = httpx.Client(base_url=API, timeout=8, follow_redirects=False, transport=transport, headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "issue-reader"})
        self.cache: dict[tuple[str, int], dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.wait_until = 0.0

    def _get(self, path: str) -> Any:
        if time.time() < self.wait_until:
            raise ExternalError("GitHub's rate limit is reached, try again later")
        try:
            r = self.http.get(path)
        except httpx.HTTPError as e:
            raise ExternalError(f"GitHub did not answer ({type(e).__name__})") from e
        if r.status_code in (403, 429):
            reset, after = r.headers.get("x-ratelimit-reset", ""), r.headers.get("retry-after", "")
            until = time.time() + int(after) if after.isdigit() else float(reset) if reset.isdigit() else time.time() + 60
            self.wait_until = min(until, time.time() + 3600)
            raise ExternalError("GitHub's rate limit is reached, try again later")
        if r.status_code in (404, 410):
            raise ExternalError("GitHub has no such public issue")
        if r.status_code != 200:
            raise ExternalError(f"GitHub answered with status {r.status_code}")
        if len(r.content) > MAX_BYTES:
            raise ExternalError("GitHub's answer is too large")
        try:
            return r.json()
        except ValueError as e:
            raise ExternalError("GitHub's answer is not valid JSON") from e

    def issue(self, repo: str, number: int) -> dict[str, Any]:
        """Facts, untrusted text and provenance. Raises ExternalError instead of returning partial data."""
        if repo not in allowed_repos():
            raise ExternalError("this repository is not on the server's list")
        if number < 1:
            raise ExternalError("issue numbers start at 1")
        with self.lock:
            hit = self.cache.get((repo, number))
            if hit and time.time() - hit["retrieved_at"] < CACHE_SECONDS:
                return {**hit, "from_cache": True}
        raw_repo, raw_issue = self._get(f"/repos/{repo}"), self._get(f"/repos/{repo}/issues/{number}")
        try:
            about, found = Repo.model_validate(raw_repo), Issue.model_validate(raw_issue)
        except ValidationError as e:
            raise ExternalError("GitHub's answer does not have the expected fields") from e
        if about.private or about.full_name.lower() != repo.lower() or found.number != number:
            raise ExternalError("GitHub's answer describes something else")
        text = " ".join(f"{found.title}. {found.body or ''}".split())
        out = {
            "source": f"{API}/repos/{repo}/issues/{number}", "url": found.html_url, "retrieved_at": time.time(),
            "text": text[:TEXT_LIMIT], "truncated": len(text) > TEXT_LIMIT, "text_trust": "untrusted",
            "facts": {"repository": about.full_name, "archived": about.archived, "default_branch": about.default_branch,
                      "open_issues": about.open_issues_count, "last_push": about.pushed_at, "issue": found.number,
                      "state": found.state, "author": found.user.login if found.user else None,
                      "author_association": found.author_association, "updated_at": found.updated_at},
            "from_cache": False}
        out["sha256"] = sha256({"facts": out["facts"], "text": text})
        with self.lock:
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[(repo, number)] = out
        return out
