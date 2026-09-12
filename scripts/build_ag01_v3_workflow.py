#!/usr/bin/env python3
"""Build the compact, importable Xingchen AG01 v3 workflow.

The exported workflow deliberately keeps platform-specific node metadata from
known-good exports while replacing AG01's execution graph and business logic.
Running this script is deterministic: node, port, branch, and edge identifiers
are derived from stable names.
"""

from __future__ import annotations

import copy
import textwrap
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import yaml


ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "docs" / "Agent"
AG01_SOURCE = AGENT_DIR / "AG01_ResearchInsight_DEV_v2.1.yml"
AG02_SOURCE = AGENT_DIR / "AG02_ExperimentDesign_DEV_v0.2.yml"
OUTPUT = AGENT_DIR / "AG01_ResearchInsight_DEV_v3.0.yml"
WORKFLOW_NAME = OUTPUT.stem


def stable_uuid(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"zhiyan-ag01-v3:{name}"))


def typed_id(prefix: str, name: str) -> str:
    return f"{prefix}::{stable_uuid(name)}"


def clean_code(value: str) -> str:
    return textwrap.dedent(value).strip() + "\n"


def find_node(document: dict, label: str) -> dict:
    return copy.deepcopy(
        next(
            node
            for node in document["flowData"]["nodes"]
            if node.get("data", {}).get("label") == label
        )
    )


def output_port(name: str, node_key: str, schema_type: str = "string") -> dict:
    schema = {"type": schema_type, "default": ""}
    if schema_type == "array-object":
        schema = {"type": "array-object", "properties": []}
    return {
        "id": stable_uuid(f"port:{node_key}:out:{name}"),
        "name": name,
        "nameErrMsg": "",
        "schema": schema,
        "required": False,
    }


def ref_input(
    name: str,
    node_key: str,
    source_node: dict,
    source_name: str,
    schema_type: str = "string",
) -> dict:
    source_port = next(
        item
        for item in source_node["data"]["outputs"]
        if item["name"] == source_name
    )
    return {
        "id": stable_uuid(f"port:{node_key}:in:{name}"),
        "name": name,
        "nameErrMsg": "",
        "schema": {
            "type": schema_type,
            "value": {
                "type": "ref",
                "content": {
                    "name": source_name,
                    "id": source_port["id"],
                    "nodeId": source_node["id"],
                },
                "contentErrMsg": "",
            },
        },
        "fileType": "",
    }


def literal_input(
    name: str,
    node_key: str,
    value: str,
    schema_type: str = "string",
) -> dict:
    return {
        "id": stable_uuid(f"port:{node_key}:in:{name}"),
        "name": name,
        "nameErrMsg": "",
        "schema": {
            "type": schema_type,
            "value": {
                "type": "literal",
                "content": value,
                "contentErrMsg": "",
            },
        },
    }


def place(node: dict, x: float, y: float, width: int = 362, height: int = 116) -> dict:
    node["dragging"] = False
    node["selected"] = False
    node["width"] = width
    node["height"] = height
    node["position"] = {"x": x, "y": y}
    node["positionAbsolute"] = {"x": x, "y": y}
    return node


def make_code_node(
    template: dict,
    key: str,
    label: str,
    x: float,
    y: float,
    inputs: list[dict],
    outputs: list[tuple[str, str]],
    code: str,
) -> dict:
    node = copy.deepcopy(template)
    node["id"] = typed_id("ifly-code", key)
    place(node, x, y, height=142)
    node["data"]["label"] = label
    node["data"]["inputs"] = inputs
    node["data"]["outputs"] = [
        output_port(name, key, schema_type)
        for name, schema_type in outputs
    ]
    parameter = node["data"]["nodeParam"]
    parameter["code"] = clean_code(code)
    parameter["codeErrMsg"] = ""
    parameter.pop("handlingEdge", None)
    parameter.pop("exceptionHandlingEdge", None)
    parameter.pop("remark", None)
    parameter.pop("remarkVisible", None)
    node.pop("retryConfig", None)
    return node


def make_edge(source: dict, target: dict, *, handle: str | None = None, key: str = "") -> dict:
    suffix = f":{handle}" if handle else ""
    edge_id = typed_id("edge", key or f"{source['id']}->{target['id']}{suffix}")
    edge = {
        "source": source["id"],
        "target": target["id"],
        "type": "customEdge",
        "id": edge_id,
        "markerEnd": {"color": "#6356EA", "type": "arrow"},
        "data": {"edgeType": "curve"},
    }
    if handle:
        edge["sourceHandle"] = handle
    return edge


INPUT_BRIDGE_CODE = r'''
    # -*- coding: utf-8 -*-
    import json


    def normalize_text(value):
        if value is None:
            return ""
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value).strip()


    def main(request_json, AGENT_USER_INPUT):
        formal_input = normalize_text(request_json)
        debug_input = normalize_text(AGENT_USER_INPUT)
        if formal_input:
            return {
                "effective_request_json": formal_input,
                "input_source": "request_json"
            }
        if debug_input:
            return {
                "effective_request_json": debug_input,
                "input_source": "AGENT_USER_INPUT"
            }
        return {
            "effective_request_json": "",
            "input_source": "empty"
        }
'''


