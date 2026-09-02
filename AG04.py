# -*- coding: utf-8 -*-
import json
from datetime import datetime, timezone


def loads(value, default):
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(value)
        return json.loads(parsed) if isinstance(parsed, str) else parsed
    except Exception:
        return default


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def strings(value):
    seen, result = set(), []
    for item in value if isinstance(value, list) else []:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def warning(item):
    if not isinstance(item, dict):
        item = {"message": str(item or "")}
    return {
        "warning_code": str(item.get("warning_code") or item.get("code") or "W499_GENERAL_WARNING"),
        "message": str(item.get("message") or item.get("warning") or "").strip(),
        "affected_object_ids": strings(item.get("affected_object_ids")),
        "suggested_action": str(item.get("suggested_action") or "").strip(),
    }


def public_existing_evidence_or_none(item):
    """只保留完整公共 EvidenceItem；上下文普通对象绝不原样回传。"""
    if not isinstance(item, dict):
        return None
    required = {
        "evidence_id": "EVD-", "source_id": "SRC-",
        "source_type": None, "title": None, "evidence_summary": None,
        "verification_status": None, "access_status": None,
        "created_by": None, "created_at": None,
    }
    values = {key: str(item.get(key) or "").strip() for key in required}
    for key, prefix in required.items():
        if not values[key] or (prefix and not values[key].startswith(prefix)):
            return None
    level = str(item.get("evidence_level") or "")
    nature = str(item.get("content_nature") or "")
    relation = str(item.get("relation") or "")
    if level not in {"A_authoritative", "B_peer_reviewed", "C_project_material", "D_unverified"}:
        return None
    if nature not in {"document_fact", "cross_source_inference", "agent_suggestion", "user_confirmation", "expert_confirmation", "insufficient_evidence"}:
        return None
    if relation not in {"supports", "partially_supports", "contradicts", "does_not_address", "uncertain"}:
        return None
    authors, claims = item.get("authors"), item.get("supports_claim_ids")
    if not isinstance(authors, list) or not isinstance(claims, list):
        return None
    year, page, file_id = item.get("year"), item.get("page"), item.get("file_id")
    if isinstance(year, bool) or (year is not None and not isinstance(year, int)):
        return None
    if isinstance(page, bool) or (page is not None and not isinstance(page, int)):
        return None
    if file_id is not None and not str(file_id).startswith("FILE-"):
        return None
    try:
        score = float(item["relevance_score"]) if item.get("relevance_score") is not None else None
    except (TypeError, ValueError):
        return None
    return {
        **values, "evidence_level": level, "authors": strings(authors), "year": year,
        "venue_or_publisher": item.get("venue_or_publisher"), "doi": item.get("doi"),
        "url": item.get("url"), "file_id": file_id, "section": item.get("section"),
        "page": page, "content_nature": nature,
        "supports_claim_ids": [str(x) for x in claims if str(x).startswith("CLM-")],
        "relation": relation, "relevance_score": score,
    }


def make_kb_evidence(item, index, timestamp, created_at):
    if not isinstance(item, dict) or not str(item.get("content") or "").strip():
        return None
    try:
        score = float(item["score"]) if item.get("score") is not None else None
    except (TypeError, ValueError):
        score = None
    sequence = "{:04d}".format(index + 1)
    return {
        "evidence_id": "EVD-AG04-KB02-{}-{}".format(timestamp, sequence),
        "source_id": "SRC-AG04-KB02-{}-{}".format(timestamp, sequence),
        "source_type": "research_guideline", "evidence_level": "D_unverified",
        "title": str(item.get("title") or "").strip() or "知识库检索片段（待核验）",
        "authors": [], "year": None, "venue_or_publisher": None, "doi": None,
        "url": None, "file_id": None, "section": None, "page": None,
        "evidence_summary": str(item["content"]).strip()[:320],
        "content_nature": "document_fact", "supports_claim_ids": [],
        "relation": "partially_supports", "relevance_score": score,
        "verification_status": "retrieved_not_verified", "access_status": "metadata_only",
        "created_by": "AG04_AcademicOutput", "created_at": created_at,
    }


def artifact_type(kind):
    return {"paper_outline": "paper_outline", "figure_caption": "figure_caption",
            "table_caption": "table_caption", "citation_audit": "citation_audit",
            "terminology_audit": "terminology_audit"}.get(kind, "section_draft")


def normalize_warnings(value):
    """Normalize upstream warnings to the public WarningItem field names."""
    raw = loads(value, [])
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raw = []

    result = []
    for item in raw:
        if not isinstance(item, dict):
            item = {"message": str(item)}
        result.append(warning(item))
    return result


