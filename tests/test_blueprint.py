"""Keep the existing Free service and provider activation independent."""

from pathlib import Path

import yaml


def test_render_free_preserves_dashboard_settings():
    blueprint = yaml.safe_load((Path(__file__).parents[1] / "render.yaml").read_text())
    assert set(blueprint) == {"services"}
    (service,) = blueprint["services"]
    assert service["name"] == "thinkaway"
    assert service["type"] == "web" and service["runtime"] == "docker"
    assert service["plan"] == "free" and service["numInstances"] == 1
    assert service["autoDeployTrigger"] == "off"
    assert service["healthCheckPath"] == "/health"
    assert not {"disk", "scaling"}.intersection(service)
    fixed = {
        "THINKAWAY_DB": "neon",
        "LOW_MEMORY_MODE": "true",
        "COOKIE_SECURE": "true",
        "MCP_TRANSPORT": "stdio",
    }
    manual = {
        "NEON_DIRECT_URL",
        "NEON_POOLED_URL",
        "LLM_PROVIDER",
        "USE_MOCK_DATA",
        "LANGSMITH_TRACING",
    }
    entries = service["envVars"]
    assert len(entries) == len(fixed) + len(manual)
    for key, value in fixed.items():
        assert {"key": key, "value": value} in entries
    for key in manual:
        assert {"key": key, "sync": False} in entries