PARSE_VALIDATE_CODE = r'''
    # -*- coding: utf-8 -*-
    import json
    from datetime import datetime, timezone


    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


    def safe_text(value, limit=12000):
        if value is None:
            return ""
        return str(value).strip()[:limit]


    def safe_int(value, default=0):
        try:
            return int(value)
        except Exception:
            return default


    def make_error(code, message, field, action):
        return {
            "error_code": code,
            "message": message,
            "field": field,
            "recoverable": True,
            "suggested_action": action
        }


    def contains_sensitive_rejected(root):
        stack = [root]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                if current.get("privacy_level") == "sensitive_rejected":
                    return True
                stack.extend(current.values())
            elif isinstance(current, list):
                stack.extend(current)
        return False


    def parse_value(value):
        if isinstance(value, dict):
            return value, False
        text = safe_text(value, 50000)
        if not text:
            raise ValueError("输入为空")
        fenced = text
        if fenced.startswith("```json"):
            fenced = fenced[7:]
        elif fenced.startswith("```"):
            fenced = fenced[3:]
        if fenced.endswith("```"):
            fenced = fenced[:-3]
        try:
            parsed = json.loads(fenced.strip())
            if not isinstance(parsed, dict):
                raise ValueError("顶层必须是JSON对象")
            return parsed, False
        except json.JSONDecodeError:
            token = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
            request = {
                "schema_version": "1.0.0",
                "request_id": "REQ-AG01-DEBUG-" + token,
                "trace_id": "TRC-AG01-DEBUG-" + token,
                "project_id": "PRJ-AG01-DEBUG",
                "base_project_version": 1,
                "task_type": "research_insight",
                "user_query": text,
                "input_files": [],
                "context_snapshot": {"scope": "xingchen_manual_debug"},
                "payload": {
                    "user_input": text,
                    "research_topic": text,
                    "research_background": "平台手动试运行输入",
                    "requested_tasks": [
                        "literature_evidence",
                        "method_comparison",
                        "research_gap",
                        "candidate_innovations"
                    ],
                    "focus_questions": [text],
                    "research_constraints": ["不得伪造来源或研究结论"]
                },
                "requested_output": {
                    "language": "zh-CN",
                    "formats": ["structured_json", "summary_text"],
                    "citation_required": True
                },
                "caller": {"agent_id": "manual_debug", "agent_version": "1.0.0"},
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            return request, True


    def main(request_json):
        result = {
            "route": "failed",
            "normalized_request_json": "{}",
            "research_context_json": "{}",
            "uploaded_sources_json": "[]",
            "errors_json": "[]",
            "questions_json": "[]",
            "request_id": "REQ-AG01-INVALID",
            "trace_id": "TRC-AG01-INVALID",
            "project_id": "PRJ-AG01-INVALID",
            "base_project_version": 1
        }
        try:
            request, debug_mode = parse_value(request_json)
        except Exception as exc:
            result["errors_json"] = compact([make_error(
                "E100_INVALID_REQUEST",
                "无法解析AG01请求：" + safe_text(exc, 300),
                "request_json",
                "传入AgentRequest JSON，或在平台试运行框输入研究主题"
            )])
            return result

        request_id = safe_text(request.get("request_id"))
        trace_id = safe_text(request.get("trace_id"))
        project_id = safe_text(request.get("project_id"))
        base_version = safe_int(request.get("base_project_version"), 0)
        result.update({
            "normalized_request_json": compact(request),
            "request_id": request_id or "REQ-AG01-INVALID",
            "trace_id": trace_id or "TRC-AG01-INVALID",
            "project_id": project_id or "PRJ-AG01-INVALID",
            "base_project_version": max(base_version, 1)
        })

        errors = []
        required = {
            "schema_version": request.get("schema_version"),
            "request_id": request_id,
            "trace_id": trace_id,
            "project_id": project_id,
            "base_project_version": base_version,
            "task_type": request.get("task_type"),
            "context_snapshot": request.get("context_snapshot"),
            "payload": request.get("payload"),
            "caller": request.get("caller"),
            "created_at": request.get("created_at")
        }
        for field, value in required.items():
            if value is None or value == "" or value == {} or value == 0:
                errors.append(make_error(
                    "E101_MISSING_REQUIRED_FIELD",
                    "缺少或无法使用必填字段：" + field,
                    field,
                    "补充该字段后重新调用AG01"
                ))
        if request.get("schema_version") not in (None, "1.0.0"):
            errors.append(make_error(
                "E102_SCHEMA_VALIDATION_FAILED",
                "AG01仅接受schema_version=1.0.0",
                "schema_version",
                "使用公共合同1.0.0重新构造请求"
            ))
        if request.get("task_type") not in (None, "research_insight"):
            errors.append(make_error(
                "E103_UNSUPPORTED_TASK_TYPE",
                "该工作流仅处理research_insight任务",
                "task_type",
                "由AG00路由到正确的专业Agent"
            ))
        for field, value, prefix in (
            ("request_id", request_id, "REQ-"),
            ("trace_id", trace_id, "TRC-"),
            ("project_id", project_id, "PRJ-")
        ):
            if value and not value.startswith(prefix):
                errors.append(make_error(
                    "E102_SCHEMA_VALIDATION_FAILED",
                    field + "格式不符合公共合同",
                    field,
                    "使用" + prefix + "前缀"
                ))
        if base_version < 1:
            errors.append(make_error(
                "E102_SCHEMA_VALIDATION_FAILED",
                "base_project_version必须大于等于1",
                "base_project_version",
                "传入当前项目版本"
            ))
        if contains_sensitive_rejected(request):
            result["route"] = "blocked"
            errors.append(make_error(
                "E500_SENSITIVE_DATA_REJECTED",
                "请求包含被标记为拒绝处理的敏感数据",
                "privacy_level",
                "完成脱敏后重新提交"
            ))

        payload = request.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        snapshot = request.get("context_snapshot")
        if not isinstance(snapshot, dict):
            snapshot = {}
        user_query = safe_text(request.get("user_query") or payload.get("user_input"), 6000)
        topic = safe_text(
            payload.get("research_topic")
            or snapshot.get("research_topic")
            or user_query,
            2000
        )
        if not user_query and not topic:
            errors.append(make_error(
                "E101_MISSING_REQUIRED_FIELD",
                "缺少研究主题或研究问题",
                "user_query",
                "说明研究主题、对象、任务和期望输出"
            ))

        if errors and result["route"] != "blocked":
            result["route"] = "failed"
            result["errors_json"] = compact(errors)
            return result

        focus_questions = payload.get("focus_questions")
        if not isinstance(focus_questions, list):
            focus_questions = []
        focus_questions = [safe_text(item, 1000) for item in focus_questions if safe_text(item, 1000)]
        if not focus_questions and user_query:
            focus_questions = [user_query]
        tasks = payload.get("requested_tasks")
        if not isinstance(tasks, list) or not tasks:
            tasks = [
                "literature_evidence",
                "method_comparison",
                "research_gap",
                "candidate_innovations"
            ]
        constraints = payload.get("research_constraints")
        if not isinstance(constraints, list):
            constraints = []
        known_constraints = snapshot.get("known_constraints")
        if isinstance(known_constraints, list):
            constraints.extend(known_constraints)

        uploaded_sources = []
        uploaded = payload.get("uploaded_file_context")
        if not isinstance(uploaded, list):
            uploaded = []
        input_files = request.get("input_files")
        if not isinstance(input_files, list):
            input_files = []
        input_file_ids = {
            safe_text(item.get("file_id"), 160)
            for item in input_files
            if isinstance(item, dict)
            and safe_text(item.get("file_id"), 160).startswith("FILE-")
            and item.get("privacy_level") != "sensitive_rejected"
        }
        for file_index, item in enumerate(uploaded[:6], start=1):
            if not isinstance(item, dict):
                continue
            file_id = safe_text(item.get("file_id"), 160)
            title = safe_text(item.get("name") or "用户上传文献", 500)
            parsed = item.get("parsed")
            if not isinstance(parsed, dict):
                parsed = {}
            if (
                file_id not in input_file_ids
                or item.get("parse_status") != "parsed"
                or parsed.get("kind") != "pdf"
            ):
                continue
            excerpts = parsed.get("excerpts")
            if not isinstance(excerpts, list):
                excerpts = []
            for excerpt_index, excerpt in enumerate(excerpts[:8], start=1):
                if not isinstance(excerpt, dict):
                    continue
                text = safe_text(excerpt.get("text"), 5000)
                page = safe_int(excerpt.get("page"), 0)
                if not text or not file_id.startswith("FILE-"):
                    continue
                uploaded_sources.append({
                    "source_id": "SRC-UPLOAD-%02d-%02d" % (file_index, excerpt_index),
                    "source_type": "uploaded_document",
                    "evidence_level": "C_project_material",
                    "title": title,
                    "authors": [],
                    "year": None,
                    "venue_or_publisher": None,
                    "doi": None,
                    "url": None,
                    "file_id": file_id,
                    "section": None,
                    "page": page if page > 0 else None,
                    "content": text,
                    "relevance_score": None,
                    "verification_status": "uploaded_text_parsed",
                    "access_status": "local_parsed",
                    "eligible_for_evidence": True
                })

        provided_leads = []
        source_title = safe_text(snapshot.get("source_title"), 500)
        source_doi = safe_text(snapshot.get("source_doi"), 300)
        source_url = safe_text(snapshot.get("source_url"), 1000)
        if source_title or source_doi or source_url:
            provided_leads.append({
                "source_id": "SRC-USER-LEAD-01",
                "source_type": "user_provided_lead",
                "title": source_title,
                "doi": source_doi or None,
                "url": source_url or None,
                "eligible_for_evidence": False,
                "reason": "仅有书目信息或链接，尚无正文或外部核验结果"
            })

        context = {
            "user_query": user_query,
            "research_topic": topic,
            "research_background": safe_text(
                payload.get("research_background")
                or snapshot.get("research_background_summary"),
                5000
            ),
            "focus_questions": focus_questions[:8],
            "requested_tasks": [safe_text(item, 100) for item in tasks[:10]],
            "research_constraints": [safe_text(item, 500) for item in constraints[:12]],
            "provided_source_leads": provided_leads,
            "requested_output": request.get("requested_output") or {},
            "debug_mode": debug_mode
        }
        result.update({
            "route": "ready",
            "research_context_json": compact(context),
            "uploaded_sources_json": compact(uploaded_sources),
            "errors_json": "[]",
            "questions_json": "[]"
        })
        return result
'''


