import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.external import ExternalServiceError
from app.main import app
from app.schemas import AIReviewItem, AIReviewResponse

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base.metadata.create_all(engine)


@pytest.fixture()
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr("app.main.SessionLocal", TestingSession)
    monkeypatch.setattr("app.main.generate_otp", lambda: "123456")
    monkeypatch.setattr("app.main.send_email", lambda *args, **kwargs: None)
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register(client, email="dev@example.test"):
    email = email.replace(".test", ".com")
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct-horse-battery", "full_name": "Test Developer"},
    )
    assert response.status_code == 202
    verified = client.post(
        "/api/auth/verify-otp",
        json={"challenge_id": response.json()["challenge_id"], "otp": "123456"},
    )
    assert verified.status_code == 200
    return verified.json()["access_token"]


def test_registration_requires_auth_for_analyses_and_persists_analysis(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "import os\n",
            "language": "python",
            "file_name": "sample.py",
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["findings"][0]["rule_id"] == "python.unused-import"
    analysis_id = response.json()["id"]
    report = client.get(f"/api/analyses/{analysis_id}", headers=headers)
    assert report.status_code == 200
    assert report.json()["status"] == "completed"
    assert report.json()["findings"][0]["rule_id"] == "python.unused-import"
    assert client.get(f"/api/analyses/{analysis_id}").status_code == 401


def test_analyses_are_isolated_between_users(client):
    first = register(client)
    second = register(client, "second@example.com")
    headers = {"Authorization": f"Bearer {first}"}
    submitted = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "print('ok')",
            "language": "python",
        },
    ).json()
    response = client.get(f"/api/analyses/{submitted['id']}", headers={"Authorization": f"Bearer {second}"})
    assert response.status_code == 404


def test_diff_upload_analyzes_additions_without_repository_access(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/api/diffs",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "diff": "diff --git a/new.py b/new.py\n+++ b/new.py\n@@ -0,0 +1 @@\n+import os\n",
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["mode"] == "diff"
    report = client.get(f"/api/analyses/{response.json()['id']}", headers=headers).json()
    assert report["findings"][0]["file_path"] == "new.py"


def test_quality_gate_threshold_is_configurable_per_analysis(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "try:\n    pass\nexcept:\n    pass\n",
            "language": "python",
            "fail_on_severity": "medium",
        },
    ).json()
    final = client.get(f"/api/analyses/{report['id']}", headers=headers).json()
    assert final["gate_threshold"] == "medium"
    assert final["quality_gate"]["threshold"] == "medium"
    assert final["quality_gate"]["passed"] is False


def test_source_filename_and_diff_paths_reject_traversal(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    source = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "print('x')",
            "language": "python",
            "file_name": "..\\outside.py",
        },
    )
    assert source.status_code == 422
    diff = client.post(
        "/api/diffs",
        headers=headers,
        json={
            "diff": "diff --git a/../outside.py b/../outside.py\n+++ b/../outside.py\n@@ -0,0 +1 @@\n+print('x')\n",
        },
    )
    assert diff.status_code == 422


def test_login_rejects_wrong_password(client):
    register(client)
    response = client.post("/api/auth/login", json={"email": "dev@example.com", "password": "not-the-right-password"})
    assert response.status_code == 401


def test_universal_input_classification_is_deterministic(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    github = client.post(
        "/api/classify",
        headers=headers,
        json={"input": "https://github.com/Nishant-Karn2003/devpilot-ai"},
    )
    assert github.status_code == 200
    assert github.json()["category"] == "github"
    assert github.json()["engine"] == "repository"

    problem = client.post(
        "/api/classify",
        headers=headers,
        json={"input": "https://codeforces.com/contest/4/problem/A"},
    )
    assert problem.status_code == 200
    assert problem.json()["category"] == "competitive_programming"
    assert problem.json()["engine"] == "codeforces"


def test_unsupported_problem_resolution_explains_manual_solution_review(client):
    token = register(client)
    response = client.post(
        "/api/problems/resolve",
        headers={"Authorization": f"Bearer {token}"},
        json={"input": "https://leetcode.com/problems/two-sum/"},
    )
    assert response.status_code == 200
    assert response.json()["platform"] == "leetcode"
    assert response.json()["manual_input_required"] is True
    assert "paste supported solution source" in response.json()["message"]


def test_two_sum_reports_complexity_and_a_safer_optimization(client):
    headers = {"Authorization": f"Bearer {register(client)}"}
    brute_force = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": (
                "def two_sum(nums, target):\n"
                "    for i in range(len(nums)):\n"
                "        for j in range(i + 1, len(nums)):\n"
                "            if nums[i] + nums[j] == target:\n"
                "                return [i, j]\n"
                "    return []\n"
            ),
            "language": "python",
            "file_name": "solution.py",
            "problem_url": "https://leetcode.com/problems/two-sum/",
        },
    )
    assert brute_force.status_code == 200
    brute_review = brute_force.json()["summary"]["algorithm_review"]
    assert brute_review["time_complexity"] == "O(n^2)"
    assert brute_review["space_complexity"] == "O(1) auxiliary"
    assert brute_review["recommended_time_complexity"] == "O(n) expected"
    assert "complement" in brute_review["recommended_code"]

    hash_map = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": (
                "def two_sum(nums, target):\n"
                "    seen = {}\n"
                "    for index, value in enumerate(nums):\n"
                "        complement = target - value\n"
                "        if complement in seen:\n"
                "            return [seen[complement], index]\n"
                "        seen[value] = index\n"
                "    return []\n"
            ),
            "language": "python",
            "file_name": "optimized.py",
            "problem_url": "https://leetcode.com/problems/two-sum/",
        },
    )
    optimized_review = hash_map.json()["summary"]["algorithm_review"]
    assert optimized_review["strategy"] == "Single-pass hash map"
    assert optimized_review["time_complexity"] == "O(n) expected"
    assert optimized_review["recommended_code"] is None


