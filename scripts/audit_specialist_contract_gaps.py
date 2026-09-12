"""Run the six offline probes that define the pre-refactor semantic baseline.

This command never calls Spark or a deployed agent. It evaluates the current
request builders against workflow entry validators and uses a temporary SQLite
database for the context and write-lock probes.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tempfile
from pathlib import Path

import yaml
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.persistence.base import Base  # noqa: E402
from app.persistence.models import Project, ProjectObject, User  # noqa: E402
from app.persistence.repositories import ProjectMemoryRepository  # noqa: E402
from app.services.demo_agents import (  # noqa: E402
    DirectAgentSourceRequiredError,
    build_direct_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)
from app.services.specialist_tasks import prepare_specialist_task  # noqa: E402


def _validator(filename: str):
    document = yaml.safe_load((ROOT / "docs" / "Agent" / filename).read_text(encoding="utf-8"))
    node = next(item for item in document["flowData"]["nodes"] if item["data"].get("label") == "N02_PARSE_VALIDATE")
    tree = ast.parse(node["data"]["nodeParam"]["code"])
    allowed_imports = {"json", "re"}
    for item in ast.walk(tree):
        if isinstance(item, ast.Import):
            assert all(alias.name in allowed_imports for alias in item.names)
        if isinstance(item, ast.ImportFrom):
            assert item.module in allowed_imports
    scope: dict[str, object] = {}
    exec(compile(tree, f"{filename}:N02_PARSE_VALIDATE", "exec"), scope)
    return scope["main"]


def _gate_summary(result: dict) -> dict:
    return {
        "route": result.get("route"),
        "request_status": result.get("request_status"),
        "errors": json.loads(result.get("request_errors_json", result.get("errors_json", "[]"))),
        "questions": json.loads(result.get("questions_json", "[]")),
    }


def run_probes() -> list[dict]:
    observations: list[dict] = []

    ag02_validator = _validator("AG02_ExperimentDesign_DEV_v0.2.yml")
    request = build_direct_agent_request(get_demo_agent_spec("ag02"), user_query="请帮我设计实验")
    preparation = prepare_specialist_task(
        agent_key="ag02", user_message="请帮我设计实验", previous_state=None,
        project_context=None, selected_context=None, attachments=None,
    )
    observations.append(
        {
            "id": "AG02_EMPTY_DATA",
            "expected_after_refactor": "need_user_input before provider call",
            "dataset_conditions": request.payload["dataset_conditions"],
            "local_preparation_status": preparation.status,
            "local_questions": preparation.questions,
            "workflow_gate": _gate_summary(ag02_validator(request.model_dump_json())),
        }
    )

    ag03_validator = _validator("AG03_ResultValidation_DEV_v0.2.yml")
    request = build_direct_agent_request(
        get_demo_agent_spec("ag03"),
        user_query="请汇总这组结果",
        prepared_inputs={
            "analysis_mode": "descriptive",
            "metrics": ["dice"],
            "structured_results": [
                {"experiment_id": "baseline", "metric_name": "dice", "value": 0.7}
            ],
        },
    )
    preparation = prepare_specialist_task(
        agent_key="ag03", user_message="请验证这些结果", previous_state=None,
        project_context=None, selected_context=None, attachments=None,
    )
    observations.append(
        {
            "id": "AG03_DIRECT_FIELDS",
            "expected_after_refactor": "local readiness questions before provider call; complete descriptive input passes the exported validator",
            "empty_request_local_preparation_status": preparation.status,
            "empty_request_local_questions": preparation.questions,
            "complete_descriptive_workflow_gate": _gate_summary(ag03_validator(request.model_dump_json())),
        }
    )

    request = build_standalone_ag03_request(
        session_id="audit",
        user_query="请汇总结果",
        hypothesis=None,
        experiment_description="离线虚构探针",
        structured_results=[{"experiment_id": "baseline", "metric_name": "dice", "value": 0.7}],
    )
    observations.append(
        {
            "id": "AG03_OPTIONAL_HYPOTHESIS",
            "expected_after_refactor": "descriptive mode succeeds without a hypothesis",
            "workflow_gate": _gate_summary(ag03_validator(request.model_dump_json())),
        }
    )

    ag04_validator = _validator("AG04_AcademicOutput_DEV_v0.2.yml")
    preparation = prepare_specialist_task(
        agent_key="ag04", user_message="请帮我撰写论文结果部分", previous_state=None,
        project_context=None, selected_context=None, attachments=None,
    )
    try:
        request = build_direct_agent_request(get_demo_agent_spec("ag04"), user_query="请帮我撰写论文结果部分")
        source = request.context_snapshot.get("relevant_objects", {}).get("conclusions", [None])[0]
        gate = _gate_summary(ag04_validator(request.model_dump_json()))
    except DirectAgentSourceRequiredError:
        source = None
        gate = {"route": None, "request_status": "need_user_input", "errors": [], "questions": preparation.questions}
    observations.append(
        {
            "id": "AG04_INSTRUCTION_AS_CONCLUSION",
            "expected_after_refactor": "need_user_input with no fabricated source object",
            "local_preparation_status": preparation.status,
            "source": source,
            "workflow_gate": gate,
        }
    )

    with tempfile.TemporaryDirectory(prefix="zhiyan-audit-") as folder:
        database_path = Path(folder) / "probe.db"
        engine = create_engine(f"sqlite:///{database_path.as_posix()}", connect_args={"timeout": 0.1})
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)

        with factory() as session:
            user = User(username="offline-audit", password_hash="unused", role="user", status="active")
            session.add(user)
            session.flush()
            project = Project(
                project_id="PRJ-AUDIT",
                owner_user_id=user.id,
                project_name="offline",
                owner_display_name="offline",
                research_domain_json=[],
                project_stage="research_positioning",
                project_status="active",
                research_constraints_json=[],
                privacy_json={
                    "contains_sensitive_data": False,
                    "deidentification_confirmed": True,
                    "blocked_fields": [],
                },
            )
            session.add(project)
            session.flush()
            session.add(
                ProjectObject(
                    object_id="CON-AUDIT",
                    project_id=project.project_id,
                    object_collection="conclusions",
                    object_type="conclusion",
                    object_status="user_confirmed",
                    confirmation_status="user_confirmed",
                    object_json={
                        "conclusion_id": "CON-AUDIT",
                        "statement": "AUDIT_BODY_SENTINEL",
                        "confirmation_status": "user_confirmed",
                        "evidence_ids": ["EVD-AUDIT"],
                    },
                )
            )
            repository = ProjectMemoryRepository(session)
            chats = [repository.create_chat(user.id, "ag01", project_id=None, title="offline") for _ in range(2)]
            session.commit()
            execution_context = repository.get_agent_execution_context(project.project_id, ["CON-AUDIT"])
            direct_request = build_direct_agent_request(
                get_demo_agent_spec("ag04"),
                user_query="请整理所选结论",
                project_context=repository.get_project_context(project.project_id),
                selected_context=execution_context.model_dump(mode="json"),
            )
            observations.append(
                {
                    "id": "SELECTED_BODY_IN_EXECUTION_CONTEXT",
                    "expected_after_refactor": "selected confirmed object body is present only in AgentExecutionContext",
                    "sentinel_present": "AUDIT_BODY_SENTINEL" in direct_request.model_dump_json(),
                    "source_object_ids_present": direct_request.context_snapshot.get("source_object_ids") == ["CON-AUDIT"],
                    "evidence_ids_present": direct_request.context_snapshot.get("evidence_ids") == ["EVD-AUDIT"],
                }
            )

        with factory() as first, factory() as second:
            ProjectMemoryRepository(first).append_chat_message(
                chats[0].chat_id, user.id, role="user", content="audit", source_type="user"
            )
            try:
                ProjectMemoryRepository(second).append_chat_message(
                    chats[1].chat_id, user.id, role="user", content="audit", source_type="user"
                )
                lock_observed = False
            except OperationalError as error:
                lock_observed = "database is locked" in str(error)
                second.rollback()
            observations.append(
                {
                    "id": "WRITE_TRANSACTION_HELD",
                    "expected_after_refactor": "second write succeeds during provider execution",
                    "second_chat_write_locked": lock_observed,
                    "note": "The temporary SQLite timeout is 0.1 seconds; this proves the transaction mechanism, not production load capacity.",
                }
            )
            first.rollback()
        engine.dispose()

    return observations


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="Optional JSON output path")
    args = parser.parse_args()
    result = {
        "scope": "offline builders + exported validators + temporary SQLite",
        "provider_calls": 0,
        "observations": run_probes(),
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