BUILD_QUERIES_CODE = r'''
    # -*- coding: utf-8 -*-
    import json


    def parse_object(value):
        if isinstance(value, dict):
            return value
        try:
            parsed = json.loads(str(value or "{}"))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


    def clean(value, limit):
        return " ".join(str(value or "").split())[:limit]


    def main(research_context_json):
        context = parse_object(research_context_json)
        topic = clean(context.get("research_topic"), 500)
        questions = context.get("focus_questions")
        if not isinstance(questions, list):
            questions = []
        question_text = "；".join(clean(item, 300) for item in questions[:3] if clean(item, 300))
        seed = topic or question_text or "科研问题分析"
        kb01_query = clean(
            "研究主题：%s；需要的权威背景：术语定义、科研规范、证据评价与方法比较原则。%s"
            % (seed, ("研究问题：" + question_text) if question_text else ""),
            900
        )
        kb03_query = clean(
            "研究主题：%s；研究问题：%s；检索目标：相关论文、方法、基线、结果、局限与研究空白。"
            % (seed, question_text or seed),
            1200
        )
        return {
            "kb01_query": kb01_query,
            "kb03_query": kb03_query
        }
'''


BUILD_SOURCE_BUNDLE_CODE = r'''
    # -*- coding: utf-8 -*-
    import json


    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


    def parse_list(value):
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for key in ("results", "result", "data"):
                if isinstance(value.get(key), list):
                    return value[key]
            return []
        try:
            parsed = json.loads(str(value or "[]"))
            return parse_list(parsed)
        except Exception:
            return []


    def text(value, limit=5000):
        if value is None:
            return ""
        return " ".join(str(value).split())[:limit]


    def number(value):
        try:
            score = float(value)
            return score if 0 <= score <= 1 else None
        except Exception:
            return None


    def nested_value(item, keys):
        for container_name in ("references", "docInfo"):
            container = item.get(container_name)
            if isinstance(container, dict):
                for key in keys:
                    if container.get(key) not in (None, ""):
                        return container.get(key)
        for key in keys:
            if item.get(key) not in (None, ""):
                return item.get(key)
        return None


    def main(uploaded_sources_json, kb01_results, kb03_results, research_context_json):
        uploaded = parse_list(uploaded_sources_json)
        authority = []
        for index, item in enumerate(parse_list(kb01_results)[:5], start=1):
            if not isinstance(item, dict):
                continue
            content = text(item.get("content") or item.get("context"), 2400)
            if not content:
                continue
            authority.append({
                "source_id": "SRC-KB01-%02d" % index,
                "source_type": "authority_context",
                "title": text(item.get("title") or item.get("fileName") or "KB01权威背景", 400),
                "content": content,
                "relevance_score": number(item.get("score")),
                "eligible_for_evidence": False,
                "reason": "KB01仅用于术语、规范和权威上下文，不作为论文效果证据"
            })

        paper_sources = []
        paper_leads = []
        for index, item in enumerate(parse_list(kb03_results)[:8], start=1):
            if not isinstance(item, dict):
                continue
            title = text(item.get("title") or item.get("fileName"), 500)
            content = text(item.get("content") or item.get("context"), 3500)
            locator = text(item.get("chunkId") or item.get("docId"), 300)
            source = {
                "source_id": "SRC-KB03-%02d" % index,
                "source_type": "knowledge_base_paper",
                "evidence_level": "B_peer_reviewed",
                "title": title,
                "authors": [],
                "year": None,
                "venue_or_publisher": None,
                "doi": None,
                "url": None,
                "file_id": None,
                "section": text(nested_value(item, ("section", "chapter")), 300) or None,
                "page": None,
                "content": content,
                "relevance_score": number(item.get("score")),
                "verification_status": "kb_metadata_present",
                "access_status": "kb_retrieved",
                "locator": locator,
                "eligible_for_evidence": bool(title and content and locator)
            }
            raw_year = nested_value(item, ("year", "publicationYear"))
            try:
                year = int(raw_year)
                source["year"] = year if 1000 <= year <= 9999 else None
            except Exception:
                pass
            raw_authors = nested_value(item, ("authors", "author"))
            if isinstance(raw_authors, list):
                source["authors"] = [text(value, 160) for value in raw_authors[:20] if text(value, 160)]
            elif raw_authors:
                source["authors"] = [text(raw_authors, 500)]
            for target, keys, limit in (
                ("venue_or_publisher", ("venue", "publisher", "journal"), 400),
                ("doi", ("doi", "DOI"), 300),
                ("url", ("url", "sourceUrl"), 1000)
            ):
                raw = nested_value(item, keys)
                source[target] = text(raw, limit) or None
            raw_page = nested_value(item, ("page", "pageNumber"))
            try:
                page = int(raw_page)
                source["page"] = page if page > 0 else None
            except Exception:
                pass
            if source["eligible_for_evidence"]:
                paper_sources.append(source)
            elif title or content:
                source["reason"] = "缺少题名、正文或可定位标识，仅作为检索线索"
                paper_leads.append(source)

        valid_uploaded = [
            item for item in uploaded
            if isinstance(item, dict)
            and item.get("eligible_for_evidence") is True
            and text(item.get("content"))
            and text(item.get("file_id")).startswith("FILE-")
        ]
        context = {}
        try:
            context = json.loads(str(research_context_json or "{}"))
        except Exception:
            pass
        user_leads = context.get("provided_source_leads") if isinstance(context, dict) else []
        if not isinstance(user_leads, list):
            user_leads = []
        warnings = []
        if paper_leads:
            warnings.append({
                "warning_code": "W_AG01_KB03_METADATA_INCOMPLETE",
                "message": "部分KB03命中缺少题名或定位信息，仅作为待核验线索。"
            })
        if user_leads:
            warnings.append({
                "warning_code": "W_AG01_USER_SOURCE_UNVERIFIED",
                "message": "用户提供的DOI或URL尚无正文核验结果，未直接生成EvidenceItem。"
            })
        eligible = (valid_uploaded + paper_sources)[:16]
        if not eligible:
            warnings.append({
                "warning_code": "W_AG01_NO_FORMAL_EVIDENCE",
                "message": "当前没有满足题名与定位要求的正式证据来源。"
            })
        bundle = {
            "eligible_evidence_sources": eligible,
            "authority_context": authority,
            "unverified_leads": (paper_leads + user_leads)[:12],
            "evidence_policy": {
                "kb01_can_create_evidence": False,
                "kb03_requires_title_content_locator": True,
                "user_doi_url_requires_fulltext_or_external_verification": True,
                "uploaded_pdf_excerpt_requires_file_id_and_page_text": True
            },
            "warnings": warnings
        }
        return {
            "source_bundle_json": compact(bundle),
            "evidence_source_count": len(eligible),
            "authority_context_count": len(authority),
            "unverified_lead_count": len(paper_leads) + len(user_leads),
            "bundle_warnings_json": compact(warnings)
        }
'''