def test_analysis_rejects_non_leetcode_problem_context(client):
    headers = {"Authorization": f"Bearer {register(client)}"}
    response = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "print('safe')",
            "language": "python",
            "problem_url": "https://example.com/problems/two-sum",
        },
    )
    assert response.status_code == 422


def test_public_repository_analysis_persists_a_multifile_report(client, monkeypatch):
    headers = {"Authorization": f"Bearer {register(client)}"}

    def fake_sources(owner, repository):
        assert (owner, repository) == ("Nishant-Karn2003", "northstar-productivity")
        return {
            "metadata": {
                "full_name": "Nishant-Karn2003/northstar-productivity",
                "html_url": "https://github.com/Nishant-Karn2003/northstar-productivity",
                "default_branch": "main",
            },
            "files": [
                {"path": "src/app.py", "language": "python", "code": "import os\nprint('ok')\n"},
                {"path": "src/widget.ts", "language": "typescript", "code": "const ready = true;\n"},
            ],
            "files_available": 2,
            "truncated": False,
        }

    monkeypatch.setattr("app.main.github_repository_sources", fake_sources)
    response = client.post(
        "/api/github/repository/analyze",
        headers=headers,
        json={"input": "https://github.com/Nishant-Karn2003/northstar-productivity"},
    )
    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "completed"
    assert report["mode"] == "repository"
    assert report["summary"]["repository"]["files_analyzed"] == 2
    assert "source-validator" in report["summary"]["analyzers"]
    assert "eslint" not in report["summary"]["analyzers"]
    assert report["findings"][0]["file_path"] == "src/app.py"
    assert report["findings"][0]["rule_id"] == "python.unused-import"


