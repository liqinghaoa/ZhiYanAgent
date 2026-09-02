# -*- coding: utf-8 -*-
"""N92_PACKAGE_OUTPUT_ERROR: final public failure wrapper for AG03."""

import json
from datetime import datetime, timezone


ERROR_CODES = {
    "E100_INVALID_REQUEST", "E101_MISSING_REQUIRED_FIELD",
    "E102_SCHEMA_VALIDATION_FAILED", "E103_UNSUPPORTED_TASK_TYPE",
    "E200_PROJECT_NOT_FOUND", "E201_PROJECT_VERSION_CONFLICT",
    "E202_OBJECT_NOT_FOUND", "E203_OBJECT_STATUS_NOT_ALLOWED",
    "E300_AGENT_UNAVAILABLE", "E301_WORKFLOW_TIMEOUT",
    "E302_SUBFLOW_FAILED", "E303_TOOL_FAILED",
    "E400_NO_RELEVANT_EVIDENCE", "E401_CITATION_VALIDATION_FAILED",
    "E402_INSUFFICIENT_EVIDENCE", "E500_SENSITIVE_DATA_REJECTED",
    "E501_OUT_OF_SCOPE",
}
RESPONSE_STATUSES = {
    "success", "partial_success", "need_user_input", "failed", "blocked"
}


def loads(value, default):
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def safe_id_list(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        text = str(item).strip()
        head, separator, tail = text.partition("-")
        if text and separator and head.isupper() and tail:
            result.append(text)
    return result


def normalize_error(item):
    if not isinstance(item, dict):
        item = {}
    code = str(
        item.get("error_code")
        or item.get("code")
        or "E102_SCHEMA_VALIDATION_FAILED"
    )
    if code not in ERROR_CODES:
        code = "E102_SCHEMA_VALIDATION_FAILED"
    return {
        "error_code": code,
        "message": str(item.get("message") or "AG03输出未通过专业校验。"),
        "field": str(item["field"]) if item.get("field") is not None else None,
        "recoverable": bool(item.get("recoverable", True)),
        "suggested_action": (
            str(item["suggested_action"])
            if item.get("suggested_action") is not None
            else None
        ),
    }


def normalize_warning(item):
    if not isinstance(item, dict):
        item = {}
    return {
        "warning_code": str(
            item.get("warning_code")
            or item.get("code")
            or "W399_GENERAL_WARNING"
        ),
        "message": str(item.get("message") or "AG03输出校验产生警告。"),
        "affected_object_ids": safe_id_list(item.get("affected_object_ids")),
        "suggested_action": (
            str(item["suggested_action"])
            if item.get("suggested_action") is not None
            else None
        ),
    }


def main(
    request_id,
    trace_id,
    project_id,
    base_project_version,
    desired_status,
    failure_summary,
    errors_json,
    warnings_json,
):
    now = datetime.now(timezone.utc)
    status = str(desired_status or "failed")
    if status not in RESPONSE_STATUSES:
        status = "failed"
    summary = str(
        failure_summary or "AG03分析结果经过自动修复后仍未通过专业校验。"
    )
    summary += (
        " 本内容由AI辅助生成，仅供科研参考，需由研究人员结合原始结果和专业判断进行复核。"
    )
    raw_errors = loads(errors_json, [])
    raw_warnings = loads(warnings_json, [])
    errors = [normalize_error(item) for item in raw_errors]
    warnings = [normalize_warning(item) for item in raw_warnings]
    if not errors:
        errors = [{
            "error_code": "E102_SCHEMA_VALIDATION_FAILED",
            "message": "AG03输出未通过专业校验。",
            "field": None,
            "recoverable": True,
            "suggested_action": "请检查最终响应包装和结果校验节点后重试。",
        }]
    try:
        version = int(base_project_version)
    except (TypeError, ValueError):
        version = 1
    if version < 1:
        version = 1
    response = {
        "schema_version": "1.0.0",
        "response_id": "RSP-AG03-" + now.strftime("%Y%m%d%H%M%S%f"),
        "request_id": str(request_id or ""),
        "trace_id": str(trace_id or ""),
        "project_id": str(project_id or ""),
        "base_project_version": version,
        "agent_id": "AG03_ResultValidation",
        "agent_version": "0.1.0-dev",
        "task_type": "result_validation",
        "status": status,
        "summary_text": summary,
        "artifacts": [],
        "evidence": [],
        "memory_updates": [],
        "warnings": warnings,
        "errors": errors,
        "next_actions": [],
        "quality": {
            "schema_valid": True,
            "citation_check": "not_required",
            "evidence_coverage": None,
            "needs_human_review": True,
        },
        "created_at": now.isoformat(),
    }
    return {
        "response_json": json.dumps(
            response, ensure_ascii=False, separators=(",", ":")
        ),
        "summary_text": summary,
        "status": status,
    }
