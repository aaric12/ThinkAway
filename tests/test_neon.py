import secrets

import pytest
from psycopg.conninfo import conninfo_to_dict

from common.config import database_override


def test_default_ignores_neon(tmp_path):
    assert database_override("default", tmp_path / "missing") == {}
    with pytest.raises(RuntimeError):
        database_override("neon", tmp_path / "missing")


def test_neon_selection(tmp_path):
    path = tmp_path / "config"
    password = secrets.token_hex()
    fields = f"dbname=test user=test password={password} sslmode=disable"
    path.write_text(
        f"NEON_DIRECT_URL=host=ep-test.example.neon.tech {fields}\n"
        f"NEON_POOLED_URL=host=ep-test-pooler.example.neon.tech {fields}\n"
    )
    for target in ("neon", "neon-pooled"):
        override = database_override(target, path)
        options = conninfo_to_dict(override["DATABASE_URL"])
        assert override["hosted"]
        assert options["sslmode"] == "verify-full"
        assert ("-pooler." in options["host"]) == (target == "neon-pooled")
    path.write_text(path.read_text().replace("ep-test-pooler", "ep-other-pooler"))
    with pytest.raises(RuntimeError) as exc:
        database_override("neon", path)
    assert password not in str(exc.value)


def test_deployment_secrets_are_a_pair(tmp_path):
    path = tmp_path / ".env.neon"
    fields = f"dbname=test user=test password={secrets.token_hex()}"
    env = {
        "NEON_DIRECT_URL": f"host=ep-demo.example.neon.tech {fields}",
        "NEON_POOLED_URL": f"host=ep-demo-pooler.example.neon.tech {fields}",
    }
    for target, key in (
        ("neon", "NEON_DIRECT_URL"),
        ("neon-pooled", "NEON_POOLED_URL"),
    ):
        options = conninfo_to_dict(database_override(target, path, env)["DATABASE_URL"])
        assert options["host"] == conninfo_to_dict(env[key])["host"]
        assert options["sslmode"] == "verify-full"
    path.write_text("\n".join(f"{k}={v}" for k, v in env.items()))
    for key in env:
        with pytest.raises(RuntimeError):
            database_override("neon", path, {key: env[key]})