def test_repository_scan_exposes_external_service_status(client, monkeypatch):
    headers = {"Authorization": f"Bearer {register(client)}"}

    def fail_sources(_owner, _repository):
        raise ExternalServiceError("External service returned HTTP 502")

    monkeypatch.setattr("app.main.github_repository_sources", fail_sources)
    response = client.post(
        "/api/github/repository/analyze",
        headers=headers,
        json={"input": "https://github.com/Nishant-Karn2003/northstar-productivity"},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "External service returned HTTP 502"


def test_password_reset_uses_otp_and_updates_password(client):
    register(client)
    forgot = client.post("/api/auth/forgot-password", json={"email": "dev@example.com"})
    assert forgot.status_code == 200
    challenge_id = forgot.json()["challenge_id"]
    reset = client.post(
        "/api/auth/reset-password",
        json={"challenge_id": challenge_id, "otp": "123456", "password": "a-new-correct-password"},
    )
    assert reset.status_code == 200
    assert reset.json()["status"] == "password_updated"


def test_health_correlates_requests_with_validated_request_ids(client):
    response = client.get("/health", headers={"X-Request-ID": "request-123"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "request-123"

    invalid = client.get("/health", headers={"X-Request-ID": "x" * 65})
    assert invalid.status_code == 200
    assert invalid.headers["X-Request-ID"] != "x" * 65
    assert len(invalid.headers["X-Request-ID"]) == 36


def test_api_rejects_oversized_http_request_bodies_before_json_parsing(client):
    response = client.post(
        "/api/auth/login",
        content=b"x" * 4_000_001,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body exceeds the configured size limit"


def test_patch_suggestion_is_persisted_but_never_applied(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "import os\nprint('ready')\n",
            "language": "python",
            "file_name": "sample.py",
        },
    ).json()
    finding = client.get(f"/api/analyses/{report['id']}", headers=headers).json()["findings"][0]
    result = client.post(
        f"/api/analyses/{report['id']}/patch-suggestions",
        params={"finding_id": finding["id"]},
        headers=headers,
    )
    assert result.status_code == 201
    suggestion = result.json()
    assert "-import os" in suggestion["patch"]
    assert suggestion["status"] == "pending"
    decided = client.patch(
        f"/api/patch-suggestions/{suggestion['id']}",
        headers=headers,
        json={"decision": "accepted"},
    )
    assert decided.status_code == 200
    updated_report = client.get(f"/api/analyses/{report['id']}", headers=headers).json()
    assert updated_report["findings"]
    assert updated_report["patch_suggestions"][0]["status"] == "accepted"


def test_ai_review_validates_evidence_and_persists_suggestions(client, monkeypatch):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "def get_value(items):\n    return items[0]\n",
            "language": "python",
        },
    ).json()

    def fake_review(code, language):
        assert "items[0]" in code
        assert language == "python"
        return AIReviewResponse(
            findings=[
                AIReviewItem(
                    title="Empty input may fail",
                    description="The sequence can be empty before indexing.",
                    severity="medium",
                    category="correctness",
                    line=2,
                    evidence="return items[0]",
                    remediation="Check whether the sequence contains an element before indexing.",
                )
            ]
        )

    monkeypatch.setattr("app.main.request_review", fake_review)
    result = client.post(f"/api/analyses/{report['id']}/ai-review", headers=headers)
    assert result.status_code == 200
    assert result.json()["added_findings"] == 1
    final = client.get(f"/api/analyses/{report['id']}", headers=headers).json()
    assert any(item["origin"] == "ai" for item in final["findings"])


def test_ai_review_refuses_unmatched_evidence(client, monkeypatch):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "print('safe')\n",
            "language": "python",
        },
    ).json()
    monkeypatch.setattr(
        "app.main.request_review",
        lambda *_: AIReviewResponse(
            findings=[
                AIReviewItem(
                    title="Unsupported claim",
                    description="An example deliberately mismatched to source.",
                    severity="low",
                    category="correctness",
                    line=1,
                    evidence="other()",
                    remediation="Check the source for evidence before accepting this claim.",
                )
            ]
        ),
    )
    result = client.post(f"/api/analyses/{report['id']}/ai-review", headers=headers)
    assert result.status_code == 502


def test_ai_review_redacts_secrets_before_provider_and_before_persistence(client, monkeypatch):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    secret = "long-private-token-value"
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": f'token = "{secret}"\n',
            "language": "python",
        },
    ).json()

    def fake_review(code, language):
        assert secret not in code
        assert "[REDACTED]" in code
        return AIReviewResponse(
            findings=[
                AIReviewItem(
                    title="Review redacted configuration",
                    description="The credential should not be committed.",
                    severity="high",
                    category="security",
                    line=1,
                    evidence="[REDACTED]",
                    remediation="Load credentials from a secret manager.",
                )
            ]
        )

    monkeypatch.setattr("app.main.request_review", fake_review)
    response = client.post(f"/api/analyses/{report['id']}/ai-review", headers=headers)
    assert response.status_code == 200
    persisted = client.get(f"/api/analyses/{report['id']}", headers=headers).json()
    assert all(secret not in str(item) for item in persisted["findings"])


def test_ai_review_fails_clearly_when_provider_is_unconfigured(client):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    report = client.post(
        "/api/analyses",
        headers=headers,
        json={
            "code": "print('no provider')",
            "language": "python",
        },
    ).json()
    response = client.post(f"/api/analyses/{report['id']}/ai-review", headers=headers)
    assert response.status_code == 503


def test_dependency_scan_inventory_and_vulnerability_results_are_persisted(client, monkeypatch):
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(
        "app.main.query_osv",
        lambda _inventory: [
            {
                "package_name": "sample-package",
                "resolved_version": "1.2.3",
                "id": "OSV-TEST-1",
                "aliases": ["CVE-2099-0002"],
                "summary": "A mocked record from the vulnerability service.",
                "severity": "high",
                "modified": None,
                "references": [],
            }
        ],
    )
    response = client.post(
        "/api/dependency-scans",
        headers=headers,
        json={
            "ecosystem": "python",
            "manifest": "sample-package>=1",
            "lockfile": "sample-package==1.2.3",
        },
    )
    assert response.status_code == 202
    scan_id = response.json()["id"]
    report = client.get(f"/api/dependency-scans/{scan_id}", headers=headers).json()
    assert report["status"] == "completed"
    assert report["inventory"][0]["resolved_version"] == "1.2.3"
    assert report["vulnerabilities"][0]["id"] == "OSV-TEST-1"
    other_user = {"Authorization": f"Bearer {register(client, 'other@example.com')}"}
    assert client.get(f"/api/dependency-scans/{scan_id}", headers=other_user).status_code == 404
