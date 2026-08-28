# -*- coding: utf-8 -*-

import json
import re
from datetime import datetime, timezone


AGENT_ID = "AG01_ResearchInsight"
AGENT_VERSION = "0.2.0-dev"
SCHEMA_VERSION = "1.0.0"


def _parse_json(value):
    if isinstance(value, (dict, list)):
        return value

    if value is None:
        raise ValueError("input is null")

    text = str(value).strip()

    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*",
            "",
            text,
            flags=re.IGNORECASE
        )
        text = re.sub(
            r"\s*```$",
            "",
            text
        )

    return json.loads(text)


def _as_list(value):
    return value if isinstance(value, list) else []


def _unique(values):
    result = []
    seen = set()

    for value in values:
        if value is None:
            continue

        text = str(value).strip()

        if not text:
            continue

        if text not in seen:
            seen.add(text)
            result.append(text)

    return result


def _add_error(errors, field, message):
    errors.append({
        "field": field,
        "message": message
    })


def _collect_evidence_ids(items):
    result = []

    for item in _as_list(items):
        if isinstance(item, dict):
            result.extend(
                _as_list(
                    item.get("evidence_ids", [])
                )
            )

    return _unique(result)

def _normalize_questions(question_plan):
    if not isinstance(question_plan, dict):
        return []

    # 兼容旧版 Schema
    legacy_questions = question_plan.get(
        "questions",
        []
    )

    if isinstance(legacy_questions, list) and legacy_questions:
        return legacy_questions

    # 兼容当前 N17 Schema
    sub_questions = question_plan.get(
        "sub_questions",
        []
    )

    if not isinstance(sub_questions, list):
        return []

    scope_boundaries = question_plan.get(
        "scope_boundaries",
        {}
    )

    included_scope = []

    if isinstance(scope_boundaries, dict):
        included_scope = _unique(
            _as_list(
                scope_boundaries.get(
                    "included",
                    []
                )
            )
        )

    scope_text = "；".join(included_scope)

    normalized = []

    for item in sub_questions:
        if not isinstance(item, dict):
            continue

        normalized.append({
            "research_question_id": item.get(
                "question_id",
                ""
            ),
            "question": item.get(
                "question",
                ""
            ),
            "motivation": item.get(
                "purpose",
                ""
            ),
            "scope": scope_text
        })

    return normalized


def _normalize_question_links(value):
    # 已是 N53 需要的：
    # {"RQ-xx": ["EVD-xxxx"]}
    if isinstance(value, dict):
        result = {}

        for qid, evidence_ids in value.items():
            result[str(qid).strip()] = _unique(
                _as_list(evidence_ids)
            )

        return result

    # 兼容 N37/N38 可能输出的链接数组
    if isinstance(value, list):
        result = {}

        for item in value:
            if not isinstance(item, dict):
                continue

            # 形式一：
            # {"evidence_id": "...", "target_question_ids": [...]}
            evidence_id = str(
                item.get("evidence_id", "")
            ).strip()

            target_question_ids = _as_list(
                item.get(
                    "target_question_ids",
                    []
                )
            )

            if evidence_id and target_question_ids:
                for qid in target_question_ids:
                    qid = str(qid).strip()

                    if qid:
                        result.setdefault(
                            qid,
                            []
                        ).append(evidence_id)

                continue

            # 形式二：
            # {"research_question_id": "...", "evidence_ids": [...]}
            qid = str(
                item.get(
                    "research_question_id",
                    ""
                )
            ).strip()

            evidence_ids = _as_list(
                item.get("evidence_ids", [])
            )

            if qid:
                result.setdefault(
                    qid,
                    []
                ).extend(evidence_ids)

        for qid in result:
            result[qid] = _unique(result[qid])

        return result

    raise ValueError(
        "question_links_json必须为JSON对象或Array"
    )

