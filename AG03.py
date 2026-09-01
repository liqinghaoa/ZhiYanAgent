# -*- coding: utf-8 -*-

import json
from datetime import datetime, timezone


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


def warning_object(item):
    if isinstance(item, dict):
        return {
            "warning_code": str(
                item.get("warning_code")
                or item.get("code")
                or "W399_GENERAL_WARNING"
            ),
            "message": str(
                item.get("message")
                or item.get("warning")
                or ""
            ),
            "affected_object_ids": (
                item.get("affected_object_ids")
                if isinstance(
                    item.get("affected_object_ids"),
                    list
                )
                else []
            ),
            "suggested_action": str(
                item.get("suggested_action")
                or ""
            )
        }

    return {
        "warning_code": "W399_GENERAL_WARNING",
        "message": str(item),
        "affected_object_ids": [],
        "suggested_action": "由研究人员人工复核"
    }


def artifact(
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
        "source_agent": "AG03_ResultValidation",
        "source_agent_version": "0.1.0-dev",
        "object_status": "proposed",
        "confirmation_status": "pending_user",
        "evidence_ids": evidence_ids,
        "created_at": created_at,
        "version": 1
    }


def normalize_support_status(value):
    normalized = str(value or "").strip().lower()
    mapping = {
        "supported": "supported",
        "partially_supported": "partially_supported",
        "unsupported": "not_supported",
        "not_supported": "not_supported",
        "contradicted": "contradictory",
        "contradictory": "contradictory",
        "inconclusive": "insufficient_evidence",
        "not_tested": "insufficient_evidence",
        "insufficient_evidence": "insufficient_evidence"
    }
    return mapping.get(normalized, "insufficient_evidence")


def ids_with_prefix(values, prefix):
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, dict):
            value = (
                value.get("statistical_test_id")
                or value.get("test_id")
                or value.get("evidence_id")
                or value.get("result_id")
                or value.get("id")
            )
        value = str(value or "")
        if value.startswith(prefix) and value not in result:
            result.append(value)
    return result


