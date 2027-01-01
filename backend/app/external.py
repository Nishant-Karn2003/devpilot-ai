import json
import re
import urllib.request


class ExternalServiceError(RuntimeError):
    pass


def _get_json(url: str, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise ExternalServiceError("External service request failed") from exc


def github_repository(owner: str, repository: str) -> dict:
    data = _get_json(f"https://api.github.com/repos/{owner}/{repository}")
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
