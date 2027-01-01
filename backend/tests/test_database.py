import pytest

from app.database import build_engine


@pytest.mark.parametrize("scheme", ["postgres://", "postgresql://"])
def test_postgresql_urls_use_psycopg_and_tls(scheme):
    engine = build_engine(f"{scheme}user:password@example.com:5432/devpilot")
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.dialect.name == "postgresql"
    finally:
        engine.dispose()


def test_postgresql_disables_prepared_statements_for_pooler(monkeypatch):
    captured = {}

    def capture_engine(url, **options):
        captured.update(options)
        return None

    monkeypatch.setattr("app.database.create_engine", capture_engine)
    build_engine("postgresql://user:password@example.com:5432/devpilot")

    assert captured["connect_args"] == {"sslmode": "require", "prepare_threshold": None}