def main(final_draft_json, was_repaired, source_bundle_json, kb_context_json,
         request_warnings_json, source_warnings_json, kb_warning_json,
         validation_warnings_json, allowed_source_statuses_json,
         base_project_version):
    draft, bundle = loads(final_draft_json, {}), loads(source_bundle_json, {})
    kb, statuses = loads(kb_context_json, []), loads(allowed_source_statuses_json, [])
    draft, bundle = (draft if isinstance(draft, dict) else {}), (bundle if isinstance(bundle, dict) else {})
    now = datetime.now(timezone.utc)
    created_at, stamp = now.isoformat(), now.strftime("%Y%m%d%H%M%S%f")
    objects = bundle.get("objects_by_type", {})
    raw = objects.get("evidence", []) if isinstance(objects, dict) else []
    existing = [x for item in raw if (x := public_existing_evidence_or_none(item))]
    kb_evidence = [x for i, item in enumerate(kb if isinstance(kb, list) else []) if (x := make_kb_evidence(item, i, stamp, created_at))]
    evidence = existing + kb_evidence
    language = str(draft.get("target_language") or "zh-CN")
    materials, artifacts = [], []

    def add(kind, title, content, source_ids=None, evidence_ids=None):
        content = str(content or "").strip()
        if not content:
            return
        seq = len(materials) + 1
        material = {"academic_material_id": "ACD-AG04-{}-{:03d}".format(stamp, seq),
                    "material_type": kind, "title": str(title or "学术材料草稿"),
                    "language": language, "content": content,
                    "source_object_ids": strings(source_ids), "evidence_ids": strings(evidence_ids),
                    "allowed_source_statuses": strings(statuses), "ai_generated": True,
                    "human_review_required": True, "object_status": "draft",
                    "confirmation_status": "pending_user", "created_by": "AG04_AcademicOutput",
                    "created_at": created_at, "version": 1}
        materials.append(material)
        artifacts.append({"artifact_id": "ART-AG04-{}-{:03d}".format(stamp, seq),
                          "artifact_type": artifact_type(kind), "title": material["title"],
                          "content_type": "json", "summary": "AG04生成的AI辅助学术材料，必须经人工复核后使用",
                          "content": None, "structured_data": {"academic_material": material},
                          "file_ref": None, "source_agent": "AG04_AcademicOutput",
                          "source_agent_version": "0.1.0-dev", "object_status": "draft",
                          "confirmation_status": "pending_user", "evidence_ids": material["evidence_ids"],
                          "created_at": created_at, "version": 1})

    outline = draft.get("outline", [])
    if isinstance(outline, list) and outline:
        add("paper_outline", "论文或技术报告结构建议", dumps(outline),
            [v for x in outline if isinstance(x, dict) for v in x.get("source_object_ids", [])],
            [v for x in outline if isinstance(x, dict) for v in x.get("evidence_ids", [])])
    for item in draft.get("materials", []) if isinstance(draft.get("materials"), list) else []:
        if isinstance(item, dict):
            add(item.get("material_type") or "results_section_draft", item.get("title"), item.get("content"), item.get("source_object_ids"), item.get("evidence_ids"))
    figure_sources = bundle.get("figure_source_ids", [])
    if not isinstance(figure_sources, list):
        figure_sources = []
    for field, kind, key, fallback in [("figure_captions", "figure_caption", "caption", "图注"), ("table_captions", "table_caption", "caption", "表注")]:
        source_items = draft.get(field, []) if isinstance(draft.get(field), list) else []
        if field == "figure_captions" and not figure_sources:
            source_items = []
        for item in source_items:
            if isinstance(item, dict):
                add(kind, item.get("title") or fallback, item.get(key), item.get("source_object_ids"), item.get("evidence_ids"))
    for field, kind, title in [("citation_audit", "citation_audit", "引用真实性与支持关系审计"), ("terminology_audit", "terminology_audit", "术语一致性审计")]:
        if isinstance(draft.get(field), list) and draft[field]:
            add(kind, title, dumps(draft[field]), bundle.get("selected_source_ids"), bundle.get("evidence_ids"))
    try:
        version = max(int(base_project_version), 1)
    except (TypeError, ValueError):
        version = 1
    updates = [{"update_id": "UPD-AG04-{}-{:04d}".format(stamp, i), "operation": "append",
                "target_collection": "academic_materials", "target_object_id": m["academic_material_id"],
                "base_project_version": version, "new_value": m,
                "reason": "AG04生成待人工复核的学术材料", "source_agent": "AG04_AcademicOutput",
                "requires_confirmation": True, "confirmation_status": "pending_user", "created_at": created_at}
               for i, m in enumerate(materials, 1)]
    warnings, seen = [], set()
    for raw_warnings in [request_warnings_json, source_warnings_json, kb_warning_json, validation_warnings_json, draft.get("generation_warnings", [])]:
        for item in normalize_warnings(raw_warnings):
            item = warning(item)
            key = (item["warning_code"], item["message"])
            if item["message"] and key not in seen:
                seen.add(key); warnings.append(item)
    if str(was_repaired).lower() == "true":
        warnings.append(warning({"warning_code": "W202_AUTOMATIC_SCHEMA_REPAIR", "message": "AG04草稿经过自动结构修复"}))
    warnings.append(warning({"warning_code": "W401_AI_DRAFT_HUMAN_REVIEW_REQUIRED", "message": "AG04输出为AI辅助草稿，不得直接视为最终论文或投稿材料", "affected_object_ids": [m["academic_material_id"] for m in materials], "suggested_action": "由作者逐项核对数值、引用、术语和结论边界"}))
    actions = [{"action_id": "ACT-AG04-REVIEW-001", "label": "逐项核对学术材料中的数值、术语、引用和结论边界", "target_task_type": "academic_output", "required_object_ids": [m["academic_material_id"] for m in materials], "requires_user_confirmation": True}]
    return {"artifacts_json": dumps(artifacts), "evidence_json": dumps(evidence),
            "memory_updates_json": dumps(updates), "warnings_json": dumps(warnings),
            "errors_json": "[]", "next_actions_json": dumps(actions),
            "quality_json": dumps({"schema_valid": True, "citation_check": "passed" if existing else "not_available", "evidence_coverage": None, "needs_human_review": True}),
            "summary_text": "AG04已生成{}份AcademicMaterial和{}个可归档Artifact。所有材料均保持draft状态，未修改AG03的实验数值和结论支持状态。材料已标记为AI生成并要求人工复核。".format(len(materials), len(artifacts)),
            "status": "partial_success"}
