# -*- coding: utf-8 -*-

import json


ALLOWED_ANALYSES = {
    "descriptive_summary",
    "model_comparison",
    "ablation_interpretation",
    "statistical_testing",
    "visualization",
    "hypothesis_validation"
}

ALLOWED_HYPOTHESIS_STATUSES = {
    "user_confirmed",
    "expert_confirmed",
    "validated",
    "partially_supported"
}

ALLOWED_PLAN_STATUSES = {
    "user_confirmed",
    "expert_confirmed",
    "validated"
}


def dumps(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":")
    )


def make_error(
    code,
    message,
    field,
    recoverable=True,
    suggested_action="",
    actual_value=None
):
    result = {
        "error_code": code,
        "message": message,
        "field": field,
        "recoverable": recoverable,
        "suggested_action": suggested_action
    }
    if actual_value is not None:
        result["actual_value"] = actual_value
    return result


def make_warning(
    code,
    message,
    affected=None,
    suggested_action=""
):
    return {
        "warning_code": code,
        "message": message,
        "affected_object_ids": affected or [],
        "suggested_action": suggested_action
    }


def as_list(value):
    return value if isinstance(value, list) else []


def as_object(value):
    return value if isinstance(value, dict) else {}


def object_id(item, keys):
    if not isinstance(item, dict):
        return ""

    for key in keys:
        value = item.get(key)

        if value not in (None, ""):
            return str(value)

    return ""


def collect_context_list(context, keys):
    for key in keys:
        value = context.get(key)

        if isinstance(value, list):
            return value

    # ProjectContextSnapshot 的正式对象集合由 AG00 放在
    # relevant_objects 中；不能只查找已废弃的扁平上下文字段。
    relevant_objects = context.get("relevant_objects")

    if isinstance(relevant_objects, dict):
        for key in keys:
            value = relevant_objects.get(key)

            if isinstance(value, list):
                return value

    elif isinstance(relevant_objects, list):
        return relevant_objects

    selected_objects = context.get("selected_objects")

    if isinstance(selected_objects, list):
        return selected_objects

    project_objects = context.get("project_objects")

    if isinstance(project_objects, dict):
        for key in keys:
            value = project_objects.get(key)

            if isinstance(value, list):
                return value

    return []


def collect_context_object(context, keys):
    for key in keys:
        value = context.get(key)

        if isinstance(value, dict):
            return value

    # 与列表对象相同，支持公共快照中的 relevant_objects 容器。
    relevant_objects = context.get("relevant_objects")

    if isinstance(relevant_objects, dict):
        for key in keys:
            value = relevant_objects.get(key)

            if isinstance(value, dict):
                return value

    project_objects = context.get("project_objects")

    if isinstance(project_objects, dict):
        for key in keys:
            value = project_objects.get(key)

            if isinstance(value, dict):
                return value

    return {}


def is_confirmed(item, allowed_statuses):
    if not isinstance(item, dict):
        return False

    object_status = item.get("object_status")
    confirmation_status = item.get("confirmation_status")

    if object_status in allowed_statuses:
        return True

    return confirmation_status in {
        "user_confirmed",
        "expert_confirmed"
    }


