# -*- coding: utf-8 -*-

import json
import math
import re


# Keep result_id ahead of nested experiment_id/metric_id references.
ID_KEYS = [
    "object_id",
    "result_id",
    "academic_material_id",
    "conclusion_id",
    "research_question_id",
    "innovation_id",
    "hypothesis_id",
    "experiment_plan_id",
    "evidence_id",
    "artifact_id",
    "file_id",
    "experiment_id",
    "metric_id"
]

NUMERIC_KEYS = {
    "value",
    "mean",
    "std",
    "standard_deviation",
    "standard_error",
    "dispersion_value",
    "median",
    "minimum",
    "maximum",
    "absolute_difference",
    "ci_low",
    "ci_high",
    "sample_size",
    "n",
    "reference_mean",
    "target_mean",
    "mean_difference",
    "group_a_mean",
    "group_a_std",
    "group_b_mean",
    "group_b_std",
    "statistic",
    "degrees_of_freedom",
    "p_value",
    "alpha",
    "paired_sample_count",
    "lower",
    "upper"
}


SOURCE_NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"[-+]?(?:\d+\.\d+|\d+)"
    r"(?:[eE][-+]?\d+)?"
    r"(?![A-Za-z0-9_.-])"
)

TERM_KEYS = {
    "research_topic",
    "title",
    "plan_name",
    "experiment_name",
    "display_name",
    "name",
    "statement",
    "claim"
}


def loads(value, default):
    if isinstance(value, (dict, list)):
        return value

    try:
        return json.loads(value)
    except Exception:
        return default


def dumps(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":")
    )


def get_id(item):
    if not isinstance(item, dict):
        return ""

    for key in ID_KEYS:
        value = item.get(key)

        if value not in (None, ""):
            return str(value)

    return ""


def classify_id(source_id):
    prefix_map = {
        "RQ-": "research_questions",
        "INN-": "innovations",
        "HYP-": "hypotheses",
        "PLAN-": "experiment_plans",
        "EXP-": "experiments",
        "MET-": "metrics",
        "RES-": "results",
        "CON-": "conclusions",
        "ART-": "artifacts",
        "EVD-": "evidence",
        "ACD-": "academic_materials"
    }

    for prefix, category in prefix_map.items():
        if source_id.startswith(prefix):
            return category

    return "other"


def collect_numbers(
    value,
    source_id,
    path,
    ledger
):
    if isinstance(value, dict):
        parent_unit = value.get("unit")

        for key, child in value.items():
            child_path = (
                path + "." + key
                if path
                else key
            )

            if (
                key in NUMERIC_KEYS
                and isinstance(child, (int, float))
                and not isinstance(child, bool)
                and math.isfinite(float(child))
            ):
                ledger.append({
                    "source_object_id": source_id,
                    "path": child_path,
                    "semantic_type": key,
                    "value": float(child),
                    "unit": parent_unit
                })

            collect_numbers(
                child,
                source_id,
                child_path,
                ledger
            )

    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_numbers(
                child,
                source_id,
                path + "[" + str(index) + "]",
                ledger
            )



    elif isinstance(value, str):
        for match in SOURCE_NUMBER_PATTERN.finditer(value):
            token = match.group(0)
            try:
                numeric_value = float(token)
            except Exception:
                continue
            if not math.isfinite(numeric_value):
                continue
            prefix = value[
                max(0, match.start() - 16):
                match.start()
            ]
            semantic_type = (
                "p_value_threshold"
                if re.search(
                    r"(?i)p\s*(?:<|<=|≤|=)\s*$",
                    prefix
                )
                else "source_text_numeric"
            )
            ledger.append({
                "source_object_id": source_id,
                "path": path,
                "semantic_type": semantic_type,
                "source_numeric_value": numeric_value,
                "value": numeric_value,
                "source_token": token,
                "unit": None
            })

def collect_terms(
    value,
    source_id,
    path,
    ledger
):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = (
                path + "." + key
                if path
                else key
            )

            if (
                key in TERM_KEYS
                and isinstance(child, str)
                and child.strip()
            ):
                ledger.append({
                    "source_object_id": source_id,
                    "path": child_path,
                    "term": child.strip()[:160]
                })

            collect_terms(
                child,
                source_id,
                child_path,
                ledger
            )

    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_terms(
                child,
                source_id,
                path + "[" + str(index) + "]",
                ledger
            )