GATE_AND_PACKAGE_CODE = r'''
    # -*- coding: utf-8 -*-
    import json
    from datetime import datetime, timezone


    AGENT_ID = "AG01_ResearchInsight"
    AGENT_VERSION = "0.3.0-dev"
    TASK_TYPE = "research_insight"
    ALLOWED_RELATIONS = {
        "supports", "partially_supports", "contradicts",
        "does_not_address", "uncertain"
    }


    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


    def text(value, limit=4000):
        if value is None:
            return ""
        return " ".join(str(value).split())[:limit]


    def safe_int(value, default=0):
        try:
            return int(value)
        except Exception:
            return default


    def parse_object(value):
        if isinstance(value, dict):
            return value, True
        raw = str(value or "").strip()
        if raw.startswith("```json"):
            raw = raw[7:]
        elif raw.startswith("```"):
            raw = raw[3:]
        if raw.endswith("```"):
            raw = raw[:-3]
        try:
            parsed = json.loads(raw.strip() or "{}")
            return (parsed, True) if isinstance(parsed, dict) else ({}, False)
        except Exception:
            return {}, False


    def as_list(value):
        return value if isinstance(value, list) else []


    def unique_strings(value, limit=20, item_limit=1500):
        result = []
        for item in as_list(value):
            if isinstance(item, dict):
                candidate = text(
                    item.get("text")
                    or item.get("question")
                    or item.get("gap")
                    or item.get("innovation")
                    or item.get("summary"),
                    item_limit
                )
            else:
                candidate = text(item, item_limit)
            if candidate and candidate not in result:
                result.append(candidate)
            if len(result) >= limit:
                break
        return result


    def warning(code, message, affected=None, action=None):
        return {
            "warning_code": code,
            "message": message,
            "affected_object_ids": affected or [],
            "suggested_action": action
        }


    def artifact(artifact_id, artifact_type, title, summary, data, evidence_ids, now):
        return {
            "artifact_id": artifact_id,
            "artifact_type": artifact_type,
            "title": title,
            "content_type": "application/json",
            "summary": summary,
            "content": data,
            "structured_data": data,
            "file_ref": None,
            "source_agent": AGENT_ID,
            "source_agent_version": AGENT_VERSION,
            "object_status": "proposed",
            "confirmation_status": "pending_user",
            "evidence_ids": evidence_ids,
            "created_at": now,
            "version": 1
        }


    def main(
        normalized_request_json,
        research_context_json,
        source_bundle_json,
        insight_draft_json,
        bundle_warnings_json
    ):
        request, request_ok = parse_object(normalized_request_json)
        context, context_ok = parse_object(research_context_json)
        bundle, bundle_ok = parse_object(source_bundle_json)
        draft, draft_ok = parse_object(insight_draft_json)
        now = datetime.now(timezone.utc).isoformat()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")

        eligible_sources = as_list(bundle.get("eligible_evidence_sources"))
        source_map = {
            text(item.get("source_id"), 200): item
            for item in eligible_sources
            if isinstance(item, dict) and text(item.get("source_id"), 200)
        }
        interpretations = as_list(draft.get("evidence_interpretations"))
        selected = []
        selected_meta = {}
        for item in interpretations:
            if not isinstance(item, dict):
                continue
            source_id = text(item.get("source_id"), 200)
            if source_id in source_map and source_id not in selected:
                selected.append(source_id)
                selected_meta[source_id] = item
        if draft_ok and source_map and not selected:
            selected = list(source_map.keys())[:6]

        evidence = []
        for index, source_id in enumerate(selected[:10], start=1):
            source = source_map[source_id]
            meta = selected_meta.get(source_id, {})
            relation = text(meta.get("relation"), 100)
            if relation not in ALLOWED_RELATIONS:
                relation = "uncertain"
            raw_claim_ids = meta.get("claim_ids")
            claim_ids = []
            if isinstance(raw_claim_ids, list):
                claim_ids = [
                    text(value, 200)
                    for value in raw_claim_ids[:8]
                    if text(value, 200).startswith("CLM-")
                ]
            summary = text(meta.get("evidence_summary"), 1800)
            if not summary:
                summary = text(source.get("content"), 900)
            evidence_id = "EVD-AG01-%s-%02d" % (stamp, index)
            evidence.append({
                "evidence_id": evidence_id,
                "source_id": source_id,
                "source_type": text(source.get("source_type"), 200) or "unknown",
                "evidence_level": source.get("evidence_level") or "D_unverified",
                "title": text(source.get("title"), 500) or "未命名来源",
                "authors": [text(item, 200) for item in as_list(source.get("authors"))[:20] if text(item, 200)],
                "year": source.get("year") if isinstance(source.get("year"), int) else None,
                "venue_or_publisher": text(source.get("venue_or_publisher"), 500) or None,
                "doi": text(source.get("doi"), 300) or None,
                "url": text(source.get("url"), 1000) or None,
                "file_id": (
                    text(source.get("file_id"), 200)
                    if text(source.get("file_id"), 200).startswith("FILE-")
                    else None
                ),
                "section": text(source.get("section"), 300) or None,
                "page": source.get("page") if isinstance(source.get("page"), int) and source.get("page") > 0 else None,
                "evidence_summary": summary or "该来源已进入证据表，具体含义需人工复核。",
                "content_nature": "document_fact",
                "supports_claim_ids": claim_ids,
                "relation": relation,
                "relevance_score": source.get("relevance_score") if isinstance(source.get("relevance_score"), (int, float)) else None,
                "verification_status": text(source.get("verification_status"), 200) or "source_metadata_checked",
                "access_status": text(source.get("access_status"), 200) or "available_in_request",
                "created_by": AGENT_ID,
                "created_at": now
            })

        questions = unique_strings(draft.get("research_questions"), 8, 1200)
        if not questions:
            questions = unique_strings(context.get("focus_questions"), 8, 1200)
        if not questions:
            fallback_question = text(context.get("user_query") or context.get("research_topic"), 1200)
            if fallback_question:
                questions = [fallback_question]
        question_rows = [
            {
                "research_question_id": "RQ-AG01-%s-%02d" % (stamp, index),
                "question": item,
                "content_nature": "agent_suggestion",
                "confirmation_status": "pending_user"
            }
            for index, item in enumerate(questions[:8], start=1)
        ]

        method = draft.get("method_comparison")
        if not isinstance(method, dict):
            method = {}
        method = {
            "comparison_dimensions": as_list(method.get("comparison_dimensions"))[:12],
            "methods": as_list(method.get("methods"))[:12],
            "advantages": unique_strings(method.get("advantages"), 12, 1200),
            "limitations": unique_strings(method.get("limitations"), 12, 1200),
            "boundary": text(method.get("boundary"), 1800) or "仅限当前可用来源；需结合原文与实验条件复核。"
        }
        research_status = unique_strings(draft.get("research_status"), 16, 1600)
        gaps = unique_strings(draft.get("research_gaps"), 12, 1600)
        innovations = unique_strings(draft.get("candidate_innovations"), 10, 1600)
        if not innovations:
            innovations = ["围绕当前研究问题补足证据、基线和可证伪评价条件后，再形成候选创新方案。"]
        innovation_rows = [
            {
                "innovation_id": "INN-AG01-%s-%02d" % (stamp, index),
                "proposal": item,
                "content_nature": "agent_suggestion",
                "confirmation_status": "pending_user",
                "validation_required": True
            }
            for index, item in enumerate(innovations[:10], start=1)
        ]

        evidence_ids = [item["evidence_id"] for item in evidence]
        artifact_ids = {
            "evidence": "ART-AG01-EVIDENCE-" + stamp,
            "method": "ART-AG01-METHOD-" + stamp,
            "status": "ART-AG01-STATUS-" + stamp,
            "questions": "ART-AG01-QUESTIONS-" + stamp,
            "innovations": "ART-AG01-INNOVATIONS-" + stamp
        }
        evidence_data = {
            "rows": evidence,
            "unverified_leads": as_list(bundle.get("unverified_leads"))[:12],
            "evidence_policy": bundle.get("evidence_policy") or {}
        }
        artifacts = [
            artifact(
                artifact_ids["evidence"], "literature_evidence_table", "文献证据表",
                "纳入%d条可定位证据；另有%d条待核验线索。" % (
                    len(evidence), len(as_list(bundle.get("unverified_leads")))
                ),
                evidence_data, evidence_ids, now
            ),
            artifact(
                artifact_ids["method"], "method_comparison", "方法比较",
                "依据当前来源整理方法、优势、局限和适用边界。",
                method, evidence_ids, now
            ),
            artifact(
                artifact_ids["status"], "research_status_summary", "研究现状与空白",
                "研究现状与研究空白均受当前证据范围约束。",
                {"research_status": research_status, "research_gaps": gaps},
                evidence_ids, now
            ),
            artifact(
                artifact_ids["questions"], "research_question_set", "研究问题集",
                "形成%d个待用户确认的研究问题。" % len(question_rows),
                {"questions": question_rows}, evidence_ids, now
            ),
            artifact(
                artifact_ids["innovations"], "candidate_innovation_set", "候选创新集",
                "形成%d个待验证、待用户确认的候选创新。" % len(innovation_rows),
                {"innovations": innovation_rows}, [], now
            )
        ]

        memory_updates = []
        base_version = max(safe_int(request.get("base_project_version"), 1), 1)
        for row in question_rows:
            memory_updates.append({
                "update_id": "UPD-AG01-RQ-%s-%02d" % (stamp, len(memory_updates) + 1),
                "operation": "append",
                "target_collection": "research_questions",
                "target_object_id": row["research_question_id"],
                "base_project_version": base_version,
                "new_value": row,
                "reason": "保存AG01提出的待确认研究问题",
                "source_agent": AGENT_ID,
                "requires_confirmation": True,
                "confirmation_status": "pending_user",
                "created_at": now
            })
        for row in innovation_rows:
            memory_updates.append({
                "update_id": "UPD-AG01-INN-%s-%02d" % (stamp, len(memory_updates) + 1),
                "operation": "append",
                "target_collection": "candidate_innovations",
                "target_object_id": row["innovation_id"],
                "base_project_version": base_version,
                "new_value": row,
                "reason": "保存AG01提出的待验证候选创新",
                "source_agent": AGENT_ID,
                "requires_confirmation": True,
                "confirmation_status": "pending_user",
                "created_at": now
            })

        warnings = []
        raw_bundle_warnings = []
        try:
            raw_bundle_warnings = json.loads(str(bundle_warnings_json or "[]"))
        except Exception:
            pass
        for item in raw_bundle_warnings:
            if isinstance(item, dict):
                warnings.append(warning(
                    text(item.get("warning_code"), 200) or "W_AG01_SOURCE_WARNING",
                    text(item.get("message"), 1000) or "来源存在待复核项。",
                    list(artifact_ids.values())
                ))
        if not draft_ok:
            warnings.append(warning(
                "W_AG01_MODEL_OUTPUT_FALLBACK",
                "大模型输出无法解析，已返回由输入与可用来源机械构造的保守结果。",
                list(artifact_ids.values()),
                "检查模型节点输出并人工补充研究现状、方法比较和研究空白"
            ))
        for item in unique_strings(draft.get("generation_warnings"), 10, 800):
            warnings.append(warning(
                "W_AG01_MODEL_GENERATION_NOTE",
                item,
                list(artifact_ids.values())
            ))
        if not evidence:
            warnings.append(warning(
                "W_AG01_INSUFFICIENT_EVIDENCE",
                "当前没有可生成EvidenceItem的已定位来源，研究现状、空白和创新均只能作为待验证建议。",
                list(artifact_ids.values()),
                "上传可解析PDF，或完善KB03论文题名与定位元数据后重试"
            ))
        warnings.append(warning(
            "W_AG01_HUMAN_REVIEW_REQUIRED",
            "研究问题、研究空白和候选创新需由用户结合原始文献确认。",
            [artifact_ids["questions"], artifact_ids["innovations"]],
            "确认后再进入AG02实验设计"
        ))

        status = "success" if (draft_ok and evidence and questions) else "partial_success"
        if status == "success":
            summary = "AG01已完成证据准入、方法比较、研究现状、研究问题和候选创新整理，共纳入%d条可定位证据。" % len(evidence)
            citation_check = "passed"
        else:
            summary = "AG01已返回可审阅的研究洞察草案，但证据或模型结构化输出不完整；当前结果需补证和人工确认。"
            citation_check = "insufficient_evidence" if not evidence else "partial"
        summary_text = summary + " 本内容由AI辅助生成，仅供科研参考。"
        eligible_count = len(source_map)
        coverage = (float(len(evidence)) / eligible_count) if eligible_count else 0.0
        response = {
            "schema_version": "1.0.0",
            "response_id": "RSP-AG01-" + stamp,
            "request_id": text(request.get("request_id"), 300) or "REQ-AG01-INVALID",
            "trace_id": text(request.get("trace_id"), 300) or "TRC-AG01-INVALID",
            "project_id": text(request.get("project_id"), 300) or "PRJ-AG01-INVALID",
            "base_project_version": base_version,
            "agent_id": AGENT_ID,
            "agent_version": AGENT_VERSION,
            "task_type": TASK_TYPE,
            "status": status,
            "summary_text": summary_text,
            "artifacts": artifacts,
            "evidence": evidence,
            "memory_updates": memory_updates,
            "warnings": warnings,
            "errors": [],
            "next_actions": [{
                "action_id": "ACT-AG01-CONFIRM-" + stamp,
                "label": "确认研究问题与候选创新后进入实验设计",
                "target_task_type": "experiment_design",
                "required_object_ids": [
                    item["research_question_id"] for item in question_rows
                ] + [item["innovation_id"] for item in innovation_rows],
                "requires_user_confirmation": True
            }],
            "quality": {
                "schema_valid": bool(request_ok and context_ok and bundle_ok),
                "citation_check": citation_check,
                "evidence_coverage": min(max(coverage, 0.0), 1.0),
                "needs_human_review": True
            },
            "created_at": now
        }
        return {
            "response_json": compact(response),
            "summary_text": summary_text,
            "status": status
        }
'''


