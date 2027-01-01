import io
import json
import zipfile
from urllib.error import HTTPError

import pytest

from app.external import (
    ExternalServiceError,
    GitHubRateLimitError,
    _get_json,
    github_repository,
    github_repository_sources,
)


def test_get_json_retries_transient_http_error(monkeypatch):
    responses = [
        HTTPError("https://api.github.com", 502, "Bad Gateway", {}, None),
        json.dumps({"ok": True}).encode(),
    ]
    attempts = 0

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return responses.pop(0)

    def fake_urlopen(*_args, **_kwargs):
        nonlocal attempts
        attempts += 1
        response = responses.pop(0) if isinstance(responses[0], HTTPError) else Response()
        if isinstance(response, HTTPError):
            raise response
        return response

    monkeypatch.setattr("app.external.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("app.external.time.sleep", lambda _seconds: None)

    assert _get_json("https://api.github.com") == {"ok": True}
    assert attempts == 2


def test_get_json_reports_non_retryable_http_status_without_retry(monkeypatch):
    attempts = 0

    def fake_urlopen(*_args, **_kwargs):
        nonlocal attempts
        attempts += 1
        raise HTTPError("https://api.github.com", 404, "Not Found", {}, None)

    monkeypatch.setattr("app.external.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("app.external.time.sleep", lambda _seconds: None)

    with pytest.raises(ExternalServiceError, match="HTTP 404"):
        _get_json("https://api.github.com")
    assert attempts == 1


def test_get_json_identifies_exhausted_github_api_quota(monkeypatch):
    def fake_urlopen(*_args, **_kwargs):
        raise HTTPError(
            "https://api.github.com",
            403,
            "Forbidden",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1798814765"},
            None,
        )

    monkeypatch.setattr("app.external.urllib.request.urlopen", fake_urlopen)

    with pytest.raises(GitHubRateLimitError, match="rate limit exhausted"):
        _get_json("https://api.github.com")


def test_repository_metadata_falls_back_to_public_page_when_api_quota_is_exhausted(monkeypatch):
    def fail_api(_url):
        raise GitHubRateLimitError("GitHub API rate limit exhausted")

    def fake_get_bytes(url, _max_bytes, accept):
        assert url == "https://github.com/example/project"
        assert accept == "text/html"
        return (
            b'<meta property="og:description" content="A public project">'
            b'<meta property="og:url" content="https://github.com/example/project">'
            b'<script>{"defaultBranch":"main"}</script>'
        )

    monkeypatch.setattr("app.external._get_json", fail_api)
    monkeypatch.setattr("app.external._get_bytes", fake_get_bytes)

    result = github_repository("example", "project")
    assert result["full_name"] == "example/project"
    assert result["description"] == "A public project"
    assert result["default_branch"] == "main"
    assert result["primary_language"] is None


def test_github_repository_source_scan_filters_files_and_bounds_input(monkeypatch):
    source = "print('safe')\n"

    def fake_get_json(url):
        if url.endswith("/repos/example/project"):
            return {"private": False, "default_branch": "main", "full_name": "example/project"}
        if "/git/trees/main?recursive=1" in url:
            return {
                "truncated": False,
                "tree": [
                    {"path": "src/main.py", "type": "blob", "size": len(source)},
                    {"path": "node_modules/vendor.js", "type": "blob", "size": 20},
                    {"path": "README.md", "type": "blob", "size": 100},
                    {"path": "src/large.py", "type": "blob", "size": 50_001},
                ],
            }
        raise AssertionError(f"Unexpected GitHub API URL: {url}")

    def fake_get_bytes(url, _max_bytes, _accept="application/octet-stream"):
        assert url == "https://raw.githubusercontent.com/example/project/main/src/main.py"
        return source.encode()

    monkeypatch.setattr("app.external._get_json", fake_get_json)
    monkeypatch.setattr("app.external._get_bytes", fake_get_bytes)
    result = github_repository_sources("example", "project")

    assert result["files"] == [{"path": "src/main.py", "language": "python", "code": source}]
    assert result["files_available"] == 2
    assert result["truncated"] is True


def test_github_repository_scan_uses_bounded_archive_when_api_quota_is_exhausted(monkeypatch):
    source = "print('safe')\n"
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("project-main/src/main.py", source)
        archive.writestr("project-main/src/large.py", "x" * 50_001)
        archive.writestr("project-main/README.md", "docs")
        archive.writestr("project-main/node_modules/vendor.js", "ignored")
    archive_bytes = archive_buffer.getvalue()
    metadata = {
        "full_name": "example/project",
        "html_url": "https://github.com/example/project",
        "default_branch": "main",
    }

    def fail_api(_url):
        raise GitHubRateLimitError("GitHub API rate limit exhausted")

    def fake_get_bytes(url, max_bytes, accept):
        assert url == "https://codeload.github.com/example/project/zip/refs/heads/main"
        assert max_bytes == 10_000_000
        assert accept == "application/zip"
        return archive_bytes

    monkeypatch.setattr("app.external._get_json", fail_api)
    monkeypatch.setattr("app.external._github_repository_page", lambda *_args: metadata)
    monkeypatch.setattr("app.external._get_bytes", fake_get_bytes)

    result = github_repository_sources("example", "project")

    assert result["metadata"] == metadata
    assert result["files"] == [{"path": "src/main.py", "language": "python", "code": source}]
    assert result["files_available"] == 2
    assert result["truncated"] is True