def main(
    selected_source_objects_json,
    source_object_ids_json,
    target_material_type,
    target_language,
    target_style,
    required_outputs_json
):
    objects = loads(
        selected_source_objects_json,
        []
    )

    requested_ids = loads(
        source_object_ids_json,
        []
    )

    required_outputs = loads(
        required_outputs_json,
        []
    )

    errors = []
    warnings = []

    if not isinstance(objects, list):
        objects = []

    if not objects:
        errors.append({
            "error_code": "E202_OBJECT_NOT_FOUND",
            "message": "没有可用于AG04的来源对象",
            "field": "selected_source_objects_json",
            "recoverable": True,
            "suggested_action": (
                "由AG00读取已确认对象后重新调用"
            )
        })

    objects_by_type = {}
    status_map = {}
    conclusion_support_map = {}
    evidence_ids = []
    figure_source_ids = []
    table_source_ids = []
    number_ledger = []
    terminology_ledger = []

    normalized_objects = []

    for item in objects:
        if not isinstance(item, dict):
            continue

        source_id = get_id(item)

        if not source_id:
            warnings.append({
                "warning_code": "W401_SOURCE_WITHOUT_ID",
                "message": "忽略缺少公共ID的来源对象",
                "affected_object_ids": [],
                "suggested_action": (
                    "由AG00补充项目对象ID"
                )
            })
            continue

        category = classify_id(source_id)

        objects_by_type.setdefault(
            category,
            []
        ).append(item)

        status_map[source_id] = {
            "object_status": item.get(
                "object_status"
            ),
            "confirmation_status": item.get(
                "confirmation_status"
            )
        }

        if source_id.startswith("CON-"):
            conclusion_support_map[source_id] = (
                item.get("support_status")
                or item.get("object_status")
            )

        if source_id.startswith("EVD-"):
            evidence_ids.append(source_id)

        if (
            source_id.startswith("ART-")
            and item.get("artifact_type") == "figure"
        ):
            figure_source_ids.append(source_id)

        if (
            source_id.startswith("ART-")
            and item.get("artifact_type")
            in {
                "result_summary_table",
                "statistical_test_report"
            }
        ):
            table_source_ids.append(source_id)

        collect_numbers(
            item,
            source_id,
            "",
            number_ledger
        )

        collect_terms(
            item,
            source_id,
            "",
            terminology_ledger
        )

        normalized_objects.append(item)

    selected_ids = [
        get_id(item)
        for item in normalized_objects
        if get_id(item)
    ]

    # 兼容跨 Agent 历史短码引用：把来源对象体内的业务 ID 也加入允许集合
    for _obj in normalized_objects:
        if not isinstance(_obj, dict):
            continue
        for _key in ID_KEYS:
            _v = _obj.get(_key)
            if _v and str(_v) not in selected_ids:
                selected_ids.append(str(_v))


    missing_after_normalization = [
        item
        for item in requested_ids
        if item not in selected_ids
    ]

    if missing_after_normalization:
        errors.append({
            "error_code": "E202_OBJECT_NOT_FOUND",
            "message": (
                "部分source_object_ids未进入来源包："
                + ",".join(missing_after_normalization)
            ),
            "field": "source_object_ids",
            "recoverable": True,
            "suggested_action": (
                "检查AG00传入的对象ID与context_snapshot"
            )
        })

    if not evidence_ids:
        warnings.append({
            "warning_code": "W402_NO_VERIFIED_LITERATURE_EVIDENCE",
            "message": (
                "当前来源对象中没有显式EvidenceItem，"
                "涉及文献背景的内容必须使用待补充引用标记"
            ),
            "affected_object_ids": [],
            "suggested_action": (
                "由AG00补充已核验EvidenceItem"
            )
        })

    source_bundle = {
        "schema_version": "1.0.0",
        "target_material_type": target_material_type,
        "target_language": target_language,
        "target_style": target_style,
        "required_outputs": required_outputs,
        "selected_source_ids": selected_ids,
        "direct_source_ids": requested_ids,
        "linked_source_ids": [
            item for item in selected_ids
            if item not in requested_ids
        ],
        "direct_source_object_types": [
            "research_question",
            "innovation",
            "experiment_plan",
            "conclusion"
        ],
        "objects": normalized_objects,
        "objects_by_type": objects_by_type,
        "object_status_map": status_map,
        "conclusion_support_map": (
            conclusion_support_map
        ),
        "evidence_ids": evidence_ids,
        "figure_source_ids": figure_source_ids,
        "table_source_ids": table_source_ids
    }

    if errors:
        source_status = "failed"

    elif warnings:
        source_status = "partial_success"

    else:
        source_status = "success"

    return {
        "source_status": source_status,
        "source_bundle_json": dumps(
            source_bundle
        ),
        "number_ledger_json": dumps(
            number_ledger
        ),
        "terminology_ledger_json": dumps(
            terminology_ledger
        ),
        "source_errors_json": dumps(errors),
        "source_warnings_json": dumps(warnings),
        "source_count": len(normalized_objects)
    }