PACKAGE_REQUEST_ERROR_CODE = r'''
    # -*- coding: utf-8 -*-
    import json
    from datetime import datetime, timezone


    def text(value, limit=1000):
        return str(value or "").strip()[:limit]


    def safe_int(value):
        try:
            return max(int(value), 1)
        except Exception:
            return 1


    def parse_list(value):
        if isinstance(value, list):
            return value
        try:
            parsed = json.loads(str(value or "[]"))
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []


    def main(route, errors_json, questions_json, request_id, trace_id, project_id, base_project_version):
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%d%H%M%S%f")
        status = text(route, 100)
        if status not in {"failed", "blocked", "need_user_input"}:
            status = "failed"
        errors = []
        allowed_codes = {
            "E100_INVALID_REQUEST", "E101_MISSING_REQUIRED_FIELD",
            "E102_SCHEMA_VALIDATION_FAILED", "E103_UNSUPPORTED_TASK_TYPE",
            "E500_SENSITIVE_DATA_REJECTED", "E501_OUT_OF_SCOPE"
        }
        for item in parse_list(errors_json):
            if not isinstance(item, dict):
                continue
            code = text(item.get("error_code"), 200)
            errors.append({
                "error_code": code if code in allowed_codes else "E100_INVALID_REQUEST",
                "message": text(item.get("message"), 1000) or "AG01请求未通过校验",
                "field": text(item.get("field"), 300) or None,
                "recoverable": bool(item.get("recoverable", True)),
                "suggested_action": text(item.get("suggested_action"), 1000) or "修正请求后重新调用AG01"
            })
        if not errors:
            errors = [{
                "error_code": "E100_INVALID_REQUEST",
                "message": "AG01请求未通过输入校验",
                "field": "request_json",
                "recoverable": True,
                "suggested_action": "检查公共请求合同和必填字段"
            }]
        summary = "AG01请求未通过输入校验，未进入知识库检索和研究洞察生成阶段。"
        if status == "blocked":
            summary = "AG01请求因敏感数据标记被阻断，未进入检索和生成阶段。"
        response = {
            "schema_version": "1.0.0",
            "response_id": "RSP-AG01-ERROR-" + stamp,
            "request_id": text(request_id, 300) or "REQ-AG01-INVALID",
            "trace_id": text(trace_id, 300) or "TRC-AG01-INVALID",
            "project_id": text(project_id, 300) or "PRJ-AG01-INVALID",
            "base_project_version": safe_int(base_project_version),
            "agent_id": "AG01_ResearchInsight",
            "agent_version": "0.3.0-dev",
            "task_type": "research_insight",
            "status": status,
            "summary_text": summary,
            "artifacts": [],
            "evidence": [],
            "memory_updates": [],
            "warnings": [],
            "errors": errors,
            "next_actions": [],
            "quality": {
                "schema_valid": True,
                "citation_check": "not_required",
                "evidence_coverage": None,
                "needs_human_review": True
            },
            "created_at": now.isoformat()
        }
        return {
            "response_json": json.dumps(response, ensure_ascii=False, separators=(",", ":")),
            "summary_text": summary,
            "status": status
        }
'''


