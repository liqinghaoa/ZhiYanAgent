#!/usr/bin/env python3
"""Build the redacted R5.6 AG00-to-specialist integration matrix offline."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.schemas.enums import ProjectStage  # noqa: E402
from app.schemas.router import RoutingInput  # noqa: E402
from app.services.demo_agents import (  # noqa: E402
    build_direct_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)
from app.services.router import DeterministicRouter  # noqa: E402
from app.services.specialist_tasks import prepare_specialist_task  # noqa: E402


EXPORTS = {
    "ag01": "AG01_ResearchInsight_DEV_v2.0.yml",
    "ag02": "AG02_ExperimentDesign_DEV_v0.2.yml",
    "ag03": "AG03_ResultValidation_DEV_v0.2.yml",
    "ag04": "AG04_AcademicOutput_DEV_v0.2.yml",
}
TASK_TYPES = {
    "ag01": "research_insight",
    "ag02": "experiment_design",
    "ag03": "result_validation",
    "ag04": "academic_output",
}


def _main_for(filename: str, label: str):
    document = yaml.safe_load((ROOT / "docs" / "Agent" / filename).read_text(encoding="utf-8"))
    node = next(item for item in document["flowData"]["nodes"] if item["data"].get("label") == label)
    scope: dict[str, object] = {}
    exec(compile(ast.parse(node["data"]["nodeParam"]["code"]), f"{filename}:{label}", "exec"), scope)
    return scope["main"]


def _requests() -> dict[str, object]:
    ag01 = build_direct_agent_request(
        get_demo_agent_spec("ag01"),
        user_query="研究主题：医学图像分割混合模型\n研究范围：公开论文中的性能与局限\n检索范围：KB03 论文语料与已上传公开文献",
        prepared_inputs={
            "research_topic": "医学图像分割中 CNN-Transformer 混合模型",
            "source_scope": "公开论文语料与用户明确指定资料",
        },
    )
    ag02 = build_direct_agent_request(
        get_demo_agent_spec("ag02"),
        user_query="请设计脱敏医学图像分割对比实验。",
        prepared_inputs={
            "research_question": "混合模型是否提高 Dice 并控制 HD95？",
            "dataset_conditions": ["按患者划分训练、验证和测试集", "仅使用脱敏数据"],
            "baselines": ["U-Net", "纯 CNN 基线"],
            "metrics": ["Dice", "HD95"],
            "resource_constraints": ["单张 24GB GPU", "训练不超过 24 小时"],
        },
    )
    ag03 = build_standalone_ag03_request(
        session_id="r5-integration-audit",
        user_query="请汇总脱敏演示结果。",
        analysis_mode="descriptive",
        hypothesis=None,
        experiment_description=None,
        structured_results=[
            {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72},
            {"experiment_id": "hybrid", "metric_name": "Dice", "value": 0.79},
        ],
    )
    ag04 = build_direct_agent_request(
        get_demo_agent_spec("ag04"),
        user_query="请基于已确认结果整理学术草稿。",
        selected_context={
            "selected_object_refs": {"result_ids": ["RES-R5-001"]},
            "relevant_objects": {"results": [{
                "result_id": "RES-R5-001",
                "value": 0.79,
                "object_status": "validated",
                "confirmation_status": "validated",
            }]},
        },
    )
    return {"ag01": ag01, "ag02": ag02, "ag03": ag03, "ag04": ag04}


def _validator_result(agent_key: str, request) -> dict:
    filename = EXPORTS[agent_key]
    if agent_key == "ag01":
        parsed = _main_for(filename, "N01_PARSE_REQUEST")(request.model_dump_json())
        validated = _main_for(filename, "N02_VALIDATE_REQUEST")(
            request.model_dump_json(),
            parsed["parse_ok"],
            parsed["error_code"],
            parsed["error_message"],
        )
        return {
            "passed": bool(parsed["parse_ok"] and validated["validation_ok"]),
            "status": validated["validation_status"],
        }
    result = _main_for(filename, "N02_PARSE_VALIDATE")(request.model_dump_json())
    status = result.get("request_status") or result.get("route")
    return {
        "passed": status == "success",
        "status": status,
    }


def _stage_matrix() -> list[dict]:
    router = DeterministicRouter()
    cases = [
        ("ag01", "research_positioning"),
        ("ag02", "research_positioning"),
        ("ag03", "experiment_execution_external"),
        ("ag04", "conclusion_validation"),
    ]
    matrix = []
    for agent_key, stage in cases:
        decision = router.decide(RoutingInput(
            task_type=TASK_TYPES[agent_key],
            project_id="PRJ-R5-INTEGRATION",
            project_stage=stage,
            research_topic="脱敏研究主题" if agent_key == "ag01" else None,
            research_background="脱敏研究背景" if agent_key == "ag01" else None,
            requested_tasks=["research_gap"] if agent_key == "ag01" else [],
        ))
        matrix.append({
            "agent": agent_key.upper(),
            "project_stage": stage,
            "decision_status": decision.decision_status.value,
            "route_target": decision.route_target.value,
            "suggested_next_agent": decision.suggested_next_agent,
            "passed": decision.decision_status.value == "ready",
        })
    premature = router.decide(RoutingInput(
        task_type="academic_output",
        project_id="PRJ-R5-INTEGRATION",
        project_stage="result_analysis",
    ))
    matrix.append({
        "agent": "AG04",
        "project_stage": "result_analysis",
        "decision_status": premature.decision_status.value,
        "route_target": premature.route_target.value,
        "suggested_next_agent": premature.suggested_next_agent,
        "passed": premature.decision_status.value == "blocked" and premature.suggested_next_agent == "AG03",
    })
    return matrix


def _missing_input_matrix() -> list[dict]:
    messages = {
        "ag01": "请分析这个研究方向。",
        "ag02": "请帮我设计实验。",
        "ag03": "请分析实验结果。",
        "ag04": "请撰写论文结果部分。",
    }
    return [
        {
            "agent": agent_key.upper(),
            "status": result.status,
            "question_fields": [item["field"] for item in result.questions],
            "provider_called": False,
            "passed": result.status == "need_user_input" and bool(result.questions),
        }
        for agent_key, message in messages.items()
        for result in [prepare_specialist_task(
            agent_key=agent_key,
            user_message=message,
            previous_state=None,
            project_context=None,
            selected_context=None,
            attachments=None,
        )]
    ]


def build_report() -> dict:
    settings = get_settings()
    requests = _requests()
    request_matrix = []
    for agent_key, request in requests.items():
        validation = _validator_result(agent_key, request)
        request_matrix.append({
            "agent": agent_key.upper(),
            "task_type": request.task_type.value,
            "caller_agent_id": request.caller.agent_id,
            "caller_agent_version": request.caller.agent_version,
            "root_fields": sorted(type(request).model_fields),
            "payload_fields": sorted(request.payload),
            "export_validator_status": validation["status"],
            "passed": validation["passed"],
        })
    runtime_matrix = [
        {
            "agent": agent_key.upper(),
            "configuration_complete": all((
                settings.xingchen_workflow_api_base,
                settings.xingchen_api_key,
                settings.xingchen_api_secret,
                getattr(settings, get_demo_agent_spec(agent_key).flow_setting_name),
            )),
            "streaming_enabled": True,
            "passed": all((
                settings.xingchen_workflow_api_base,
                settings.xingchen_api_key,
                settings.xingchen_api_secret,
                getattr(settings, get_demo_agent_spec(agent_key).flow_setting_name),
            )),
        }
        for agent_key in EXPORTS
    ]
    stages = _stage_matrix()
    missing = _missing_input_matrix()
    all_rows = [*request_matrix, *runtime_matrix, *stages, *missing]
    return {
        "scope": "R5.6 AG00 stage gates, questions, runtime readiness and exported request contracts",
        "provider_calls": 0,
        "contains_secrets_or_raw_business_content": False,
        "all_passed": all(item["passed"] for item in all_rows),
        "stage_gate_matrix": stages,
        "missing_input_matrix": missing,
        "runtime_matrix": runtime_matrix,
        "request_contract_matrix": request_matrix,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = build_report()
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
