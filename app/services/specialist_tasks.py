"""Local readiness checks for the four specialist Agent chats.

The checks run before a provider request is created.  They keep a small,
user-visible task state in the Chat so that a follow-up message can supply the
next missing research parameter instead of triggering another blind call.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Mapping

from app.services.project_files import ProjectFileValidationError, map_result_rows


TASK_STATE_SCHEMA_VERSION = 1
_LABEL_PATTERN = re.compile(
    r"(?:^|\n)\s*(研究主题|研究范围|文献来源|检索范围|研究问题|数据条件|基线|评价指标|"
    r"资源约束|分析模式|实验方案|研究假设|结构化结果|结果数据|结果字段映射|字段映射|目标产物)\s*[：:]",
    re.MULTILINE,
)
_FIELD_BY_LABEL = {
    "研究主题": "research_topic",
    "研究范围": "research_scope",
    "文献来源": "source_scope",
    "检索范围": "source_scope",
    "研究问题": "research_question",
    "数据条件": "dataset_conditions",
    "基线": "baselines",
    "评价指标": "metrics",
    "资源约束": "resource_constraints",
    "分析模式": "analysis_mode",
    "实验方案": "experiment_plan",
    "研究假设": "hypothesis",
    "结构化结果": "structured_results",
    "结果数据": "structured_results",
    "结果字段映射": "result_mapping",
    "字段映射": "result_mapping",
    "目标产物": "target_material_type",
}
_GENERIC_RESEARCH_REQUEST = re.compile(r"^(?:请|帮我|请帮我)?(?:梳理|分析|调研|研究)(?:一下)?(?:这个|该)?研究方向[。！!？?]*$")


@dataclass(frozen=True)
class SpecialistTaskPreparation:
    """The local decision made before a specialist provider is invoked."""

    status: str
    task_state: dict[str, Any]
    summary_text: str
    questions: list[dict[str, str]]

    @property
    def is_ready(self) -> bool:
        return self.status == "ready"


def prepare_specialist_task(
    *,
    agent_key: str,
    user_message: str,
    previous_state: Mapping[str, Any] | None,
    project_context: Any | None,
    selected_context: Mapping[str, Any] | None,
    attachments: list[Mapping[str, Any]] | None,
) -> SpecialistTaskPreparation:
    """Merge explicitly supplied fields and return either readiness or questions.

    This does not infer scientific facts.  A project object only satisfies a
    prerequisite when the user selected it and the snapshot identifies its
    confirmed collection.  Attachment names are retained as temporary input
    hints; R3 will replace them with persistent ``FILE-*`` references.
    """
    if agent_key not in {"ag01", "ag02", "ag03", "ag04"}:
        raise ValueError("Unsupported specialist Agent.")
    message = user_message.strip()
    if not message:
        raise ValueError("user_message must not be blank")

    state = _normalize_state(previous_state, agent_key)
    fields = dict(state["fields"])
    fields.update(_extract_fields(message))

    selected_collections = _selected_collections(selected_context)
    fields["selected_collections"] = selected_collections
    attachment_names = [
        str(item.get("name") or "").strip()[:256]
        for item in (attachments or [])
        if isinstance(item, Mapping) and str(item.get("name") or "").strip()
    ]
    if attachment_names:
        fields["attachment_names"] = list(dict.fromkeys(attachment_names))[:10]
    if agent_key == "ag03" and not fields.get("structured_results"):
        _apply_ag03_attachment_mapping(fields, attachments or [])

    project_topic = _project_value(project_context, "research_topic")
    if project_topic and not fields.get("research_topic"):
        fields["research_topic"] = project_topic
    if agent_key == "ag01" and not fields.get("research_topic") and not _GENERIC_RESEARCH_REQUEST.match(message):
        fields["research_topic"] = message[:2000]
    if agent_key == "ag01" and not fields.get("source_scope") and _mentions_search_scope(message):
        fields["source_scope"] = "用户指定公开文献检索范围"
    if agent_key == "ag03" and not fields.get("analysis_mode"):
        fields["analysis_mode"] = _infer_analysis_mode(message)
    if agent_key == "ag04" and not fields.get("target_material_type"):
        fields["target_material_type"] = _infer_material_type(message)

    questions = _missing_questions(agent_key, fields)
    state.update(
        {
            "status": "ready" if not questions else "need_user_input",
            "fields": _safe_fields(fields),
            "pending_fields": [item["field"] for item in questions],
            "last_user_message": message[:4000],
        }
    )
    if questions:
        labels = "、".join(item["label"] for item in questions)
        return SpecialistTaskPreparation(
            status="need_user_input",
            task_state=state,
            summary_text=f"{_agent_title(agent_key)}还不能执行。请先补充：{labels}。补齐后我会基于同一任务继续准备请求。",
            questions=questions,
        )
    return SpecialistTaskPreparation(
        status="ready",
        task_state=state,
        summary_text=f"{_agent_title(agent_key)}的必要输入已齐全，正在准备执行。",
        questions=[],
    )


def _normalize_state(value: Mapping[str, Any] | None, agent_key: str) -> dict[str, Any]:
    fields = value.get("fields") if isinstance(value, Mapping) else None
    return {
        "schema_version": TASK_STATE_SCHEMA_VERSION,
        "agent_key": agent_key,
        "status": "draft",
        "fields": _safe_fields(fields if isinstance(fields, Mapping) else {}),
        "pending_fields": [],
    }


def _extract_fields(message: str) -> dict[str, Any]:
    sections: dict[str, str] = {}
    matches = list(_LABEL_PATTERN.finditer(message))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(message)
        sections[_FIELD_BY_LABEL[match.group(1)]] = message[match.end():end].strip()[:8000]
    fields: dict[str, Any] = {}
    for name, value in sections.items():
        if name in {"dataset_conditions", "baselines", "metrics", "resource_constraints"}:
            fields[name] = _split_items(value)
        elif name == "analysis_mode":
            fields[name] = _normalize_analysis_mode(value)
        elif name == "structured_results":
            parsed = _parse_structured_results(value)
            if parsed:
                fields[name] = parsed
        elif name == "result_mapping":
            parsed_mapping = _parse_result_mapping(value)
            if parsed_mapping:
                fields[name] = parsed_mapping
        elif value:
            fields[name] = value
    return fields


def _selected_collections(selected_context: Mapping[str, Any] | None) -> list[str]:
    relevant = selected_context.get("relevant_objects") if isinstance(selected_context, Mapping) else None
    if not isinstance(relevant, Mapping):
        return []
    return sorted(str(name) for name, objects in relevant.items() if isinstance(objects, list) and objects)


def _project_value(project_context: Any | None, name: str) -> str | None:
    value = getattr(project_context, name, None)
    if isinstance(value, str) and value.strip():
        return value.strip()[:4000]
    return None


def _missing_questions(agent_key: str, fields: Mapping[str, Any]) -> list[dict[str, str]]:
    selected = set(fields.get("selected_collections") or [])
    if agent_key == "ag01":
        required = [
            ("research_topic", "研究主题", "例如：医学图像分割中的轻量化 Transformer"),
            ("source_scope", "文献资料或检索范围", "例如：检索 2023—2026 年公开论文"),
        ]
        return _questions_for(required, fields, extra_present=bool(fields.get("attachment_names")))
    if agent_key == "ag02":
        required = [
            ("research_question", "研究问题或已确认创新点", "请写明需要验证的具体问题"),
            ("dataset_conditions", "数据条件", "例如：数据集、样本量、划分和脱敏要求"),
            ("baselines", "比较基线", "例如：UNet、nnU-Net、Swin-UNet"),
            ("metrics", "评价指标", "例如：Dice、HD95、推理时间"),
            ("resource_constraints", "资源约束", "例如：单张 24GB GPU、训练时长限制"),
        ]
        questions = _questions_for(required, fields)
        if {"research_questions", "candidate_innovations"} & selected:
            questions = [item for item in questions if item["field"] != "research_question"]
        return questions
    if agent_key == "ag03":
        required = [
            ("analysis_mode", "分析模式", "填写“描述性分析”或“假设验证”"),
            ("structured_results", "结构化实验结果", "上传 CSV/XLSX 后填写“结果字段映射：实验 ID=列名；指标=列名；数值=列名”，或提供 JSON 结果"),
            ("metrics", "评价指标或已确认指标对象", "例如：Dice、Accuracy、F1"),
        ]
        questions = _questions_for(required, fields)
        questions = _remove_selected_questions(questions, selected, {"evaluation_metrics": "metrics"})
        if fields.get("analysis_mode") == "hypothesis_validation":
            required = [
                ("hypothesis", "研究假设或已确认假设对象", "例如：改进方法的 Dice 高于基线"),
                ("experiment_plan", "实验方案或已确认方案对象", "说明分组、比较方式和统计设计"),
            ]
            questions.extend(_remove_selected_questions(_questions_for(required, fields), selected, {"hypotheses": "hypothesis", "experiment_plans": "experiment_plan"}))
        return questions
    required = [
        ("target_material_type", "目标产物", "例如：结果与讨论、论文提纲、图表说明"),
    ]
    questions = _questions_for(required, fields)
    source_collections = {"conclusions", "results", "academic_materials", "evidence"}
    if not selected & source_collections:
        questions.append(
            {
                "field": "source_objects",
                "label": "已确认的结果、结论或来源材料",
                "placeholder": "请在 ProjectMemory 选择已确认对象；R3 完成后也可选择已上传文件。",
            }
        )
    return questions


def _questions_for(required: list[tuple[str, str, str]], fields: Mapping[str, Any], *, extra_present: bool = False) -> list[dict[str, str]]:
    return [
        {"field": field, "label": label, "placeholder": placeholder}
        for field, label, placeholder in required
        if not fields.get(field) and not (field == "source_scope" and extra_present)
    ]


def _remove_selected_questions(questions: list[dict[str, str]], selected: set[str], collection_fields: Mapping[str, str]) -> list[dict[str, str]]:
    satisfied = {field for collection, field in collection_fields.items() if collection in selected}
    return [item for item in questions if item["field"] not in satisfied]


def _split_items(value: str) -> list[str]:
    return [item.strip()[:1000] for item in re.split(r"[\n,，;；、]+", value) if item.strip()][:30]


def _parse_structured_results(value: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed[:500] if isinstance(item, dict)]


def _parse_result_mapping(value: str) -> dict[str, str]:
    aliases = {
        "实验id": "experiment_id_column",
        "实验": "experiment_id_column",
        "experiment_id": "experiment_id_column",
        "experiment": "experiment_id_column",
        "指标": "metric_name_column",
        "metric_name": "metric_name_column",
        "metric": "metric_name_column",
        "数值": "value_column",
        "值": "value_column",
        "value": "value_column",
        "case": "case_id_column",
        "case_id": "case_id_column",
        "样本": "case_id_column",
        # P030：可选列别名——demo_only / method_id 可经手写映射进入结构化结果。
        # 注意键会先去空格再 casefold（"Demo Only"→"demoonly"），故保留无空格变体。
        "demo_only": "demo_only_column",
        "demoonly": "demo_only_column",
        "demo": "demo_only_column",
        "演示数据": "demo_only_column",
        "演示标记": "demo_only_column",
        "method_id": "method_id_column",
        "methodid": "method_id_column",
        "method": "method_id_column",
        "方法": "method_id_column",
        "工作表": "sheet_name",
        "sheet": "sheet_name",
    }
    mapping: dict[str, str] = {}
    for part in re.split(r"[\n,，;；]+", value):
        match = re.match(r"\s*([^=:：]+?)\s*[=:：]\s*(.+?)\s*$", part)
        if not match:
            continue
        key = re.sub(r"\s+", "", match.group(1)).casefold()
        target = aliases.get(key)
        column = match.group(2).strip()[:256]
        if target and column:
            mapping[target] = column
    return mapping


def _infer_result_mapping_from_columns(columns: Any) -> dict[str, str] | None:
    """P060：按同义词表从表头推断四列映射（与前端 P050 同表）；四列全命中才返回。"""
    if not isinstance(columns, list) or not columns:
        return None
    aliases = {
        "experiment_id_column": ("experiment_id", "exp_id", "experiment", "实验编号", "实验id", "实验"),
        "metric_name_column": ("metric_id", "metric_name", "metric", "指标"),
        "value_column": ("value", "数值", "score", "值"),
        "case_id_column": ("case_id", "sample", "样本", "病例"),
    }
    normalized = {str(column).strip().casefold(): str(column) for column in columns}
    mapping: dict[str, str] = {}
    for target, synonyms in aliases.items():
        hit = next((synonym for synonym in synonyms if synonym in normalized), None)
        if hit is None:
            return None
        mapping[target] = normalized[hit]
    return mapping


def _apply_ag03_attachment_mapping(fields: dict[str, Any], attachments: list[Mapping[str, Any]]) -> None:
    mapping = fields.get("result_mapping")
    if not isinstance(mapping, dict):
        # P060：映射段缺失时按表头同义词自动推断（四列全命中才采用）——前端确认链路失效也能自愈。
        for attachment in attachments:
            parsed = attachment.get("parsed") if isinstance(attachment, Mapping) else None
            tables = parsed.get("tables") if isinstance(parsed, dict) else None
            columns = tables[0].get("columns") if isinstance(tables, list) and tables and isinstance(tables[0], dict) else None
            if columns:
                inferred = _infer_result_mapping_from_columns(columns)
                if inferred:
                    fields["result_mapping"] = inferred
                    mapping = inferred
                    break
    if not isinstance(mapping, dict):
        return
    for attachment in attachments:
        parsed = attachment.get("parsed") if isinstance(attachment, Mapping) else None
        if not isinstance(parsed, dict):
            continue
        try:
            rows = map_result_rows(parsed, mapping, mapping.get("sheet_name"))
        except ProjectFileValidationError:
            continue
        fields["structured_results"] = rows
        if not fields.get("metrics"):
            fields["metrics"] = list(dict.fromkeys(str(row["metric_name"]) for row in rows))
        return


def _mentions_search_scope(message: str) -> bool:
    return bool(re.search(r"文献|检索|论文|近\s*\d+\s*年|pubmed|arxiv|知网", message, re.IGNORECASE))


def _normalize_analysis_mode(value: str) -> str | None:
    if re.search(r"描述|汇总|探索", value):
        return "descriptive"
    if re.search(r"假设|验证|检验", value):
        return "hypothesis_validation"
    return None


def _infer_analysis_mode(message: str) -> str | None:
    return _normalize_analysis_mode(message)


def _infer_material_type(message: str) -> str | None:
    if re.search(r"提纲|outline", message, re.IGNORECASE):
        return "paper_outline"
    if re.search(r"图表|图注|表注", message):
        return "figure_or_table_caption"
    if re.search(r"论文|结果|讨论|章节|撰写|起草", message):
        return "results_and_discussion"
    return None


def _safe_fields(value: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or key not in {
            "research_topic", "research_scope", "source_scope", "research_question", "dataset_conditions",
            "baselines", "metrics", "resource_constraints", "analysis_mode", "experiment_plan", "hypothesis",
            "structured_results", "result_mapping", "target_material_type", "selected_collections", "attachment_names",
        }:
            continue
        if isinstance(item, str):
            safe[key] = item[:8000]
        elif isinstance(item, list):
            safe[key] = item[:500]
    return safe


def _agent_title(agent_key: str) -> str:
    return {"ag01": "AG01 研究洞察", "ag02": "AG02 实验设计", "ag03": "AG03 结果验证", "ag04": "AG04 学术产出"}[agent_key]