LLM_SYSTEM_PROMPT = """你是智研工坊的研究洞察Agent（AG01）。你的任务是把给定研究上下文和受控来源整理成结构化研究洞察草案。

必须遵守：
1. 只能引用来源包中确实存在的source_id，不得创造来源、作者、题名、DOI、URL、页码、数据或实验结论。
2. eligible_evidence_sources可用于事实性证据；authority_context仅用于术语、规范和方法原则；unverified_leads只能标记为待核验线索。
3. 研究空白不能由“没有检索到”直接推出；必须写明当前来源边界。
4. 候选创新属于agent_suggestion，必须等待用户和后续实验验证。
5. 只输出一个JSON对象，不要Markdown围栏，不要解释性前后缀。

JSON结构：
{
  "research_questions": ["..."],
  "evidence_interpretations": [
    {
      "source_id": "SRC-...",
      "evidence_summary": "仅概括该来源片段直接支持的内容",
      "relation": "supports|partially_supports|contradicts|does_not_address|uncertain",
      "claim_ids": ["CLM-AG01-001"]
    }
  ],
  "method_comparison": {
    "comparison_dimensions": [],
    "methods": [],
    "advantages": [],
    "limitations": [],
    "boundary": "..."
  },
  "research_status": ["..."],
  "research_gaps": ["..."],
  "candidate_innovations": ["..."],
  "generation_warnings": ["..."]
}"""


LLM_USER_PROMPT = """请按系统规则完成一次受控的研究洞察生成。

研究上下文：
{{research_context_json}}

受控来源包：
{{source_bundle_json}}

先在内部核对source_id，再输出规定JSON。若没有正式证据来源，仍可提出研究问题和待验证建议，但evidence_interpretations必须为空，并明确证据不足。"""


def make_variable_set(
    template: dict,
    key: str,
    label: str,
    x: float,
    y: float,
    values: list[dict],
) -> dict:
    node = copy.deepcopy(template)
    node["id"] = typed_id("node-variable", key)
    place(node, x, y)
    node["data"]["label"] = label
    node["data"]["inputs"] = values
    node["data"]["outputs"] = []
    node["data"]["nodeParam"]["method"] = "set"
    node["data"]["nodeParam"].pop("remark", None)
    node["data"]["nodeParam"].pop("remarkVisible", None)
    return node


def make_variable_get(
    template: dict,
    key: str,
    label: str,
    x: float,
    y: float,
    variable_ports: list[tuple[str, str]],
) -> dict:
    node = copy.deepcopy(template)
    node["id"] = typed_id("node-variable", key)
    place(node, x, y)
    node["data"]["label"] = label
    node["data"]["inputs"] = []
    node["data"]["outputs"] = []
    for name, ref_id in variable_ports:
        item = output_port(name, key, "string")
        item["required"] = True
        item["refId"] = ref_id
        node["data"]["outputs"].append(item)
    node["data"]["nodeParam"]["method"] = "get"
    node["data"]["nodeParam"].pop("remark", None)
    node["data"]["nodeParam"].pop("remarkVisible", None)
    return node


