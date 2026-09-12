"""Regression tests for the offline R5 platform-export inventory."""

from __future__ import annotations

from scripts.audit_platform_readiness import build_inventory


def test_export_inventory_identifies_workflows_models_and_current_gaps() -> None:
    inventory = build_inventory()

    assert inventory["platform_agent_ag00"]["export_status"] == "not_available"
    assert inventory["missing_expected_exports"] == []
    workflows = {workflow["agent"]: workflow for workflow in inventory["workflows"]}
    assert inventory["ag01_export_version"] == "v3.0"
    assert workflows["AG01"]["export_file"] == "AG01_ResearchInsight_DEV_v3.0.yml"
    assert workflows["AG01"]["node_count"] == 16
    assert set(workflows) == {"AG01", "AG02", "AG03", "AG04"}
    assert all(
        workflow["models"] == [{"provider": "spark", "domain": "4.0Ultra", "display_names": workflow["models"][0]["display_names"]}]
        for workflow in workflows.values()
    )
    ag01_binding = workflows["AG01"]["knowledge_base_bindings"]
    assert [binding["name"] for binding in ag01_binding] == [
        "KB01_Auth_DEV_v01",
        "KB03_Paper_DEV_v01",
    ]
    for agent in ("AG02", "AG03", "AG04"):
        binding = workflows[agent]["knowledge_base_bindings"]
        assert len(binding) == 1
        assert binding[0]["name"] == "KB02_Method_DEV_v01"
        assert binding[0]["file_count"] == 8
    assert inventory["knowledge_base_acceptance"]["confirmed_from_exports"] == [
        "KB01_Auth_DEV_v01",
        "KB02_Method_DEV_v01",
        "KB03_Paper_DEV_v01",
    ]
    assert inventory["knowledge_base_acceptance"]["status"] == "bindings_ready_retrieval_deferred"
    assert inventory["audit_status"] == "ready"
    assert inventory["failed_agents"] == []
    assert workflows["AG01"]["identity_checks"]["filename_matches_workflow_name"] is True
    assert workflows["AG01"]["identity_checks"]["legacy_response_version_absent"] is True
    assert workflows["AG01"]["knowledge_base_check"]["missing_required_prefixes"] == []
    assert all(workflow["audit_passed"] for workflow in workflows.values())


def test_inventory_is_redacted_and_contains_no_platform_account_fields() -> None:
    serialized = str(build_inventory())
    assert "userId" not in serialized
    assert "uid" not in serialized
    assert "address" not in serialized
    assert "repository_id" not in serialized


def test_inventory_marks_the_historical_ag01_v20_export_port_drift() -> None:
    inventory = build_inventory(ag01_export_version="v2.0")
    ag01 = next(item for item in inventory["workflows"] if item["agent"] == "AG01")
    assert inventory["ag01_export_version"] == "v2.0"
    assert ag01["export_file"] == "AG01_ResearchInsight_DEV_v2.0.yml"
    assert ag01["workflow_name"] == "AG01_ResearchInsight_DEV_v2.0"
    # v2.0 is retained as a historical export.  The later port-integrity audit
    # must expose its stale KB output references rather than certify it.
    assert ag01["audit_passed"] is False
    assert ag01["reference_integrity"]["passed"] is False
    assert len(ag01["reference_integrity"]["mismatches"]) == 6
