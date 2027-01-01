import io
import json
import re
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import quote

_EXTERNAL_REQUEST_RETRIES = 2
_RETRYABLE_HTTP_STATUSES = {500, 502, 503, 504}
_MAX_REPOSITORY_PAGE_BYTES = 2_000_000
_MAX_REPOSITORY_ARCHIVE_BYTES = 10_000_000
_REPOSITORY_FILE_LIMIT = 12
_REPOSITORY_SOURCE_LIMIT = 100_000
_REPOSITORY_FILE_SIZE_LIMIT = 50_000
_MAX_JSON_RESPONSE_BYTES = 5_000_000
_SOURCE_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}
_IGNORED_REPOSITORY_DIRS = {
    ".git",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "out",
    "target",
    "vendor",
}


class ExternalServiceError(RuntimeError):
    pass


class GitHubRateLimitError(ExternalServiceError):
    pass


class _RepositoryPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        attributes = dict(attrs)
        name = attributes.get("property") or attributes.get("name")
        content = attributes.get("content")
        if name and content:
            self.meta[name] = content


def _get_json(url: str, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", **(headers or {})})
    for attempt in range(_EXTERNAL_REQUEST_RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                body = response.read(_MAX_JSON_RESPONSE_BYTES + 1)
                if len(body) > _MAX_JSON_RESPONSE_BYTES:
                    raise ExternalServiceError("External service response exceeded the size limit")
                return json.loads(body.decode("utf-8"))
        except ExternalServiceError:
            raise
        except HTTPError as exc:
            if exc.code == 403 and exc.headers and exc.headers.get("X-RateLimit-Remaining") == "0":
                reset = exc.headers.get("X-RateLimit-Reset")
                reset_note = f"; retry after Unix timestamp {reset}" if reset else ""
                raise GitHubRateLimitError(f"GitHub API rate limit exhausted{reset_note}") from exc
            if exc.code not in _RETRYABLE_HTTP_STATUSES or attempt == _EXTERNAL_REQUEST_RETRIES:
                raise ExternalServiceError(f"External service returned HTTP {exc.code}") from exc
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            if attempt == _EXTERNAL_REQUEST_RETRIES:
                raise ExternalServiceError("External service request failed after retries") from exc
        time.sleep(0.1 * (attempt + 1))

    raise ExternalServiceError("External service request failed after retries")


def _get_bytes(url: str, max_bytes: int, accept: str = "application/octet-stream") -> bytes:
    request = urllib.request.Request(
        url,
        headers={"Accept": accept, "User-Agent": "DevPilot AI"},
    )
    for attempt in range(_EXTERNAL_REQUEST_RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise ExternalServiceError("External service response exceeded the size limit")
                return body
        except ExternalServiceError:
            raise
        except HTTPError as exc:
            if exc.code not in _RETRYABLE_HTTP_STATUSES or attempt == _EXTERNAL_REQUEST_RETRIES:
                raise ExternalServiceError(f"External service returned HTTP {exc.code}") from exc
        except OSError as exc:
            if attempt == _EXTERNAL_REQUEST_RETRIES:
                raise ExternalServiceError("External service request failed after retries") from exc
        time.sleep(0.1 * (attempt + 1))

    raise ExternalServiceError("External service request failed after retries")


def _github_repository_page(owner: str, repository: str) -> dict:
    url = f"https://github.com/{owner}/{repository}"
    try:
        page = _get_bytes(url, _MAX_REPOSITORY_PAGE_BYTES, "text/html").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExternalServiceError("GitHub returned invalid repository page text") from exc

    branch_match = re.search(r'"defaultBranch"\s*:\s*"((?:\\.|[^"\\])*)"', page)
    if not branch_match:
        raise ExternalServiceError("GitHub repository page did not expose its default branch")
    try:
        default_branch = json.loads(f'"{branch_match.group(1)}"')
    except json.JSONDecodeError as exc:
        raise ExternalServiceError("GitHub returned an invalid default branch") from exc

    parser = _RepositoryPageParser()
    parser.feed(page)
    return {
        "name": repository,
        "full_name": f"{owner}/{repository}",
        "description": parser.meta.get("og:description"),
        "primary_language": None,
        "private": False,
        "default_branch": default_branch,
        "html_url": parser.meta.get("og:url") or url,
        "archived": None,
        "open_issues": None,
    }


def github_repository(owner: str, repository: str) -> dict:
    try:
        data = _get_json(f"https://api.github.com/repos/{owner}/{repository}")
    except GitHubRateLimitError:
        return _github_repository_page(owner, repository)
    return {
        "name": data.get("name"),
        "full_name": data.get("full_name"),
        "description": data.get("description"),
        "primary_language": data.get("language"),
        "private": data.get("private"),
        "default_branch": data.get("default_branch"),
        "html_url": data.get("html_url"),
        "archived": data.get("archived"),
        "open_issues": data.get("open_issues_count"),
    }


def github_repository_sources(owner: str, repository: str) -> dict:
    if not _safe_github_segment(owner) or not _safe_github_segment(repository):
        raise ExternalServiceError("GitHub repository owner or name is invalid")

    try:
        metadata = _get_json(f"https://api.github.com/repos/{owner}/{repository}")
    except GitHubRateLimitError:
        return _github_repository_archive(owner, repository, _github_repository_page(owner, repository))
    if metadata.get("private"):
        raise ExternalServiceError("Only public GitHub repositories can be analyzed")
    branch = metadata.get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise ExternalServiceError("GitHub did not report a default branch for this repository")

    try:
        tree = _get_json(
            f"https://api.github.com/repos/{owner}/{repository}/git/trees/{quote(branch, safe='')}?recursive=1"
        )
    except GitHubRateLimitError:
        return _github_repository_archive(owner, repository, metadata)
    entries = tree.get("tree", [])
    supported = [
        entry
        for entry in entries
        if entry.get("type") == "blob"
        and _repository_source_language(entry.get("path", "")) is not None
        and isinstance(entry.get("size"), int)
    ]
    eligible = [entry for entry in supported if entry["size"] <= _REPOSITORY_FILE_SIZE_LIMIT]

    selected = []
    selected_bytes = 0
    for entry in eligible:
        if len(selected) >= _REPOSITORY_FILE_LIMIT:
            break
        if selected_bytes + entry["size"] > _REPOSITORY_SOURCE_LIMIT:
            continue
        selected.append(entry)
        selected_bytes += entry["size"]
    if not selected:
        raise ExternalServiceError("No supported Python, JavaScript, or TypeScript source files were found")

    def fetch_source(entry: dict) -> dict:
        path = entry["path"]
        encoded_path = quote(path, safe="/")
        encoded_branch = quote(branch, safe="")
        source_url = f"https://raw.githubusercontent.com/{owner}/{repository}/{encoded_branch}/{encoded_path}"
        try:
            source = _get_bytes(source_url, _REPOSITORY_FILE_SIZE_LIMIT).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ExternalServiceError(f"GitHub returned invalid UTF-8 source for {path}") from exc
        if len(source.encode("utf-8")) > _REPOSITORY_FILE_SIZE_LIMIT:
            raise ExternalServiceError(f"Repository file {path} exceeded the per-file analysis limit")
        return {
            "path": path,
            "language": _repository_source_language(path),
            "code": source,
        }

    with ThreadPoolExecutor(max_workers=4) as executor:
        files = list(executor.map(fetch_source, selected))

    return {
        "metadata": {
            "full_name": metadata.get("full_name") or f"{owner}/{repository}",
            "html_url": metadata.get("html_url") or f"https://github.com/{owner}/{repository}",
            "default_branch": branch,
        },
        "files": files,
        "files_available": len(supported),
        "truncated": bool(tree.get("truncated")) or len(selected) < len(supported),
    }


def _github_repository_archive(owner: str, repository: str, metadata: dict) -> dict:
    branch = metadata.get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise ExternalServiceError("GitHub did not report a default branch for this repository")
    archive_url = (
        f"https://codeload.github.com/{owner}/{repository}/zip/refs/heads/{quote(branch, safe='')}"
    )
    archive_data = _get_bytes(archive_url, _MAX_REPOSITORY_ARCHIVE_BYTES, "application/zip")
    try:
        with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
            supported = []
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                path_parts = entry.filename.split("/", 1)
                if len(path_parts) != 2:
                    continue
                path = path_parts[1]
                if any(part in {"", ".", ".."} for part in path.split("/")):
                    continue
                language = _repository_source_language(path)
                if language:
                    supported.append((entry, path, language))

            selected = []
            selected_bytes = 0
            for entry, path, language in supported:
                if len(selected) >= _REPOSITORY_FILE_LIMIT:
                    break
                if entry.file_size > _REPOSITORY_FILE_SIZE_LIMIT:
                    continue
                if selected_bytes + entry.file_size > _REPOSITORY_SOURCE_LIMIT:
                    continue
                selected.append((entry, path, language))
                selected_bytes += entry.file_size

            files = []
            for entry, path, language in selected:
                with archive.open(entry) as source_file:
                    source_bytes = source_file.read(_REPOSITORY_FILE_SIZE_LIMIT + 1)
                if len(source_bytes) > _REPOSITORY_FILE_SIZE_LIMIT:
                    raise ExternalServiceError(f"Repository file {path} exceeded the per-file analysis limit")
                try:
                    source = source_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ExternalServiceError(f"GitHub returned invalid UTF-8 source for {path}") from exc
                files.append({"path": path, "language": language, "code": source})
    except ExternalServiceError:
        raise
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise ExternalServiceError("GitHub returned an invalid repository archive") from exc

    if not files:
        raise ExternalServiceError("No supported Python, JavaScript, or TypeScript source files were found")
    return {
        "metadata": {
            "full_name": metadata.get("full_name") or f"{owner}/{repository}",
            "html_url": metadata.get("html_url") or f"https://github.com/{owner}/{repository}",
            "default_branch": branch,
        },
        "files": files,
        "files_available": len(supported),
        "truncated": len(selected) < len(supported),
    }


def _safe_github_segment(value: str) -> bool:
    return bool(value) and value not in {".", ".."} and re.fullmatch(r"[A-Za-z0-9_.-]+", value) is not None


def _repository_source_language(path: str) -> str | None:
    parts = path.split("/")
    if any(part.lower() in _IGNORED_REPOSITORY_DIRS for part in parts):
        return None
    if path.lower().endswith(".d.ts") or path.lower().endswith(".min.js"):
        return None
    return _SOURCE_LANGUAGES.get("." + path.rsplit(".", 1)[-1].lower()) if "." in path else None


def codeforces_problem(url: str) -> dict:
    match = re.search(r"/contest/(?P<contest>\d+)/problem/(?P<index>[A-Za-z0-9]+)", url)
    if not match:
        match = re.search(r"/problemset/problem/(?P<contest>\d+)/(?P<index>[A-Za-z0-9]+)", url)
    if not match:
        raise ExternalServiceError("Codeforces URL does not contain a recognizable contest and problem index")
    contest_id = match.group("contest")
    index = match.group("index")
    data = _get_json("https://codeforces.com/api/problemset.problem.list")
    for problem in data.get("result", []):
        if str(problem.get("contestId")) == contest_id and problem.get("index") == index:
            return {
                "platform": "Codeforces",
                "title": problem.get("name"),
                "problem_id": f"{contest_id}{index}",
                "difficulty": problem.get("rating"),
                "tags": problem.get("tags", []),
                "official": True,
                "rating_source": "official_codeforces",
            }
    raise ExternalServiceError("Codeforces did not return this problem")