def main(effective_request_json):
    errors = []
    warnings = []

    try:
        request = json.loads(effective_request_json)

        if not isinstance(request, dict):
            raise ValueError("AgentRequest必须是JSON对象")

    except Exception as exc:
        errors.append(
            make_error(
                "E100_INVALID_REQUEST",
                "AgentRequest解析失败：" + str(exc),
                "request_json",
                False,
                "检查输入是否为使用双引号的合法JSON"
            )
        )

        return {
            "request_status": "failed",
            "request_errors_json": dumps(errors),
            "request_warnings_json": "[]",
            "request_id": "",
            "trace_id": "",
            "project_id": "",
            "base_project_version": 0,
            "user_query": "",
            "hypothesis_ids_json": "[]",
            "experiment_plan_id": "",
            "result_file_refs_json": "[]",
            "structured_results_json": "[]",
            "metric_ids_json": "[]",
            "requested_analyses_json": "[]",
            "hypotheses_json": "[]",
            "experiment_plan_json": "{}",
            "metrics_json": "[]",
            "input_files_json": "[]"
        }

    required_top_fields = [
        "schema_version",
        "request_id",
        "trace_id",
        "project_id",
        "base_project_version",
        "task_type",
        "user_query",
        "context_snapshot",
        "payload",
        "caller",
        "created_at"
    ]

    for field in required_top_fields:
        if field not in request:
            errors.append(
                make_error(
                    "E101_MISSING_REQUIRED_FIELD",
                    "缺少AgentRequest必填字段：" + field,
                    field,
                    True,
                    "由AG00补充公共AgentRequest字段"
                )
            )

    task_type = request.get("task_type")

    if task_type and task_type != "result_validation":
        errors.append(
            make_error(
                "E103_UNSUPPORTED_TASK_TYPE",
                (
                    "AG03仅支持result_validation任务；"
                    "收到task_type=" + str(task_type)
                ),
                "task_type",
                False,
                "由AG00重新执行任务路由",
                task_type
            )
        )

    context = as_object(
        request.get("context_snapshot")
    )

    payload = as_object(
        request.get("payload")
    )

    input_files = as_list(
        request.get("input_files")
    )

    hypothesis_ids = [
        str(item)
        for item in as_list(payload.get("hypothesis_ids"))
        if item not in (None, "")
    ]

    experiment_plan_id = str(
        payload.get("experiment_plan_id") or ""
    )

    result_file_refs = [
        str(item)
        for item in as_list(payload.get("result_file_refs"))
        if item not in (None, "")
    ]

    structured_results = as_list(
        payload.get("structured_results")
    )

    input_file_ids = {
        str(item.get("file_id"))
        for item in input_files
        if isinstance(item, dict)
        and str(item.get("file_id") or "").startswith("FILE-")
    }

    for file_id in result_file_refs:
        if not file_id.startswith("FILE-"):
            errors.append(
                make_error(
                    "E102_SCHEMA_VALIDATION_FAILED",
                    "result_file_refs只能包含FILE-*引用：" + file_id,
                    "payload.result_file_refs",
                    True,
                    "使用服务端上传接口返回的FILE-*标识"
                )
            )
        elif file_id not in input_file_ids:
            errors.append(
                make_error(
                    "E202_OBJECT_NOT_FOUND",
                    "结果文件引用未出现在input_files中：" + file_id,
                    "payload.result_file_refs",
                    True,
                    "由AG00同时传入经过项目归属校验的FileRef"
                )
            )

    for row_index, row in enumerate(structured_results):
        if not isinstance(row, dict):
            continue

        source_file_id = str(
            row.get("source_file_id")
            or row.get("source_file")
            or ""
        )

        if source_file_id and source_file_id not in input_file_ids:
            errors.append(
                make_error(
                    "E202_OBJECT_NOT_FOUND",
                    "结构化结果的来源文件未出现在input_files中：" + source_file_id,
                    "payload.structured_results[%d].source_file_id" % row_index,
                    True,
                    "移除无效来源，或传入对应的项目FileRef"
                )
            )

    metric_ids = [
        str(item)
        for item in as_list(payload.get("metric_ids"))
        if item not in (None, "")
    ]

    requested_analyses = [
        str(item)
        for item in as_list(payload.get("requested_analyses"))
        if item not in (None, "")
    ]

    if not result_file_refs and not structured_results:
        errors.append(
            make_error(
                "E101_MISSING_REQUIRED_FIELD",
                "需要结果文件或结构化实验结果",
                "payload.result_file_refs|payload.structured_results",
                True,
                "上传结果文件或提供structured_results"
            )
        )

    if not metric_ids:
        errors.append(
            make_error(
                "E101_MISSING_REQUIRED_FIELD",
                "缺少评价指标ID",
                "payload.metric_ids",
                True,
                "由AG00读取AG02生成的评价指标定义"
            )
        )

    valid_analyses = []

    for analysis in requested_analyses:
        if analysis in ALLOWED_ANALYSES:
            valid_analyses.append(analysis)
        else:
            warnings.append(
                make_warning(
                    "W301_UNSUPPORTED_ANALYSIS_IGNORED",
                    "忽略未登记的分析类型：" + analysis,
                    [],
                    "使用公共AG03 requested_analyses类型"
                )
            )

    if not valid_analyses:
        valid_analyses = [
            "descriptive_summary"
        ]

    requires_hypothesis_validation = (
        "hypothesis_validation" in valid_analyses
    )

    if requires_hypothesis_validation and not hypothesis_ids:
        errors.append(
            make_error(
                "E101_MISSING_REQUIRED_FIELD",
                "假设验证需要至少一个研究假设ID",
                "payload.hypothesis_ids",
                True,
                "由AG00读取已确认的AG02研究假设，或由用户明确提供待验证假设"
            )
        )

    if requires_hypothesis_validation and not experiment_plan_id:
        errors.append(
            make_error(
                "E101_MISSING_REQUIRED_FIELD",
                "假设验证需要对应实验方案ID",
                "payload.experiment_plan_id",
                True,
                "由AG00读取用户已确认的实验方案，或由用户明确提供实验方案"
            )
        )

    all_hypothesis_objects = collect_context_list(
        context,
        [
            "hypotheses",
            "research_hypotheses"
        ]
    )

    selected_hypotheses = []

    for hypothesis_id in hypothesis_ids:
        matched = None

        for item in all_hypothesis_objects:
            current_id = object_id(
                item,
                ["hypothesis_id"]
            )

            if current_id == hypothesis_id:
                matched = item
                break

        if matched is None:
            errors.append(
                make_error(
                    "E202_OBJECT_NOT_FOUND",
                    "未在context_snapshot中找到假设：" + hypothesis_id,
                    "context_snapshot.hypotheses",
                    True,
                    "由AG00从ProjectMemory读取完整Hypothesis对象"
                )
            )
            continue

        if not is_confirmed(
            matched,
            ALLOWED_HYPOTHESIS_STATUSES
        ):
            errors.append(
                make_error(
                    "E203_OBJECT_STATUS_NOT_ALLOWED",
                    "假设尚未经过用户或专家确认：" + hypothesis_id,
                    "context_snapshot.hypotheses.object_status",
                    True,
                    "先由AG00完成AG02方案确认流程"
                )
            )
            continue

        selected_hypotheses.append(matched)

    experiment_plan = collect_context_object(
        context,
        [
            "experiment_plan",
            "selected_experiment_plan"
        ]
    )

    if not experiment_plan:
        plan_list = collect_context_list(
            context,
            ["experiment_plans"]
        )

        for item in plan_list:
            current_id = object_id(
                item,
                [
                    "experiment_plan_id",
                    "plan_id"
                ]
            )

            if current_id == experiment_plan_id:
                experiment_plan = item
                break

    if experiment_plan_id:
        actual_plan_id = object_id(
            experiment_plan,
            [
                "experiment_plan_id",
                "plan_id"
            ]
        )

        if not experiment_plan or actual_plan_id != experiment_plan_id:
            errors.append(
                make_error(
                    "E202_OBJECT_NOT_FOUND",
                    "未在context_snapshot中找到实验方案：" +
                    experiment_plan_id,
                    "context_snapshot.experiment_plan",
                    True,
                    "由AG00读取对应ExperimentPlan对象"
                )
            )
        elif not is_confirmed(
            experiment_plan,
            ALLOWED_PLAN_STATUSES
        ):
            errors.append(
                make_error(
                    "E203_OBJECT_STATUS_NOT_ALLOWED",
                    "实验方案尚未经过用户或专家确认：" +
                    experiment_plan_id,
                    "context_snapshot.experiment_plan.object_status",
                    True,
                    "先由AG00完成实验方案确认"
                )
            )

    all_metrics = collect_context_list(
        context,
        [
            "evaluation_metrics",
            "metrics"
        ]
    )

    selected_metrics = []

    for metric_id in metric_ids:
        matched = None

        for item in all_metrics:
            current_id = object_id(
                item,
                ["metric_id"]
            )

            if current_id == metric_id:
                matched = item
                break

        if matched is None:
            errors.append(
                make_error(
                    "E202_OBJECT_NOT_FOUND",
                    "未找到评价指标定义：" + metric_id,
                    "context_snapshot.evaluation_metrics",
                    True,
                    "由AG00读取AG02生成的EvaluationMetric对象"
                )
            )
        else:
            selected_metrics.append(matched)

    # 隐私阻断
    for file_ref in input_files:
        if not isinstance(file_ref, dict):
            continue

        if file_ref.get("privacy_level") == "sensitive_rejected":
            errors.append(
                make_error(
                    "E500_SENSITIVE_DATA_REJECTED",
                    "结果文件被标记为sensitive_rejected",
                    "input_files.privacy_level",
                    False,
                    "移除敏感文件并提供脱敏版本"
                )
            )

    has_sensitive_error = any(
        item.get("error_code") == "E500_SENSITIVE_DATA_REJECTED"
        for item in errors
    )

    has_fatal_error = any(
        item.get("error_code") in {
            "E100_INVALID_REQUEST",
            "E102_SCHEMA_VALIDATION_FAILED",
            "E103_UNSUPPORTED_TASK_TYPE"
        }
        for item in errors
    )

    if has_sensitive_error:
        request_status = "blocked"
    elif has_fatal_error:
        request_status = "failed"
    elif errors:
        request_status = "need_user_input"
    else:
        request_status = "success"

    return {
        "request_status": request_status,
        "request_errors_json": dumps(errors),
        "request_warnings_json": dumps(warnings),
        "request_id": str(request.get("request_id") or ""),
        "trace_id": str(request.get("trace_id") or ""),
        "project_id": str(request.get("project_id") or ""),
        "base_project_version": int(
            request.get("base_project_version") or 0
        ),
        "user_query": str(request.get("user_query") or ""),
        "hypothesis_ids_json": dumps(hypothesis_ids),
        "experiment_plan_id": experiment_plan_id,
        "result_file_refs_json": dumps(result_file_refs),
        "structured_results_json": dumps(structured_results),
        "metric_ids_json": dumps(metric_ids),
        "requested_analyses_json": dumps(valid_analyses),
        "hypotheses_json": dumps(selected_hypotheses),
        "experiment_plan_json": dumps(experiment_plan),
        "metrics_json": dumps(selected_metrics),
        "input_files_json": dumps(input_files)
    }
