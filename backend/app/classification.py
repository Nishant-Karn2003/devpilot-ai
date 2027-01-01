import re
from urllib.parse import urlparse

GITHUB_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)"
    r"(?:/(?P<kind>pull|commit|issues)/(?P<id>[^/?#]+))?"
)


def classify_input(value: str) -> dict:
    text = value.strip()
    if not text:
        return {
            "category": "unknown",
            "engine": "clarify",
            "confidence": 0.0,
            "metadata": {},
            "needs_clarification": True,
        }

    match = GITHUB_URL.match(text)
    if match:
        kind = (
            "pull_request"
            if match.group("kind") == "pull"
            else "commit"
            if match.group("kind") == "commit"
            else "repository"
        )
        return {
            "category": "github",
            "engine": kind,
            "confidence": 0.99,
            "metadata": {
                "owner": match.group("owner"),
                "repository": match.group("repo"),
                "id": match.group("id"),
            },
            "needs_clarification": False,
        }
    if re.match(r"^https?://gist\.github\.com/", text, re.I):
        return {
            "category": "github",
            "engine": "gist",
            "confidence": 0.99,
            "metadata": {},
            "needs_clarification": False,
        }

    host_patterns = {
        "leetcode.com": ("competitive_programming", "leetcode"),
        "codeforces.com": ("competitive_programming", "codeforces"),
        "hackerrank.com": ("competitive_programming", "hackerrank"),
        "codechef.com": ("competitive_programming", "codechef"),
        "atcoder.jp": ("competitive_programming", "atcoder"),
        "geeksforgeeks.org": ("competitive_programming", "geeksforgeeks"),
    }
    parsed = urlparse(text)
    for host_suffix, (category, platform) in host_patterns.items():
        if parsed.hostname and (parsed.hostname == host_suffix or parsed.hostname.endswith("." + host_suffix)):
            return {
                "category": category,
                "engine": platform,
                "confidence": 0.99,
                "metadata": {"url": text},
                "needs_clarification": False,
            }

    if re.search(r"\b(?:def |function |class |public\s+(?:static\s+)?class|#include|import\s+)\b", text):
        if re.search(r"\bdef\s+\w+\s*\(", text):
            language = "python"
        elif re.search(r"\bpublic\s+class\b", text):
            language = "java"
        elif "#include" in text:
            language = "cpp"
        elif re.search(r"\b(?:function|const|let|var)\b", text):
            language = "javascript"
        else:
            language = "text"
        return {
            "category": "source_code",
            "engine": "code_inspector",
            "confidence": 0.92,
            "metadata": {"language": language},
            "needs_clarification": False,
        }

    question_markers = ("how ", "why ", "what ", "implement ", "write ", "explain ", "algorithm", "problem")
    if "?" in text or text.lower().startswith(question_markers):
        return {
            "category": "question",
            "engine": "ai_code_review",
            "confidence": 0.72,
            "metadata": {},
            "needs_clarification": False,
        }

    if len(text) >= 20:
        return {
            "category": "source_code",
            "engine": "code_inspector",
            "confidence": 0.55,
            "metadata": {"language": "text"},
            "needs_clarification": True,
        }
    return {
        "category": "unknown",
        "engine": "clarify",
        "confidence": 0.0,
        "metadata": {},
        "needs_clarification": True,
    }