def _normalize_evidence_items(value):
    # N38直接输出EvidenceItem数组
    if isinstance(value, list):
        return value

    # N38输出完整清洗结果对象
    if isinstance(value, dict):
        evidence_items = value.get(
            "evidence_items",
            []
        )

        if isinstance(evidence_items, list):
            return evidence_items

    raise ValueError(
        "clean_evidence_json必须为EvidenceItem数组，"
        "或包含evidence_items数组的JSON对象"
    )


def _build_artifact(
    artifact_id,
    artifact_type,
    title,
    summary,
    structured_data,
    evidence_ids,
    created_at
):
    return {
        "artifact_id": artifact_id,
        "artifact_type": artifact_type,
        "title": title,
        "content_type": "json",
        "summary": summary,
        "content": None,
        "structured_data": structured_data,
        "file_ref": None,
        "source_agent": AGENT_ID,
        "source_agent_version": AGENT_VERSION,
        "object_status": "proposed",
        "confirmation_status": "pending_user",
        "evidence_ids": _unique(evidence_ids),
        "created_at": created_at,
        "version": 1
    }


def _build_memory_update(
    update_id,
    target_collection,
    target_object_id,
    base_project_version,
    new_value,
    reason,
    created_at
):
    return {
        "update_id": update_id,
        "operation": "append",
        "target_collection": target_collection,
        "target_object_id": target_object_id,
        "base_project_version": base_project_version,
        "new_value": new_value,
        "reason": reason,
        "source_agent": AGENT_ID,
        "requires_confirmation": True,
        "confirmation_status": "pending_user",
        "created_at": created_at
    }