def build_workflow() -> dict:
    ag01 = yaml.safe_load(AG01_SOURCE.read_text(encoding="utf-8"))
    ag02 = yaml.safe_load(AG02_SOURCE.read_text(encoding="utf-8"))

    start = find_node(ag02, "开始")
    start["id"] = typed_id("node-start", "start")
    place(start, 0, 360, width=311, height=116)
    start["data"]["outputs"][0]["id"] = stable_uuid("port:start:out:AGENT_USER_INPUT")
    start["data"]["outputs"][1]["id"] = stable_uuid("port:start:out:request_json")
    start["data"]["outputs"][1]["required"] = False
    start["data"]["outputs"][1]["schema"]["default"] = "自建系统传入AgentRequest JSON；平台手动试运行时可留空"

    code_template = find_node(ag02, "N01_INPUT_BRIDGE")
    n01 = make_code_node(
        code_template,
        "n01_input_bridge",
        "N01_INPUT_BRIDGE",
        440,
        360,
        [
            ref_input("request_json", "n01_input_bridge", start, "request_json"),
            ref_input("AGENT_USER_INPUT", "n01_input_bridge", start, "AGENT_USER_INPUT"),
        ],
        [("effective_request_json", "string"), ("input_source", "string")],
        INPUT_BRIDGE_CODE,
    )

    variable_set_template = find_node(ag02, "V00_INIT_RUNTIME")
    init_values = [
        literal_input("ag01_response_json", "v00_init", "{}"),
        literal_input("ag01_summary_text", "v00_init", "AG01工作流初始化"),
        literal_input("ag01_status", "v00_init", "failed"),
    ]
    v00 = make_variable_set(
        variable_set_template,
        "v00_init",
        "V00_INIT_RUNTIME",
        880,
        360,
        init_values,
    )

    n02 = make_code_node(
        code_template,
        "n02_parse_validate_prepare",
        "N02_PARSE_VALIDATE_AND_PREPARE",
        1320,
        360,
        [ref_input("request_json", "n02_parse_validate_prepare", n01, "effective_request_json")],
        [
            ("route", "string"),
            ("normalized_request_json", "string"),
            ("research_context_json", "string"),
            ("uploaded_sources_json", "string"),
            ("errors_json", "string"),
            ("questions_json", "string"),
            ("request_id", "string"),
            ("trace_id", "string"),
            ("project_id", "string"),
            ("base_project_version", "integer"),
        ],
        PARSE_VALIDATE_CODE,
    )

    branch_template = find_node(ag02, "B01_REQUEST_ROUTE")
    b01 = copy.deepcopy(branch_template)
    b01["id"] = typed_id("if-else", "b01_request_route")
    place(b01, 1760, 360, height=168)
    b01["data"]["label"] = "B01_REQUEST_ROUTE"
    route_input = ref_input("input", "b01_request_route", n02, "route")
    ready_input = literal_input("input1", "b01_request_route", "ready")
    b01["data"]["inputs"] = [route_input, ready_input]
    ready_handle = typed_id("branch_one_of", "b01_ready")
    error_handle = typed_id("branch_one_of", "b01_error")
    b01["data"]["nodeParam"]["cases"] = [
        {
            "level": 1,
            "logicalOperator": "and",
            "id": ready_handle,
            "conditions": [
                {
                    "leftVarIndex": route_input["id"],
                    "rightVarIndex": ready_input["id"],
                    "compareOperatorErrMsg": "",
                    "id": "",
                    "compareOperator": "eq",
                }
            ],
        },
        {
            "level": 999,
            "logicalOperator": "and",
            "id": error_handle,
            "conditions": [],
        },
    ]

    n03 = make_code_node(
        code_template,
        "n03_build_queries",
        "N03_BUILD_KB_QUERIES",
        2200,
        120,
        [ref_input("research_context_json", "n03_build_queries", n02, "research_context_json")],
        [("kb01_query", "string"), ("kb03_query", "string")],
        BUILD_QUERIES_CODE,
    )

    kb01_template = find_node(ag01, "N41B_RETRIEVE_KB01_LITERATURE")
    kb01 = copy.deepcopy(kb01_template)
    kb01["id"] = typed_id("knowledge-base", "n04_kb01_retrieve")
    place(kb01, 2640, 120, width=320, height=166)
    kb01["data"]["label"] = "N04_RETRIEVE_KB01_AUTHORITY"
    kb01["data"]["inputs"] = [
        ref_input("query", "n04_kb01_retrieve", n03, "kb01_query")
    ]
    kb01["data"]["outputs"][0]["id"] = stable_uuid("port:n04_kb01_retrieve:out:results")
    kb01["data"]["nodeParam"]["topN"] = 5
    kb01["data"]["nodeParam"]["score"] = 0.03
    kb01_normal = typed_id("normal_one_of", "n04_normal")
    kb01_fail = typed_id("fail_one_of", "n04_fail")
    kb01["data"]["nodeParam"]["handlingEdge"] = kb01_normal
    kb01["data"]["nodeParam"]["exceptionHandlingEdge"] = kb01_fail
    kb01["retryConfig"] = {
        "shouldRetry": True,
        "maxRetries": 1,
        "customOutput": '{"results":[]}',
        "timeout": 20,
    }

    kb03_template = find_node(ag01, "N41D_RETRIEVE_KB03_PAPERS")
    kb03 = copy.deepcopy(kb03_template)
    kb03["id"] = typed_id("knowledge-base", "n05_kb03_retrieve")
    place(kb03, 3080, 120, width=320, height=166)
    kb03["data"]["label"] = "N05_RETRIEVE_KB03_PAPERS"
    kb03["data"]["inputs"] = [
        ref_input("query", "n05_kb03_retrieve", n03, "kb03_query")
    ]
    kb03["data"]["outputs"][0]["id"] = stable_uuid("port:n05_kb03_retrieve:out:results")
    kb03["data"]["nodeParam"]["topN"] = 5
    kb03["data"]["nodeParam"]["score"] = 0.03
    kb03_normal = typed_id("normal_one_of", "n05_normal")
    kb03_fail = typed_id("fail_one_of", "n05_fail")
    kb03["data"]["nodeParam"]["handlingEdge"] = kb03_normal
    kb03["data"]["nodeParam"]["exceptionHandlingEdge"] = kb03_fail
    kb03["retryConfig"] = {
        "shouldRetry": True,
        "maxRetries": 1,
        "customOutput": '{"results":[]}',
        "timeout": 20,
    }

    n06 = make_code_node(
        code_template,
        "n06_build_source_bundle",
        "N06_BUILD_SOURCE_BUNDLE",
        3520,
        120,
        [
            ref_input("uploaded_sources_json", "n06_build_source_bundle", n02, "uploaded_sources_json"),
            ref_input("kb01_results", "n06_build_source_bundle", kb01, "results", "array-object"),
            ref_input("kb03_results", "n06_build_source_bundle", kb03, "results", "array-object"),
            ref_input("research_context_json", "n06_build_source_bundle", n02, "research_context_json"),
        ],
        [
            ("source_bundle_json", "string"),
            ("evidence_source_count", "integer"),
            ("authority_context_count", "integer"),
            ("unverified_lead_count", "integer"),
            ("bundle_warnings_json", "string"),
        ],
        BUILD_SOURCE_BUNDLE_CODE,
    )

    llm_template = find_node(ag02, "N06A_GENERATE_DESIGN")
    n07 = copy.deepcopy(llm_template)
    n07["id"] = typed_id("spark-llm", "n07_generate_insight")
    place(n07, 3960, 120, width=330, height=166)
    n07["data"]["label"] = "N07_GENERATE_RESEARCH_INSIGHT"
    n07["data"]["inputs"] = [
        ref_input("research_context_json", "n07_generate_insight", n02, "research_context_json"),
        ref_input("source_bundle_json", "n07_generate_insight", n06, "source_bundle_json"),
    ]
    # 星辰大模型节点的运行时协议固定产出 output；不要重命名该端口。
    # 下游代码节点可以使用业务化的输入名，但引用必须保持为 output。
    n07["data"]["outputs"] = [output_port("output", "n07_generate_insight")]
    parameter = n07["data"]["nodeParam"]
    parameter["systemTemplate"] = LLM_SYSTEM_PROMPT
    parameter["template"] = LLM_USER_PROMPT
    parameter["temperature"] = 0.15
    parameter["topK"] = 4
    parameter["maxTokens"] = 4096
    parameter["enableChatHistoryV2"] = {"isEnabled": False, "rounds": 1}
    llm_normal = typed_id("normal_one_of", "n07_normal")
    llm_fail = typed_id("fail_one_of", "n07_fail")
    parameter["handlingEdge"] = llm_normal
    parameter["exceptionHandlingEdge"] = llm_fail
    n07["retryConfig"] = {
        "shouldRetry": True,
        "maxRetries": 1,
        "customOutput": '{"output":"{}"}',
        "timeout": 75,
    }

    n08 = make_code_node(
        code_template,
        "n08_gate_package",
        "N08_GATE_AND_PACKAGE",
        4400,
        120,
        [
            ref_input("normalized_request_json", "n08_gate_package", n02, "normalized_request_json"),
            ref_input("research_context_json", "n08_gate_package", n02, "research_context_json"),
            ref_input("source_bundle_json", "n08_gate_package", n06, "source_bundle_json"),
            ref_input("insight_draft_json", "n08_gate_package", n07, "output"),
            ref_input("bundle_warnings_json", "n08_gate_package", n06, "bundle_warnings_json"),
        ],
        [("response_json", "string"), ("summary_text", "string"), ("status", "string")],
        GATE_AND_PACKAGE_CODE,
    )

    v01_inputs = [
        ref_input("ag01_response_json", "v01_store_success", n08, "response_json"),
        ref_input("ag01_summary_text", "v01_store_success", n08, "summary_text"),
        ref_input("ag01_status", "v01_store_success", n08, "status"),
    ]
    v01 = make_variable_set(
        variable_set_template,
        "v01_store_success",
        "V01_STORE_SUCCESS",
        4840,
        120,
        v01_inputs,
    )

    n90 = make_code_node(
        code_template,
        "n90_package_request_error",
        "N90_PACKAGE_REQUEST_ERROR",
        2200,
        700,
        [
            ref_input("route", "n90_package_request_error", n02, "route"),
            ref_input("errors_json", "n90_package_request_error", n02, "errors_json"),
            ref_input("questions_json", "n90_package_request_error", n02, "questions_json"),
            ref_input("request_id", "n90_package_request_error", n02, "request_id"),
            ref_input("trace_id", "n90_package_request_error", n02, "trace_id"),
            ref_input("project_id", "n90_package_request_error", n02, "project_id"),
            ref_input("base_project_version", "n90_package_request_error", n02, "base_project_version", "integer"),
        ],
        [("response_json", "string"), ("summary_text", "string"), ("status", "string")],
        PACKAGE_REQUEST_ERROR_CODE,
    )

    v02_inputs = [
        ref_input("ag01_response_json", "v02_store_error", n90, "response_json"),
        ref_input("ag01_summary_text", "v02_store_error", n90, "summary_text"),
        ref_input("ag01_status", "v02_store_error", n90, "status"),
    ]
    v02 = make_variable_set(
        variable_set_template,
        "v02_store_error",
        "V02_STORE_ERROR",
        2640,
        700,
        v02_inputs,
    )

    variable_get_template = find_node(ag02, "V06_GET_FINAL_RESPONSE")
    v03 = make_variable_get(
        variable_get_template,
        "v03_get_final",
        "V03_GET_FINAL_RESPONSE",
        5280,
        360,
        [(item["name"], item["id"]) for item in init_values],
    )

    end = find_node(ag02, "结束")
    end["id"] = typed_id("node-end", "end")
    place(end, 5720, 360, width=335, height=116)
    end["data"]["inputs"] = [
        ref_input("response_json", "end", v03, "ag01_response_json"),
        ref_input("summary_text", "end", v03, "ag01_summary_text"),
        ref_input("status", "end", v03, "ag01_status"),
    ]
    end["data"]["nodeParam"] = {
        # outputMode=0 表示返回工作流生成的参数。填入 JSON 模板会被
        # 流式协议按帧校验，尾帧可能只剩 '}'，从而导致协议校验失败。
        "template": "",
        "streamOutput": True,
        "templateErrMsg": "",
        "outputMode": 0,
    }

    nodes = [
        start, end, n01, v00, n02, b01, n03, kb01, kb03, n06, n07,
        n08, v01, n90, v02, v03,
    ]
    edges = [
        make_edge(start, n01),
        make_edge(n01, v00),
        make_edge(v00, n02),
        make_edge(n02, b01),
        make_edge(b01, n03, handle=ready_handle, key="b01-ready"),
        make_edge(b01, n90, handle=error_handle, key="b01-error"),
        make_edge(n03, kb01),
        make_edge(kb01, kb03, handle=kb01_normal, key="kb01-normal"),
        make_edge(kb01, kb03, handle=kb01_fail, key="kb01-fail"),
        make_edge(kb03, n06, handle=kb03_normal, key="kb03-normal"),
        make_edge(kb03, n06, handle=kb03_fail, key="kb03-fail"),
        make_edge(n06, n07),
        make_edge(n07, n08, handle=llm_normal, key="llm-normal"),
        make_edge(n07, n08, handle=llm_fail, key="llm-fail"),
        make_edge(n08, v01),
        make_edge(v01, v03),
        make_edge(n90, v02),
        make_edge(v02, v03),
        make_edge(v03, end),
    ]

    flow_meta = copy.deepcopy(ag02["flowMeta"])
    flow_meta.update({
        "name": WORKFLOW_NAME,
        "description": (
            "面向科研选题与立项阶段，以用户上传文献、KB03论文线索和KB01权威背景为边界，"
            "生成可追溯证据表、方法比较、研究现状、研究问题和待验证候选创新。"
        ),
        "dslVersion": "v1",
    })
    return {"flowMeta": flow_meta, "flowData": {"nodes": nodes, "edges": edges}}


def main() -> int:
    document = build_workflow()
    OUTPUT.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