def cleanse_domain_pollution(value):
    banned_terms = [
        "临床妊娠",
        "妊娠",
        "胚胎",
        "活产",
        "孕产"
    ]
    if isinstance(value, dict):
        return {
            key: cleanse_domain_pollution(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            cleanse_domain_pollution(item)
            for item in value
        ]
    if isinstance(value, str) and any(
        term in value for term in banned_terms
    ):
        return (
            "不得由当前实验指标直接外推临床诊断价值、"
            "治疗获益、因果关系或跨中心普适性。"
        )
    return value


def conclusion_object_status(_support_status):
    # Conclusion 是本轮新生成且待用户确认的对象；
    # 证据支持程度仅使用 support_status 表达。
    return "proposed"


def main(
    final_analysis_json,
    was_repaired,
    hypotheses_json,
    tool_result_json,
    kb_context_json,
    request_warnings_json,
    tool_warnings_json,
    kb_warning_json,
    validation_warnings_json,
    base_project_version
):
    analysis = loads(
        final_analysis_json,
        {}
    )
    analysis = cleanse_domain_pollution(analysis)

    hypotheses = loads(
        hypotheses_json,
        []
    )

    tool_result = loads(
        tool_result_json,
        {}
    )

    kb_context = loads(
        kb_context_json,
        []
    )

    created_at = datetime.now(
        timezone.utc
    ).isoformat()

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d%H%M%S")

    evidence = []

    for index, item in enumerate(kb_context):
        if not isinstance(item, dict):
            continue

        raw_source = str(item.get("source") or "").strip()
        is_url = raw_source.startswith(("http://", "https://"))
        source_id = "SRC-AG03-KB02-{0:04d}".format(index + 1)
        title = str(
            item.get("title")
            or "KB02检索片段{0}".format(index + 1)
        ).strip()

        evidence.append({
            "evidence_id": (
                "EVD-AG03-KB02-{0:04d}".format(
                    index + 1
                )
            ),
            "source_id": source_id,
            "source_type": "statistical_reference",
            "evidence_level": "D_unverified",
            "title": title,
            "authors": [],
            "year": None,
            "venue_or_publisher": None,
            "doi": None,
            "url": raw_source if is_url else None,
            "file_id": None,
            "section": None,
            "page": None,
            "evidence_summary": str(
                item.get("content") or ""
            )[:320],
            "content_nature": "document_fact",
            "supports_claim_ids": [],
            "relation": "partially_supports",
            "relevance_score": item.get("score"),
            "verification_status": "retrieved_not_verified",
            "access_status": "metadata_only",
            "created_by": "AG03_ResultValidation",
            "created_at": created_at
        })

    evidence_ids = [
        item["evidence_id"]
        for item in evidence
    ]

    parsed_results = tool_result.get(
        "parsed_results",
        []
    )

    derived_statistics = tool_result.get(
        "derived_statistics",
        []
    )

    comparisons = tool_result.get(
        "comparison_candidates",
        []
    )

    statistical_tests = tool_result.get(
        "statistical_tests",
        []
    )

    figure_refs = tool_result.get(
        "figure_refs",
        []
    )

    internal_conclusions = analysis.get(
        "conclusions",
        []
    )

    conclusions = []

    comparison_lookup = {}
    for comparison in comparisons:
        if not isinstance(comparison, dict):
            continue
        key = (
            frozenset([
                str(
                    comparison.get(
                        "source_experiment_id"
                    ) or ""
                ),
                str(
                    comparison.get(
                        "target_experiment_id"
                    ) or ""
                )
            ]),
            comparison.get("metric_id"),
            comparison.get("region_or_class")
        )
        comparison_lookup[key] = comparison

    for index, item in enumerate(internal_conclusions):
        if not isinstance(item, dict):
            continue

        raw_references = []
        for field in [
            "evidence_ids",
            "result_ids",
            "statistical_test_refs",
            "statistical_test_ids",
            "derived_statistic_ids",
            "comparison_ids"
        ]:
            value = item.get(field, [])
            if isinstance(value, list):
                raw_references.extend(value)

        clean_evidence_ids = ids_with_prefix(
            raw_references,
            "EVD-"
        )
        clean_result_ids = ids_with_prefix(
            raw_references,
            "RES-"
        )
        clean_statistical_test_ids = ids_with_prefix(
            raw_references,
            "STAT-"
        )

        # N11 只包装上游已验证的统计引用，绝不在结论未引用
        # 统计检验时自动补入全部检验，避免引入无关证据关联。

        support_status = normalize_support_status(
            item.get("support_status")
        )

        relevant_tests = [
            test
            for test in statistical_tests
            if isinstance(test, dict)
            and (
                not clean_statistical_test_ids
                or (
                    test.get("statistical_test_id")
                    or test.get("test_id")
                ) in clean_statistical_test_ids
            )
        ]

        # N08/N10 已确定性校验“结论结果组 ↔ 统计检验”是否直接对应。
        # reference/target 只是统计记录方向，不是结论支持方向；不得因
        # 优势实验组位于 reference_experiment_id 而改写为 contradictory。
        #
        # N11 仅做保守降级：supported 必须保留显式引用，且所有已引用
        # 的真实直接检验均为 significant=true。其他状态保持上游结论。
        matched_test_ids = {
            str(
                test.get("statistical_test_id")
                or test.get("test_id")
                or ""
            )
            for test in relevant_tests
        }
        cited_test_ids = set(
            clean_statistical_test_ids
        )

        if support_status == "supported":
            has_complete_significant_evidence = (
                bool(cited_test_ids)
                and matched_test_ids == cited_test_ids
                and bool(relevant_tests)
                and all(
                    bool(test.get("significant"))
                    for test in relevant_tests
                )
            )

            if not has_complete_significant_evidence:
                support_status = "insufficient_evidence"

        conclusions.append({
            "conclusion_id": (
                "CON-AG03-{0}-{1:03d}".format(
                    timestamp,
                    index + 1
                )
            ),
            "hypothesis_ids": item.get(
                "hypothesis_ids",
                []
            ),
            "claim": str(
                item.get("claim") or ""
            ),
            "support_status": support_status,
            "result_ids": clean_result_ids,
            "evidence_ids": clean_evidence_ids,
            "statistical_test_ids": (
                clean_statistical_test_ids
            ),
            "statistical_test_refs": (
                clean_statistical_test_ids
            ),
            "supporting_reasons": item.get(
                "supporting_reasons",
                []
            ),
            "counter_evidence": item.get(
                "counter_evidence",
                []
            ),
            "limitations": item.get(
                "limitations",
                []
            ),
            "unsupported_extensions": item.get(
                "unsupported_extensions",
                []
            ),
            "recommended_additional_experiments": item.get(
                "recommended_additional_experiments",
                []
            ),
            "content_nature": "cross_source_inference",
            "object_status": conclusion_object_status(
                support_status
            ),
            "confirmation_status": "pending_user",
            "created_by": "AG03_ResultValidation",
            "created_at": created_at,
            "version": 1
        })

    artifacts = []

    artifacts.append(
        artifact(
            "ART-AG03-{0}-001".format(timestamp),
            "result_summary_table",
            "实验结果汇总表",
            "保留原始ResultRecord并提供可追溯描述性统计",
            {
                "data_granularity": tool_result.get(
                    "data_granularity"
                ),
                "parsed_results": parsed_results,
                "derived_statistics": derived_statistics,
                "comparison_candidates": comparisons,
                "provenance": tool_result.get(
                    "provenance",
                    {}
                )
            },
            [],
            created_at
        )
    )

    artifacts.append(
        artifact(
            "ART-AG03-{0}-002".format(timestamp),
            "statistical_test_report",
            "统计分析报告",
            (
                "已执行统计检验"
                if statistical_tests
                else "当前未执行推断性统计检验，仅报告描述性统计"
            ),
            {
                "statistical_tests": statistical_tests,
                "statistical_interpretation": analysis.get(
                    "statistical_interpretation",
                    []
                ),
                "method_evidence_status": (
                    "retrieved"
                    if evidence
                    else "not_available"
                )
            },
            evidence_ids,
            created_at
        )
    )

    artifacts.append(
        artifact(
            "ART-AG03-{0}-003".format(timestamp),
            "conclusion_validation_report",
            "研究结论验证报告",
            "关联假设、结果、反证、局限和不支持的延伸结论",
            {
                "conclusions": conclusions,
                "result_interpretations": analysis.get(
                    "result_interpretations",
                    []
                ),
                "model_comparisons": analysis.get(
                    "model_comparisons",
                    []
                ),
                "ablation_findings": analysis.get(
                    "ablation_findings",
                    []
                ),
                "overinterpretation_checks": analysis.get(
                    "overinterpretation_checks",
                    []
                ),
                "limitations": analysis.get(
                    "limitations",
                    []
                )
            },
            [],
            created_at
        )
    )

    for index, figure_ref in enumerate(figure_refs):
        artifacts.append(
            artifact(
                "ART-AG03-{0}-FIG-{1:03d}".format(
                    timestamp,
                    index + 1
                ),
                "figure",
                "实验结果图表",
                "由结果工具生成的图表引用",
                {
                    "figure_ref": figure_ref
                },
                [],
                created_at
            )
        )

    supplementary = analysis.get(
        "supplementary_experiments",
        []
    )

    if supplementary:
        artifacts.append(
            artifact(
                "ART-AG03-{0}-004".format(timestamp),
                "supplementary_experiment_plan",
                "补充实验建议",
                "针对证据不足、矛盾结果和未验证假设提出补充实验",
                {
                    "supplementary_experiments": supplementary
                },
                evidence_ids,
                created_at
            )
        )

    memory_updates = []
    update_index = 1

    for result in parsed_results:
        memory_updates.append({
            "update_id": (
                "UPD-AG03-{0}-{1:04d}".format(
                    timestamp,
                    update_index
                )
            ),
            "operation": "append",
            "target_collection": "results",
            "target_object_id": result.get("result_id"),
            "base_project_version": int(
                base_project_version or 0
            ),
            "new_value": result,
            "reason": "AG03解析并标准化用户实验结果",
            "source_agent": "AG03_ResultValidation",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": created_at
        })

        update_index += 1

    for conclusion in conclusions:
        memory_updates.append({
            "update_id": (
                "UPD-AG03-{0}-{1:04d}".format(
                    timestamp,
                    update_index
                )
            ),
            "operation": "append",
            "target_collection": "conclusions",
            "target_object_id": conclusion.get(
                "conclusion_id"
            ),
            "base_project_version": int(
                base_project_version or 0
            ),
            "new_value": conclusion,
            "reason": "AG03生成研究假设支持程度建议",
            "source_agent": "AG03_ResultValidation",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": created_at
        })

        update_index += 1

    # Hypothesis 的用户确认状态属于上游事实。
    # AG03 仅追加 Conclusion；MemoryUpdate 自身保持 pending_user，
    # 不对 Hypothesis.object_status / confirmation_status 发起改写。

    all_warning_inputs = []

    for raw in [
        request_warnings_json,
        tool_warnings_json,
        kb_warning_json,
        validation_warnings_json
    ]:
        value = loads(raw, [])

        if isinstance(value, list):
            all_warning_inputs.extend(value)

    analysis_warnings = analysis.get(
        "analysis_warnings",
        []
    )

    if isinstance(analysis_warnings, list):
        all_warning_inputs.extend(
            analysis_warnings
        )

    if str(was_repaired).lower() == "true":
        all_warning_inputs.append({
            "warning_code": "W202_AUTOMATIC_SCHEMA_REPAIR",
            "message": "AG03分析JSON经过自动结构修复",
            "affected_object_ids": [],
            "suggested_action": "人工复核修复后的结论与原始结果是否一致"
        })

    warnings = []
    seen_warnings = set()

    for item in all_warning_inputs:
        normalized = warning_object(item)

        key = (
            normalized["warning_code"],
            normalized["message"]
        )

        if key not in seen_warnings:
            seen_warnings.add(key)
            warnings.append(normalized)

    next_actions = [
        {
            "action_id": "ACT-AG03-REVIEW-001",
            "label": "请核对结果汇总、反证和结论支持状态。",
            "target_task_type": "result_validation",
            "required_object_ids": [
                item["conclusion_id"]
                for item in conclusions
            ],
            "requires_user_confirmation": True
        }
    ]

    if not statistical_tests:
        next_actions.append({
            "action_id": "ACT-AG03-STAT-002",
            "label": "当前未执行推断性统计检验；需要显著性判断时请补充适配粒度的数据和统计工具。",
            "target_task_type": "result_validation",
            "required_object_ids": [],
            "requires_user_confirmation": False
        })

    quality = {
        "schema_valid": True,
        "citation_check": (
            "partial"
            if evidence
            else "not_available"
        ),
        "evidence_coverage": None,
        "needs_human_review": True
    }

    non_supported_count = sum(
        1
        for item in conclusions
        if item.get("support_status") != "supported"
    )

    if warnings or non_supported_count > 0:
        status = "partial_success"
    else:
        status = "success"

    summary_text = (
        "AG03已解析{0}条ResultRecord，形成{1}组描述性统计、"
        "{2}条比较记录和{3}条ConclusionRecord。"
        .format(
            len(parsed_results),
            len(derived_statistics),
            len(comparisons),
            len(conclusions)
        )
    )

    if statistical_tests:
        summary_text += (
            "已执行{0}项统计检验。"
            .format(len(statistical_tests))
        )
    else:
        summary_text += (
            "当前未执行推断性统计检验，结论仅基于描述性结果和实验对应关系。"
        )

    summary_text += (
        "所有状态变更均为待用户确认建议，AG03未直接写入ProjectMemory。"
        " 本内容由AI辅助生成，仅供科研参考，需结合原始结果和专业判断复核。"
    )

    return {
        "artifacts_json": dumps(artifacts),
        "evidence_json": dumps(evidence),
        "memory_updates_json": dumps(memory_updates),
        "warnings_json": dumps(warnings),
        "errors_json": "[]",
        "next_actions_json": dumps(next_actions),
        "quality_json": dumps(quality),
        "summary_text": summary_text,
        "status": status
    }