def main(
    request_json,
    question_plan_json,
    clean_evidence_json,
    question_links_json,
    n42_result_json,
    n43_result_json,
    n44_result_json
):
    errors = []

    # ---------------------------------------------
    # 1. Parse
    # ---------------------------------------------

    try:
        request = _parse_json(request_json)
    except Exception as exc:
        request = {}
        _add_error(
            errors,
            "request_json",
            "JSON解析失败: {}".format(exc)
        )

    try:
        question_plan = _parse_json(
            question_plan_json
        )
    except Exception as exc:
        question_plan = {}
        _add_error(
            errors,
            "question_plan_json",
            "JSON解析失败: {}".format(exc)
        )

    try:
        raw_evidence_items = _parse_json(
            clean_evidence_json
        )

        evidence_items = _normalize_evidence_items(
            raw_evidence_items
        )
    except Exception as exc:
        evidence_items = []

        _add_error(
            errors,
            "clean_evidence_json",
            "JSON解析或规范化失败: {}".format(
                exc
            )
        )

    try:
        raw_question_links = _parse_json(
            question_links_json
        )

        question_links = _normalize_question_links(
            raw_question_links
        )
    except Exception as exc:
        question_links = {}

        _add_error(
            errors,
            "question_links_json",
            "JSON解析或规范化失败: {}".format(
                exc
            )
        )

    try:
        n42 = _parse_json(n42_result_json)
    except Exception as exc:
        n42 = {}
        _add_error(
            errors,
            "n42_result_json",
            "JSON解析失败: {}".format(exc)
        )

    try:
        n43 = _parse_json(n43_result_json)
    except Exception as exc:
        n43 = {}
        _add_error(
            errors,
            "n43_result_json",
            "JSON解析失败: {}".format(exc)
        )

    try:
        n44 = _parse_json(n44_result_json)
    except Exception as exc:
        n44 = {}
        _add_error(
            errors,
            "n44_result_json",
            "JSON解析失败: {}".format(exc)
        )

    # ---------------------------------------------
    # 2. Stage / schema check
    # ---------------------------------------------

    stage_specs = [
        (
            "n42_result_json",
            n42,
            "claims_and_method_comparison"
        ),
        (
            "n43_result_json",
            n43,
            "research_status_and_limitations"
        ),
        (
            "n44_result_json",
            n44,
            "research_gap_candidates"
        )
    ]

    for field_name, obj, expected_stage in stage_specs:
        if not isinstance(obj, dict):
            _add_error(
                errors,
                field_name,
                "顶层必须为JSON对象"
            )
            continue

        if obj.get("schema_version") != "1.0.0":
            _add_error(
                errors,
                field_name,
                "schema_version必须为1.0.0"
            )

        if obj.get("stage") != expected_stage:
            _add_error(
                errors,
                field_name,
                "stage必须为{}".format(
                    expected_stage
                )
            )

    # ---------------------------------------------
    # 3. Question IDs
    # ---------------------------------------------

    questions = _normalize_questions(
        question_plan
    )

    if not isinstance(questions, list) or not questions:
        _add_error(
            errors,
            "question_plan_json",
            "questions必须为非空数组"
        )
        questions = []

    question_ids = []

    for item in questions:
        if not isinstance(item, dict):
            continue

        qid = str(
            item.get("research_question_id", "")
        ).strip()

        if not qid.startswith("RQ-"):
            _add_error(
                errors,
                "question_plan_json",
                "非法research_question_id: {}".format(
                    qid
                )
            )
        else:
            question_ids.append(qid)

    if len(question_ids) != len(set(question_ids)):
        _add_error(
            errors,
            "question_plan_json",
            "research_question_id存在重复"
        )

    question_id_set = set(question_ids)

    # ---------------------------------------------
    # 4. Evidence IDs
    # ---------------------------------------------

    if not isinstance(evidence_items, list) or not evidence_items:
        _add_error(
            errors,
            "clean_evidence_json",
            "EvidenceItem必须为非空数组"
        )
        evidence_items = []

    evidence_ids = []
    source_ids = set()

    for item in evidence_items:
        if not isinstance(item, dict):
            continue

        evidence_id = str(
            item.get("evidence_id", "")
        ).strip()

        source_id = str(
            item.get("source_id", "")
        ).strip()

        if not evidence_id.startswith("EVD-"):
            _add_error(
                errors,
                "clean_evidence_json",
                "非法evidence_id: {}".format(
                    evidence_id
                )
            )
        else:
            evidence_ids.append(evidence_id)

        if not source_id.startswith("SRC-"):
            _add_error(
                errors,
                "clean_evidence_json",
                "{}的source_id非法".format(
                    evidence_id
                )
            )
        else:
            source_ids.add(source_id)

        if item.get("content_nature") != "document_fact":
            _add_error(
                errors,
                "clean_evidence_json",
                "{}的content_nature必须为document_fact".format(
                    evidence_id
                )
            )

    evidence_id_set = set(evidence_ids)

    if len(evidence_ids) != len(evidence_id_set):
        _add_error(
            errors,
            "clean_evidence_json",
            "evidence_id存在重复"
        )

    # ---------------------------------------------
    # 5. Question → Evidence
    # ---------------------------------------------

    if not isinstance(question_links, dict):
        _add_error(
            errors,
            "question_links_json",
            "必须为JSON对象"
        )
        question_links = {}

    for qid, linked_ids in question_links.items():
        if qid not in question_id_set:
            _add_error(
                errors,
                "question_links_json",
                "引用未知research_question_id: {}".format(
                    qid
                )
            )

        if not isinstance(linked_ids, list):
            _add_error(
                errors,
                "question_links_json",
                "{}对应值必须为数组".format(qid)
            )
            continue

        for evidence_id in linked_ids:
            if evidence_id not in evidence_id_set:
                _add_error(
                    errors,
                    "question_links_json",
                    "{}引用未知evidence_id: {}".format(
                        qid,
                        evidence_id
                    )
                )

    # ---------------------------------------------
    # 6. Claims
    # ---------------------------------------------

    claims = _as_list(
        n42.get("claim_items", [])
        if isinstance(n42, dict)
        else []
    )

    if not claims:
        _add_error(
            errors,
            "n42_result_json",
            "claim_items不能为空"
        )

    claim_ids = []

    for item in claims:
        if not isinstance(item, dict):
            continue

        claim_id = str(
            item.get("claim_id", "")
        ).strip()

        if not claim_id.startswith("CLM-"):
            _add_error(
                errors,
                "n42_result_json",
                "非法claim_id: {}".format(
                    claim_id
                )
            )
        else:
            claim_ids.append(claim_id)

        linked_ids = _as_list(
            item.get("evidence_ids", [])
        )

        if not linked_ids:
            _add_error(
                errors,
                "n42_result_json",
                "{}的evidence_ids不能为空".format(
                    claim_id
                )
            )

        for evidence_id in linked_ids:
            if evidence_id not in evidence_id_set:
                _add_error(
                    errors,
                    "n42_result_json",
                    "{}引用未知evidence_id: {}".format(
                        claim_id,
                        evidence_id
                    )
                )

        nature = item.get("content_nature")

        if nature not in (
            "document_fact",
            "cross_source_inference"
        ):
            _add_error(
                errors,
                "n42_result_json",
                "{}的content_nature非法".format(
                    claim_id
                )
            )

        if (
            nature == "cross_source_inference"
            and len(set(linked_ids)) < 2
        ):
            _add_error(
                errors,
                "n42_result_json",
                "{}跨来源推断证据少于2条".format(
                    claim_id
                )
            )

    claim_id_set = set(claim_ids)

    if len(claim_ids) != len(claim_id_set):
        _add_error(
            errors,
            "n42_result_json",
            "claim_id存在重复"
        )

    method_comparison = (
        n42.get("method_comparison", {})
        if isinstance(n42, dict)
        else {}
    )

    if not isinstance(method_comparison, dict):
        _add_error(
            errors,
            "n42_result_json",
            "method_comparison必须为对象"
        )
        method_comparison = {}

    # ---------------------------------------------
    # 7. Research Status / Limitations
    # ---------------------------------------------

    research_status = _as_list(
        n43.get("research_status", [])
        if isinstance(n43, dict)
        else []
    )

    limitations = _as_list(
        n43.get("limitations", [])
        if isinstance(n43, dict)
        else []
    )

    status_keys = []
    limitation_keys = []

    allowed_limitation_types = {
        "source_reported",
        "evidence_coverage",
        "comparability",
        "access_constraint"
    }

    for item in research_status:
        if not isinstance(item, dict):
            continue

        status_key = str(
            item.get("status_key", "")
        ).strip()

        if not status_key:
            _add_error(
                errors,
                "n43_result_json",
                "status_key不能为空"
            )
        else:
            status_keys.append(status_key)

        for claim_id in _as_list(
            item.get("claim_ids", [])
        ):
            if claim_id not in claim_id_set:
                _add_error(
                    errors,
                    "n43_result_json",
                    "{}引用未知claim_id: {}".format(
                        status_key,
                        claim_id
                    )
                )

        for evidence_id in _as_list(
            item.get("evidence_ids", [])
        ):
            if evidence_id not in evidence_id_set:
                _add_error(
                    errors,
                    "n43_result_json",
                    "{}引用未知evidence_id: {}".format(
                        status_key,
                        evidence_id
                    )
                )

    for item in limitations:
        if not isinstance(item, dict):
            continue

        limitation_key = str(
            item.get("limitation_key", "")
        ).strip()

        if not limitation_key:
            _add_error(
                errors,
                "n43_result_json",
                "limitation_key不能为空"
            )
        else:
            limitation_keys.append(
                limitation_key
            )

        if (
            item.get("limitation_type")
            not in allowed_limitation_types
        ):
            _add_error(
                errors,
                "n43_result_json",
                "{}的limitation_type非法".format(
                    limitation_key
                )
            )

        for evidence_id in _as_list(
            item.get("evidence_ids", [])
        ):
            if evidence_id not in evidence_id_set:
                _add_error(
                    errors,
                    "n43_result_json",
                    "{}引用未知evidence_id: {}".format(
                        limitation_key,
                        evidence_id
                    )
                )

        for qid in _as_list(
            item.get(
                "affected_question_ids",
                []
            )
        ):
            if qid not in question_id_set:
                _add_error(
                    errors,
                    "n43_result_json",
                    "{}引用未知research_question_id: {}".format(
                        limitation_key,
                        qid
                    )
                )

    status_key_set = set(status_keys)
    limitation_key_set = set(limitation_keys)

    # ---------------------------------------------
    # 8. Gap Candidates
    # ---------------------------------------------

    gaps = _as_list(
        n44.get("gap_candidates", [])
        if isinstance(n44, dict)
        else []
    )

    if not gaps:
        _add_error(
            errors,
            "n44_result_json",
            "gap_candidates不能为空"
        )

    allowed_gap_types = {
        "coverage_gap",
        "comparison_gap",
        "methodological_gap",
        "validation_gap",
        "setting_gap",
        "evidence_uncertainty"
    }

    gap_ids = []

    for item in gaps:
        if not isinstance(item, dict):
            continue

        gap_id = str(
            item.get("gap_id", "")
        ).strip()

        if not gap_id.startswith("GAP-"):
            _add_error(
                errors,
                "n44_result_json",
                "非法gap_id: {}".format(
                    gap_id
                )
            )
        else:
            gap_ids.append(gap_id)

        if item.get("gap_type") not in allowed_gap_types:
            _add_error(
                errors,
                "n44_result_json",
                "{}的gap_type非法".format(
                    gap_id
                )
            )

        if (
            item.get("content_nature")
            != "cross_source_inference"
        ):
            _add_error(
                errors,
                "n44_result_json",
                "{}的content_nature非法".format(
                    gap_id
                )
            )

        if (
            item.get("novelty_status")
            != "not_verified"
        ):
            _add_error(
                errors,
                "n44_result_json",
                "{}的novelty_status必须为not_verified".format(
                    gap_id
                )
            )

        for key in _as_list(
            item.get(
                "derived_from_status_keys",
                []
            )
        ):
            if key not in status_key_set:
                _add_error(
                    errors,
                    "n44_result_json",
                    "{}引用未知status_key: {}".format(
                        gap_id,
                        key
                    )
                )

        for key in _as_list(
            item.get(
                "derived_from_limitation_keys",
                []
            )
        ):
            if key not in limitation_key_set:
                _add_error(
                    errors,
                    "n44_result_json",
                    "{}引用未知limitation_key: {}".format(
                        gap_id,
                        key
                    )
                )

        for claim_id in _as_list(
            item.get("claim_ids", [])
        ):
            if claim_id not in claim_id_set:
                _add_error(
                    errors,
                    "n44_result_json",
                    "{}引用未知claim_id: {}".format(
                        gap_id,
                        claim_id
                    )
                )

        for evidence_id in _as_list(
            item.get("evidence_ids", [])
        ):
            if evidence_id not in evidence_id_set:
                _add_error(
                    errors,
                    "n44_result_json",
                    "{}引用未知evidence_id: {}".format(
                        gap_id,
                        evidence_id
                    )
                )

        for qid in _as_list(
            item.get(
                "research_question_ids",
                []
            )
        ):
            if qid not in question_id_set:
                _add_error(
                    errors,
                    "n44_result_json",
                    "{}引用未知research_question_id: {}".format(
                        gap_id,
                        qid
                    )
                )

        if not _as_list(
            item.get(
                "verification_required",
                []
            )
        ):
            _add_error(
                errors,
                "n44_result_json",
                "{}的verification_required不能为空".format(
                    gap_id
                )
            )

    if len(gap_ids) != len(set(gap_ids)):
        _add_error(
            errors,
            "n44_result_json",
            "gap_id存在重复"
        )

    # ---------------------------------------------
    # 9. Response metadata
    # ---------------------------------------------

    now = datetime.now(timezone.utc)
    created_at = now.isoformat()

    token = now.strftime(
        "%Y%m%d%H%M%S%f"
    )

    response_id = (
        "RSP-AG01-" + token
    )

    request_id = str(
        request.get("request_id", "")
    ).strip()

    trace_id = str(
        request.get("trace_id", "")
    ).strip()

    project_id = str(
        request.get("project_id", "")
    ).strip()

    base_project_version = request.get(
        "base_project_version"
    )

    task_type = str(
        request.get(
            "task_type",
            "research_insight"
        )
    ).strip()

    # ---------------------------------------------
    # 10. Fail closed if validation failed
    # ---------------------------------------------

    if errors:
        first = errors[0]

        summary_text = (
            "AG01 research_gap 结果未通过结构、"
            "证据引用或对象一致性校验，"
            "因此未生成正式研究洞察产物。 "
            "本内容由AI辅助生成，仅供科研参考，"
            "需由研究人员结合原始材料和工作流"
            "Trace进行复核。"
        )

        response = {
            "schema_version": SCHEMA_VERSION,
            "response_id": response_id,
            "request_id": request_id,
            "trace_id": trace_id,
            "project_id": project_id,
            "base_project_version":
                base_project_version,
            "agent_id": AGENT_ID,
            "agent_version": AGENT_VERSION,
            "task_type": task_type,
            "status": "failed",
            "summary_text": summary_text,
            "artifacts": [],
            "evidence": [],
            "memory_updates": [],
            "warnings": [],
            "errors": [
                {
                    "error_code":
                        "E102_SCHEMA_VALIDATION_FAILED",
                    "message": first.get(
                        "message",
                        "research_gap结果校验失败"
                    ),
                    "field": first.get(
                        "field",
                        "research_gap_result"
                    ),
                    "recoverable": True,
                    "suggested_action":
                        "检查N42-N44结构化结果、"
                        "证据引用及节点Trace后重新执行。"
                }
            ],
            "next_actions": [],
            "quality": {
                "schema_valid": True,
                "citation_check": "failed",
                "evidence_coverage": None,
                "needs_human_review": True
            },
            "created_at": created_at
        }

        response_json = json.dumps(
            response,
            ensure_ascii=False,
            separators=(",", ":")
        )

        return {
            "response_json": response_json,
            "summary_text": summary_text,
            "status": "failed"
        }

    # ---------------------------------------------
    # 11. Build public ResearchQuestion objects
    # ---------------------------------------------

    public_questions = []

    for item in questions:
        if not isinstance(item, dict):
            continue

        qid = str(
            item.get(
                "research_question_id",
                ""
            )
        ).strip()

        public_questions.append({
            "research_question_id": qid,
            "question": item.get(
                "question",
                ""
            ),
            "motivation": item.get(
                "motivation",
                ""
            ),
            "scope": item.get(
                "scope",
                ""
            ),
            "evidence_ids": _unique(
                _as_list(
                    question_links.get(
                        qid,
                        []
                    )
                )
            ),
            "content_nature":
                "cross_source_inference",
            "object_status": "proposed",
            "confirmation_status":
                "pending_user",
            "created_by": AGENT_ID,
            "created_at": created_at,
            "version": 1
        })

    # ---------------------------------------------
    # 12. Evidence chain
    # ---------------------------------------------

    evidence_chain = {
        "question_to_evidence":
            question_links,
        "claim_to_evidence": [
            {
                "claim_id":
                    item.get("claim_id"),
                "evidence_ids":
                    item.get(
                        "evidence_ids",
                        []
                    )
            }
            for item in claims
            if isinstance(item, dict)
        ],
        "gap_to_evidence": [
            {
                "gap_id":
                    item.get("gap_id"),
                "claim_ids":
                    item.get(
                        "claim_ids",
                        []
                    ),
                "evidence_ids":
                    item.get(
                        "evidence_ids",
                        []
                    )
            }
            for item in gaps
            if isinstance(item, dict)
        ]
    }

    # ---------------------------------------------
    # 13. Determine success / partial_success
    # ---------------------------------------------

    scope_guard = (
        n43.get("scope_guard", {})
        if isinstance(n43, dict)
        else {}
    )

    cannot_conclude = []

    if isinstance(scope_guard, dict):
        cannot_conclude = _as_list(
            scope_guard.get(
                "cannot_conclude",
                []
            )
        )

    has_limited_evidence = any(
        isinstance(item, dict)
        and item.get("limitation_type")
        in (
            "access_constraint",
            "evidence_coverage"
        )
        for item in limitations
    )

    if (
        has_limited_evidence
        or cannot_conclude
    ):
        status = "partial_success"
    else:
        status = "success"

    # ---------------------------------------------
    # 14. Artifacts
    # ---------------------------------------------

    all_evidence_ids = _unique(
        evidence_ids
    )

    artifacts = []
    artifact_index = 1

    def next_artifact_id():
        nonlocal artifact_index

        value = (
            "ART-AG01-{}-{:02d}".format(
                token,
                artifact_index
            )
        )

        artifact_index += 1
        return value

    artifacts.append(
        _build_artifact(
            next_artifact_id(),
            "research_question_set",
            "研究问题集",
            "结构化研究问题及证据关联。",
            {
                "research_questions":
                    public_questions
            },
            _collect_evidence_ids(
                public_questions
            ),
            created_at
        )
    )

    artifacts.append(
        _build_artifact(
            next_artifact_id(),
            "literature_evidence_table",
            "相关研究证据表",
            "通过质量校验的EvidenceItem。",
            {
                "evidence_items":
                    evidence_items
            },
            all_evidence_ids,
            created_at
        )
    )

    method_evidence_ids = []

    for method in _as_list(
        method_comparison.get(
            "methods",
            []
        )
    ):
        if isinstance(method, dict):
            method_evidence_ids.extend(
                _as_list(
                    method.get(
                        "source_evidence_ids",
                        []
                    )
                )
            )

    for finding in _as_list(
        method_comparison.get(
            "comparative_findings",
            []
        )
    ):
        if isinstance(finding, dict):
            method_evidence_ids.extend(
                _as_list(
                    finding.get(
                        "evidence_ids",
                        []
                    )
                )
            )

    artifacts.append(
        _build_artifact(
            next_artifact_id(),
            "method_comparison",
            "研究方法比较",
            "基于EvidenceItem形成的方法比较。",
            method_comparison,
            _unique(method_evidence_ids),
            created_at
        )
    )

    status_evidence_ids = []

    status_evidence_ids.extend(
        _collect_evidence_ids(
            research_status
        )
    )

    status_evidence_ids.extend(
        _collect_evidence_ids(
            limitations
        )
    )

    status_evidence_ids.extend(
        _collect_evidence_ids(
            gaps
        )
    )

    artifacts.append(
        _build_artifact(
            next_artifact_id(),
            "research_status_summary",
            "研究现状、局限与Gap候选",
            (
                "汇总当前证据支持的研究现状、"
                "局限与待验证Research Gap Candidate。"
            ),
            {
                "research_status":
                    research_status,
                "limitations":
                    limitations,
                "gap_candidates":
                    gaps,
                "scope_guard":
                    scope_guard
            },
            _unique(
                status_evidence_ids
            ),
            created_at
        )
    )

    artifacts.append(
        _build_artifact(
            next_artifact_id(),
            "evidence_chain",
            "研究洞察证据链",
            (
                "记录Research Question、EvidenceItem、"
                "Claim与Research Gap Candidate"
                "之间的引用关系。"
            ),
            evidence_chain,
            all_evidence_ids,
            created_at
        )
    )

    # ---------------------------------------------
    # 15. Memory updates
    # ---------------------------------------------

    memory_updates = []
    update_index = 1

    def next_update_id():
        nonlocal update_index

        value = (
            "UPD-AG01-{}-{:02d}".format(
                token,
                update_index
            )
        )

        update_index += 1
        return value

    for item in public_questions:
        memory_updates.append(
            _build_memory_update(
                next_update_id(),
                "research_questions",
                item.get(
                    "research_question_id"
                ),
                base_project_version,
                item,
                (
                    "AG01生成并完成证据关联的"
                    "研究问题。"
                ),
                created_at
            )
        )

    for item in evidence_items:
        if not isinstance(item, dict):
            continue

        memory_updates.append(
            _build_memory_update(
                next_update_id(),
                "evidence",
                item.get(
                    "evidence_id"
                ),
                base_project_version,
                item,
                (
                    "AG01生成并通过质量校验的"
                    "EvidenceItem。"
                ),
                created_at
            )
        )

    for item in claims:
        if not isinstance(item, dict):
            continue

        memory_updates.append(
            _build_memory_update(
                next_update_id(),
                "claims",
                item.get(
                    "claim_id"
                ),
                base_project_version,
                item,
                (
                    "AG01基于EvidenceItem生成"
                    "结构化研究主张。"
                ),
                created_at
            )
        )

    # ---------------------------------------------
    # 16. Warnings
    # ---------------------------------------------

    warnings = []

    if status == "partial_success":
        warnings.append({
            "warning_code":
                "W201_LOW_EVIDENCE_COVERAGE",
            "message":
                "Research Gap分析已完成，但当前证据"
                "覆盖、访问层级或结论范围仍存在限制，"
                "Gap Candidate需要进一步查新确认。",
            "affected_object_ids":
                _unique(
                    question_ids
                    + gap_ids
                ),
            "suggested_action":
                "扩大文献检索、获取关键来源全文，"
                "并由用户或导师确认Gap Candidate。"
        })

    # ---------------------------------------------
    # 17. Summary
    # ---------------------------------------------

    summary_parts = []

    if status == "partial_success":
        summary_parts.append(
            "Research Gap分析链已完成，但当前证据"
            "仍存在覆盖或访问限制，因此本次结果按"
            " partial_success 返回。"
        )
    else:
        summary_parts.append(
            "Research Gap分析链已完成，"
            "证据与引用校验通过。"
        )

    summary_parts.append(
        "本次形成{}个研究问题、{}条EvidenceItem、"
        "{}条研究主张、{}个Research Gap候选。".format(
            len(public_questions),
            len(evidence_items),
            len(claims),
            len(gaps)
        )
    )

    comparative_findings = _as_list(
        method_comparison.get(
            "comparative_findings",
            []
        )
    )

    if comparative_findings:
        first = comparative_findings[0]

        if isinstance(first, dict):
            text = str(
                first.get(
                    "finding",
                    ""
                )
            ).strip()

            if text:
                summary_parts.append(
                    "方法比较：{}".format(
                        text
                    )
                )

    if gaps:
        first_gap = gaps[0]

        if isinstance(first_gap, dict):
            summary_parts.append(
                "主要Gap候选：{}（{}）。".format(
                    first_gap.get(
                        "gap_id",
                        ""
                    ),
                    first_gap.get(
                        "gap_title",
                        ""
                    )
                )
            )

    if cannot_conclude:
        summary_parts.append(
            "当前不能直接确认：{}。".format(
                "；".join(
                    str(item)
                    for item
                    in cannot_conclude[:3]
                )
            )
        )

    summary_parts.append(
        "Research Gap均为待进一步检索验证的候选，"
        "不代表已确认领域空白或创新性。"
    )

    summary_parts.append(
        "本内容由AI辅助生成，仅供科研参考，"
        "需由研究人员结合原始文献、检索范围"
        "和专业判断进行复核。"
    )

    summary_text = "\n".join(
        summary_parts
    )

    # ---------------------------------------------
    # 18. AgentResponse
    # ---------------------------------------------

    response = {
        "schema_version": SCHEMA_VERSION,
        "response_id": response_id,
        "request_id": request_id,
        "trace_id": trace_id,
        "project_id": project_id,
        "base_project_version":
            base_project_version,
        "agent_id": AGENT_ID,
        "agent_version": AGENT_VERSION,
        "task_type": task_type,
        "status": status,
        "summary_text": summary_text,
        "artifacts": artifacts,
        "evidence": evidence_items,
        "memory_updates":
            memory_updates,
        "warnings": warnings,
        "errors": [],
        "next_actions": [],
        "quality": {
            "schema_valid": True,
            "citation_check": "passed",
            "evidence_coverage": None,
            "needs_human_review": True
        },
        "created_at": created_at
    }

    response_json = json.dumps(
        response,
        ensure_ascii=False,
        separators=(",", ":")
    )

    return {
        "response_json": response_json,
        "summary_text": summary_text,
        "status": status
    }