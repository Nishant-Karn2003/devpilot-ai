import ast
from urllib.parse import urlparse

_TWO_SUM_SOLUTION = """def two_sum(nums: list[int], target: int) -> list[int]:
    seen: dict[int, int] = {}
    for index, value in enumerate(nums):
        complement = target - value
        if complement in seen:
            return [seen[complement], index]
        seen[value] = index
    return []"""


def review_problem_solution(code: str, language: str, problem_url: str | None) -> dict | None:
    if not problem_url:
        return None

    slug = _leetcode_problem_slug(problem_url)
    if slug != "two-sum" or language != "python":
        return {
            "status": "unsupported",
            "problem_slug": slug,
            "message": (
                "Automatic complexity guidance currently supports Python solutions for LeetCode Two Sum. "
                "This source still received the normal static checks."
            ),
        }

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {
            "status": "unavailable",
            "problem_slug": slug,
            "message": "Complexity guidance is unavailable until the Python source parses successfully.",
        }

    nested_loop = _has_nested_loops(tree)
    hash_map_solution = _uses_hash_map(tree)
    if nested_loop:
        return {
            "status": "analyzed",
            "problem_slug": slug,
            "strategy": "Pairwise search",
            "time_complexity": "O(n^2)",
            "space_complexity": "O(1) auxiliary",
            "confidence": "high",
            "assessment": (
                "Straightforward and memory-efficient, but it checks pairs one at a time. "
                "Runtime grows quadratically, so this is a poor fit for large inputs."
            ),
            "recommendation": (
                "Store each value and its index in a hash map. For each number, look up its complement before "
                "storing the current number; this avoids pairing an element with itself."
            ),
            "recommended_time_complexity": "O(n) expected",
            "recommended_space_complexity": "O(n)",
            "recommended_code": _TWO_SUM_SOLUTION,
        }

    if hash_map_solution:
        return {
            "status": "analyzed",
            "problem_slug": slug,
            "strategy": "Single-pass hash map",
            "time_complexity": "O(n) expected",
            "space_complexity": "O(n) auxiliary",
            "confidence": "high",
            "assessment": (
                "A good general-purpose choice for Two Sum: each number is handled once and complement lookup is "
                "expected constant time. It uses additional memory proportional to the input."
            ),
            "recommendation": (
                "This already uses the usual time-efficient strategy. Keep the complement lookup before inserting "
                "the current value so the same array element cannot be reused."
            ),
            "recommended_time_complexity": "O(n) expected",
            "recommended_space_complexity": "O(n)",
            "recommended_code": None,
        }

    return {
        "status": "unclassified",
        "problem_slug": slug,
        "message": (
            "The source does not match a confidently recognized Two Sum strategy. No complexity or optimization "
            "claim is made; review the algorithm and constraints manually."
        ),
    }


def _leetcode_problem_slug(problem_url: str) -> str | None:
    parsed = urlparse(problem_url)
    if parsed.scheme != "https" or parsed.hostname not in {"leetcode.com", "www.leetcode.com"}:
        return None
    segments = parsed.path.strip("/").split("/")
    if len(segments) < 2 or segments[0] != "problems":
        return None
    return segments[1]


def _has_nested_loops(tree: ast.AST) -> bool:
    def visit(node: ast.AST, depth: int) -> bool:
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            depth += 1
            if depth >= 2:
                return True
        return any(visit(child, depth) for child in ast.iter_child_nodes(node))

    return visit(tree, 0)


def _uses_hash_map(tree: ast.AST) -> bool:
    map_names = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    if not map_names:
        return False

    checks_complement = any(
        any(isinstance(operator, (ast.In, ast.NotIn)) for operator in node.ops)
        and isinstance(node.comparators[0], ast.Name)
        and node.comparators[0].id in map_names
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare) and node.comparators
    )
    stores_index = any(
        isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Store)
        and isinstance(node.value, ast.Name)
        and node.value.id in map_names
        for node in ast.walk(tree)
    )
    return checks_complement and stores_index
