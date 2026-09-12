"""Fixed, high-quality AG01--AG04 demonstration inputs with no implicit project writes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
from uuid import uuid4

from app.schemas.agent import AgentRequest
from app.schemas.common import FileRef
from app.schemas.enums import ProjectStage, TaskType
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.persistence.repositories import FormalProjectObject
from app.services.request_preparation import bound_uploaded_file_context


AG01_GOLDEN_SOURCE_TITLE = (
    "A hybrid CNN-Transformer network integrating multiscale spatially "
    "detailed features for medical image segmentation"
)
AG01_GOLDEN_SOURCE_DOI = "10.1371/journal.pone.0345549"
AG01_GOLDEN_SOURCE_URL = (
    "https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0345549"
)
AG01_GOLDEN_SOURCE_REFERENCE = (
    f"《{AG01_GOLDEN_SOURCE_TITLE}》；DOI: {AG01_GOLDEN_SOURCE_DOI}；"
    f"开放全文: {AG01_GOLDEN_SOURCE_URL}"
)
AG01_GOLDEN_RESEARCH_TOPIC = "医学图像分割中的 CNN-Transformer 混合方法"
AG01_GOLDEN_RESEARCH_BACKGROUND = (
    "本次仅使用一份可公开读取、可核验的 PLOS ONE 全文来源："
    f"{AG01_GOLDEN_SOURCE_TITLE}，DOI: {AG01_GOLDEN_SOURCE_DOI}，"
    f"URL: {AG01_GOLDEN_SOURCE_URL}。"
)
AG01_GOLDEN_USER_QUERY = (
    f"请仅核验并分析开放全文《{AG01_GOLDEN_SOURCE_TITLE}》"
    f"（DOI: {AG01_GOLDEN_SOURCE_DOI}；公开全文：{AG01_GOLDEN_SOURCE_URL}）。"
    "在该单一来源可核验的范围内输出研究现状/证据、方法比较、研究空白和候选创新点。"
    "若文中明确将模型与命名基线比较，须分别呈现方法与基线，并仅报告该来源、该数据集与"
    "该设置下的比较事实。候选创新必须标记为待后续验证的建议；来源无法核验或证据不足时返回 "
    "partial_success，不得伪造 EvidenceItem、比较、研究空白或候选创新。"
)
AG01_GOLDEN_CONTEXT_SNAPSHOT = {
    "scope": "single_public_source_display_demo",
    "source_title": AG01_GOLDEN_SOURCE_TITLE,
    "source_doi": AG01_GOLDEN_SOURCE_DOI,
    "source_url": AG01_GOLDEN_SOURCE_URL,
}
AG01_GOLDEN_CALLER = {"agent_id": "AG00", "agent_version": "1.0.0"}

# The platform-verified AG03 golden fixture: 24 case-level Dice records
# (8 baseline, 8 complete method, 8 ablation).  These are fictional,
# deidentified demo values and are never presented as real experiments.
AG03_GOLDEN_RESULT_VALUES = {
    "EXP-0001": (0.72, 0.74, 0.71, 0.76, 0.73, 0.75, 0.70, 0.77),
    "EXP-0002": (0.79, 0.82, 0.78, 0.84, 0.80, 0.83, 0.78, 0.85),
    "EXP-0003": (0.76, 0.77, 0.75, 0.78, 0.76, 0.79, 0.74, 0.80),
}


@dataclass(frozen=True)
class DemoAgentSpec:
    """Internal configuration for one explicit fixed-demo Agent invocation."""

    key: str
    agent_id: str
    task_type: TaskType
    flow_setting_name: str
    project_stage: ProjectStage
    title: str
    input_summary: str
    output_summary: str
    bot_id: str


class DemoPrerequisiteError(ValueError):
    """Raised when a linked pipeline call lacks confirmed upstream objects."""

    def __init__(self, agent_key: str, missing_collections: tuple[str, ...]) -> None:
        self.agent_key = agent_key
        self.missing_collections = missing_collections
        super().__init__(f"{agent_key} requires confirmed objects: {', '.join(missing_collections)}")


class DirectAgentSourceRequiredError(ValueError):
    """Raised when AG04 is asked to write without a selected traceable source."""


class DirectAg03InputError(ValueError):
    """Raised when collected AG03 input cannot form a valid result request."""


DEMO_AGENT_SPECS: dict[str, DemoAgentSpec] = {
    "ag01": DemoAgentSpec(
        key="ag01",
        agent_id="AG01_ResearchInsight",
        task_type=TaskType.RESEARCH_INSIGHT,
        flow_setting_name="ag01_flow_id",
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        title="AG01 研究洞察",
        input_summary="单篇开放全文的受控证据、方法比较、研究空白与候选创新模板。",
        output_summary="可核验证据、来源内方法比较、受限研究空白与需后续验证的候选创新点。",
        bot_id="AG01_ResearchInsight_DEV",
    ),
    "ag02": DemoAgentSpec(
        key="ag02",
        agent_id="AG02_ExperimentDesign",
        task_type=TaskType.EXPERIMENT_DESIGN,
        flow_setting_name="ag02_flow_id",
        project_stage=ProjectStage.EXPERIMENT_DESIGN,
        title="AG02 实验设计",
        input_summary="已确认研究问题、脱敏数据条件、可用资源与复现约束。",
        output_summary="假设、实验方案、评价指标与统计计划。",
        bot_id="AG02_ExperimentDesign_DEV_v0.2",
    ),
    "ag03": DemoAgentSpec(
        key="ag03",
        agent_id="AG03_ResultValidation",
        task_type=TaskType.RESULT_VALIDATION,
        flow_setting_name="ag03_flow_id",
        project_stage=ProjectStage.RESULT_ANALYSIS,
        title="AG03 结果验证",
        input_summary="已确认假设、实验方案、评价指标与结构化演示结果。",
        output_summary="结果解读、对比/消融、统计判断与假设支持度。",
        bot_id="AG03_ResultValidation_DEV_v0.2",
    ),
    "ag04": DemoAgentSpec(
        key="ag04",
        agent_id="AG04_AcademicOutput",
        task_type=TaskType.ACADEMIC_OUTPUT,
        flow_setting_name="ag04_flow_id",
        project_stage=ProjectStage.ACADEMIC_OUTPUT,
        title="AG04 学术产出",
        input_summary="用户确认的研究洞察与已验证的演示结论。",
        output_summary="论文提纲、章节草稿、图表说明与引用核查。",
        bot_id="AG04_AcademicOutput_DEV_v0.2",
    ),
}


def get_demo_agent_spec(agent_key: str) -> DemoAgentSpec | None:
    """Return an explicitly supported demo Agent, never infer an Agent from user text."""
    return DEMO_AGENT_SPECS.get(agent_key)


def build_demo_agent_request(
    spec: DemoAgentSpec,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
    *,
    session_id: str,
    requested_language: str = "zh-CN",
) -> AgentRequest:
    """Build a request from one transparent fixed template without writing project knowledge.

    The demo's prerequisite objects are labelled as user-confirmed fixtures in the
    request only.  They do not create or mutate formal ProjectMemory objects.  Any
    MemoryUpdate returned by a real Agent still enters the established pending-update
    queue and requires a separate user confirmation before a formal write.
    """
    token = uuid4().hex[:12].upper()
    request_id = f"REQ-DEMO-{spec.key.upper()}-{token}"
    trace_id = f"TRC-DEMO-{spec.key.upper()}-{token}"
    research_topic = project_context.research_topic or "脱敏医学图像分割固定 Demo"
    background = project_context.research_background or "固定 Demo 仅展示可复现的 Agent 协作输出。"
    known_constraints = [
        "固定脱敏 Demo，不上传文件",
        "AI 产出必须由研究人员复核",
        *project_context.research_constraints,
    ]
    pending_confirmations = context_snapshot.pending_confirmations
    if spec.key == "ag01":
        # Preserve the Gate-proven business context. Root association fields stay
        # scoped to the active project for safe trace and staging behaviour.
        research_topic = AG01_GOLDEN_RESEARCH_TOPIC
        background = AG01_GOLDEN_RESEARCH_BACKGROUND
        known_constraints = [
            "最多处理一个候选来源",
            f"仅核验已知开放全文：{AG01_GOLDEN_SOURCE_URL}",
            "只使用该开放全文可核验的摘要或正文事实",
            "候选创新必须标记为agent_suggestion并说明证据边界",
            "证据不足时必须返回partial_success，不得补充推断或伪造证据",
        ]
        pending_confirmations = []
    elif spec.key == "ag04":
        # This business context is the AG04 HTTP Gate's verified golden template.
        # Correlation fields above remain scoped to the active web project.
        research_topic = "脱敏图像分割演示学术成果整理"
        background = "仅用于验证已发布工作流的虚构脱敏演示上下文。"
    selected_object_refs, relevant_objects, payload, user_query = _template_parts(spec.key)
    demo_context_snapshot = {
        "project_id": project_context.project_id,
        "project_version": project_context.project_version,
        "project_stage": spec.project_stage.value,
        "research_topic": research_topic,
        "research_background_summary": background,
        "selected_object_refs": selected_object_refs,
        "relevant_objects": relevant_objects,
        "known_constraints": known_constraints,
        "pending_confirmations": pending_confirmations,
    }
    requested_formats = ["structured_json", "summary_text"]
    caller = {"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"}
    if spec.key == "ag01":
        # Match the platform-proven business input exactly.  The request's root
        # project fields still provide correlation and pending-update staging.
        demo_context_snapshot = dict(AG01_GOLDEN_CONTEXT_SNAPSHOT)
        requested_formats = ["json"]
        caller = dict(AG01_GOLDEN_CALLER)
    return AgentRequest(
        schema_version="1.0.0",
        request_id=request_id,
        trace_id=trace_id,
        project_id=project_context.project_id,
        base_project_version=project_context.project_version,
        session_id=session_id,
        task_type=spec.task_type,
        user_query=user_query,
        input_files=[],
        context_snapshot=demo_context_snapshot,
        payload=payload,
        requested_output={
            "language": requested_language,
            "formats": requested_formats,
            "citation_required": True,
        },
        caller=caller,
        created_at=datetime.now(timezone.utc),
    )


def build_linked_demo_agent_request(
    spec: DemoAgentSpec,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
    formal_objects: list[FormalProjectObject],
    *,
    session_id: str,
    requested_language: str = "zh-CN",
) -> AgentRequest:
    """Build a stage-linked request from confirmed ProjectMemory objects.

    This path never promotes proposed/pending objects.  It reuses the validated
    Gate payload shape, replacing only the upstream references and relevant
    object snapshots with objects confirmed in the active project.
    """
    allowed_statuses = {"user_confirmed", "expert_confirmed", "validated", "partially_supported"}
    confirmed = [
        item
        for item in formal_objects
        if item.confirmation_status in allowed_statuses
        and item.object_status not in {"proposed", "rejected", "pending"}
    ]
    by_collection: dict[str, list[FormalProjectObject]] = {}
    for item in confirmed:
        by_collection.setdefault(item.object_collection, []).append(item)

    requirements = {
        "ag02": ("research_questions or candidate_innovations", ("research_questions", "candidate_innovations")),
        "ag03": ("hypotheses, experiment_plans, evaluation_metrics, and results", ("hypotheses", "experiment_plans", "evaluation_metrics", "results")),
        "ag04": (
            "research_questions, candidate_innovations, experiment_plans, conclusions, and results",
            ("research_questions", "candidate_innovations", "experiment_plans", "conclusions", "results"),
        ),
    }
    if spec.key not in requirements:
        raise DemoPrerequisiteError(spec.key, ())
    if spec.key == "ag02":
        if not (by_collection.get("research_questions") or by_collection.get("candidate_innovations")):
            raise DemoPrerequisiteError(spec.key, requirements[spec.key][1])
        # The fixed AG02 web Demo is intentionally scoped to one experiment
        # question. AG01 may produce several questions; sending all of them
        # makes this multi-stage workflow exceed the platform gateway budget.
        # Prefer the project's direct-comparison question when present, then
        # fall back to a stable object-id order for other Demo projects.
        research_questions = by_collection.get("research_questions", [])
        if len(research_questions) > 1:
            preferred = [item for item in research_questions if item.object_id == "RQ-01-03"]
            by_collection["research_questions"] = preferred[:1] or sorted(
                research_questions,
                key=lambda item: item.object_id,
            )[:1]
    else:
        missing = tuple(collection for collection in requirements[spec.key][1] if not by_collection.get(collection))
        if missing:
            raise DemoPrerequisiteError(spec.key, missing)

    if spec.key == "ag04":
        # When a confirmed Conclusion cites case-level results, exclude the
        # legacy aggregate result from this request without changing storage.
        referenced_result_ids = _referenced_result_ids(by_collection.get("conclusions", []))
        if referenced_result_ids:
            referenced = set(referenced_result_ids)
            by_collection["results"] = [
                item for item in by_collection.get("results", []) if item.object_id in referenced
            ]
        if not by_collection.get("results"):
            raise DemoPrerequisiteError(spec.key, ("results",))

    selected_refs, _relevant, payload, user_query = _template_parts(spec.key)
    selected_refs = dict(selected_refs)
    relevant_objects: dict[str, list[dict]] = {}
    for collection, items in by_collection.items():
        relevant_objects[collection] = [_project_object_snapshot(item) for item in items]

    id_fields = {
        "research_questions": "research_question_ids",
        "candidate_innovations": "innovation_ids",
        "hypotheses": "hypothesis_ids",
        "experiment_plans": "experiment_plan_ids",
        "evaluation_metrics": "metric_ids",
        "results": "result_ids",
    }
    for collection, field in id_fields.items():
        selected_refs[field] = [item.object_id for item in by_collection.get(collection, [])]

    if spec.key == "ag02":
        payload = dict(payload)
        payload["selected_research_question_ids"] = selected_refs["research_question_ids"]
        payload["selected_innovation_ids"] = selected_refs["innovation_ids"]
    elif spec.key == "ag03":
        payload = dict(payload)
        payload["hypothesis_ids"] = selected_refs["hypothesis_ids"]
        payload["experiment_plan_id"] = selected_refs["experiment_plan_ids"][0]
        payload["result_file_refs"] = []
        payload["structured_results"] = _ag03_result_payloads(
            by_collection["results"],
            by_collection["experiment_plans"],
            by_collection["evaluation_metrics"],
        )
        payload["metric_ids"] = [item.object_id for item in by_collection["evaluation_metrics"]]
    elif spec.key == "ag04":
        payload = dict(payload)
        payload["source_object_ids"] = [
            *selected_refs["research_question_ids"],
            *selected_refs["innovation_ids"],
            *selected_refs["experiment_plan_ids"],
            *[item.object_id for item in by_collection["conclusions"]],
            *selected_refs["result_ids"],
        ]

    token = uuid4().hex[:12].upper()
    return AgentRequest(
        schema_version="1.0.0",
        request_id=f"REQ-LINKED-{spec.key.upper()}-{token}",
        trace_id=f"TRC-LINKED-{spec.key.upper()}-{token}",
        project_id=project_context.project_id,
        base_project_version=project_context.project_version,
        session_id=session_id,
        task_type=spec.task_type,
        user_query=user_query,
        input_files=[],
        context_snapshot={
            "project_id": project_context.project_id,
            "project_version": project_context.project_version,
            "project_stage": spec.project_stage.value,
            "research_topic": project_context.research_topic,
            "research_background_summary": project_context.research_background,
            "selected_object_refs": selected_refs,
            "relevant_objects": relevant_objects,
            "known_constraints": project_context.research_constraints,
            "pending_confirmations": [],
        },
        payload=payload,
        requested_output={"language": requested_language, "formats": ["structured_json", "summary_text"], "citation_required": True},
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=datetime.now(timezone.utc),
    )


def build_project_linked_agent_request(
    spec: DemoAgentSpec,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
    formal_objects: list[FormalProjectObject],
    *,
    session_id: str,
    user_query: str,
    requested_language: str = "zh-CN",
) -> AgentRequest:
    """Build a normal user-requested AG02--AG04 run from confirmed project objects."""
    normalized_query = user_query.strip()
    if not normalized_query:
        raise ValueError("user_query must not be blank")
    request = build_linked_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        formal_objects,
        session_id=session_id,
        requested_language=requested_language,
    )
    return request.model_copy(update={"user_query": normalized_query})


def build_direct_agent_request(
    spec: DemoAgentSpec,
    *,
    user_query: str,
    session_id: str | None = None,
    project_context: ResearchProjectContext | None = None,
    selected_context: dict | None = None,
    attachments: list[dict] | None = None,
    prepared_inputs: dict | None = None,
    requested_language: str = "zh-CN",
) -> AgentRequest:
    """Build a specialist request from the current user message only.

    Unlike the linked-pipeline builder, this function deliberately does not
    require objects produced by another Agent.  A project profile and explicitly
    selected confirmed objects may enrich the request.  AG04 is the exception:
    it requires an explicit source object and never turns a writing instruction
    into a temporary confirmed conclusion.  Non-project chats use an ephemeral
    correlation project ID that is never persisted as memory.
    """
    normalized_query = user_query.strip()
    if not normalized_query:
        raise ValueError("user_query must not be blank")
    token = uuid4().hex[:12].upper()
    project_id = project_context.project_id if project_context is not None else f"PRJ-CHAT-{token}"
    project_version = project_context.project_version if project_context is not None else 1
    selected_context = dict(selected_context or {})
    prepared_inputs = dict(prepared_inputs or {})
    raw_relevant_objects = selected_context.get("relevant_objects")
    relevant_objects = (
        {
            str(collection): [dict(item) for item in items if isinstance(item, dict)]
            for collection, items in raw_relevant_objects.items()
            if isinstance(items, list)
        }
        if isinstance(raw_relevant_objects, dict) else {}
    )
    raw_selected_refs = selected_context.get("selected_object_refs")
    selected_refs = (
        {str(name): _string_list(values) for name, values in raw_selected_refs.items()}
        if isinstance(raw_selected_refs, dict) else {}
    )
    source_object_ids = _string_list(selected_context.get("source_object_ids"))
    evidence_ids = _string_list(selected_context.get("evidence_ids"))
    research_topic = (
        (project_context.research_topic if project_context is not None else None)
        or selected_context.get("research_topic")
        or prepared_inputs.get("research_topic")
        or "用户本次提供的研究任务"
    )
    background = (
        (project_context.research_background if project_context is not None else None)
        or selected_context.get("research_background_summary")
        or "仅基于本次用户输入与明确选择的上下文。"
    )
    base_payload: dict = {
        "user_input": normalized_query,
        "research_topic": research_topic,
        "research_background": background,
        "selected_object_refs": selected_refs,
        "requested_outputs": ["structured_json", "summary_text"],
    }
    if spec.key == "ag01":
        source_scope = str(prepared_inputs.get("source_scope") or "").strip()
        base_payload.update(
            {
                "requested_tasks": [
                    "literature_evidence",
                    "method_comparison",
                    "research_gap",
                    "candidate_innovations",
                ],
                "focus_questions": [normalized_query],
                "research_constraints": [
                    "仅陈述可核验证据，不伪造来源或结论",
                    "候选创新标注为待后续验证建议",
                    *([f"用户指定资料范围：{source_scope}"] if source_scope else []),
                ],
            }
        )
    elif spec.key == "ag02":
        extracted_question, extracted_conditions, required_outputs = _extract_ag02_direct_fields(normalized_query)
        selected_question_ids = _string_list(selected_refs.get("research_question_ids"))
        question_id = selected_question_ids[0] if selected_question_ids else f"RQ-CHAT-{token}"
        question_text = str(prepared_inputs.get("research_question") or extracted_question).strip()
        supplied_conditions = _string_list(prepared_inputs.get("dataset_conditions"))
        dataset_conditions = {"user_provided_conditions": supplied_conditions} if supplied_conditions else extracted_conditions
        if selected_question_ids:
            selected_refs["research_question_ids"] = selected_question_ids
        else:
            selected_refs["research_question_ids"] = [question_id]
            relevant_objects.setdefault("research_questions", []).append({
                "research_question_id": question_id,
                "question": question_text,
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "demo_only": False,
            })
        evaluation_metrics = _string_list(prepared_inputs.get("metrics"))
        resource_constraints = _string_list(prepared_inputs.get("resource_constraints"))
        baselines = _string_list(prepared_inputs.get("baselines"))
        base_payload.update(
            {
                "selected_research_question_ids": selected_refs["research_question_ids"],
                "selected_innovation_ids": [],
                "research_question": question_text,
                "dataset_conditions": dataset_conditions,
                "required_outputs": required_outputs,
                "existing_baselines": baselines or (["cnn_baseline"] if "基线" in normalized_query else []),
                "evaluation_metrics": evaluation_metrics,
                "available_resources": resource_constraints or (["single_gpu_demo_environment"] if "GPU" in normalized_query.upper() else []),
            }
        )
    elif spec.key == "ag03":
        ag03_payload, relevant_objects, selected_refs = _build_direct_ag03_parts(
            prepared_inputs=prepared_inputs,
            relevant_objects=relevant_objects,
            selected_refs=selected_refs,
            token=token,
        )
        base_payload.update(ag03_payload)
    elif spec.key == "ag04":
        source_object_ids = _prepare_ag04_direct_sources(
            relevant_objects,
            selected_refs,
            normalized_query,
            token,
        )
        base_payload.update(
            {
                # These values are the published AG04 request shape.  The
                # public task_type remains ``academic_output``; it is not a
                # valid value for the more specific material-type field.
                "source_object_ids": source_object_ids,
                "target_material_type": "results_and_discussion",
                "target_language": requested_language,
                "target_style": "academic_concise",
                "allowed_source_statuses": [
                    "user_confirmed",
                    "expert_confirmed",
                    "validated",
                    "partially_supported",
                ],
                "citation_style": "placeholder",
                "required_outputs": [
                    "outline",
                    "section_draft",
                    "figure_captions",
                    "citation_audit",
                    "faithfulness_report",
                ],
            }
        )
    uploaded_files: list[FileRef] = []
    if attachments:
        base_payload["attachments"] = []
        for item in attachments:
            if not isinstance(item, dict):
                continue
            file_id = str(item.get("file_id") or "").strip()
            if file_id:
                parsed = item.get("parsed")
                uploaded_files.append(
                    FileRef.model_validate(
                        {
                            "file_id": file_id,
                            "file_name": str(item.get("name") or "未命名文件")[:256],
                            "mime_type": str(item.get("mime_type") or "application/octet-stream")[:128],
                            "file_url": f"project-file:{file_id}",
                            "source_type": "project_upload",
                            "privacy_level": "internal",
                            "purpose": str(item.get("purpose") or "project_material")[:128],
                            "metadata": {"parse_status": item.get("parse_status")},
                        }
                    )
                )
                base_payload.setdefault("uploaded_file_context", []).append(
                    {
                        "file_id": file_id,
                        "name": str(item.get("name") or "未命名文件")[:256],
                        "mime_type": str(item.get("mime_type") or "application/octet-stream")[:128],
                        "parse_status": item.get("parse_status"),
                        "parsed": parsed if isinstance(parsed, dict) else {},
                    }
                )
                continue
            # Retain compatibility with old API callers during the migration.
            content = str(item.get("content") or "")
            if content:
                base_payload["attachments"].append(
                    {"name": str(item.get("name", "未命名附件"))[:256], "content": content[:30000]}
                )
        if not base_payload["attachments"]:
            base_payload.pop("attachments")
    if base_payload.get("uploaded_file_context"):
        # P006：与 AG01 准备路径（_safe_uploaded_file_context）共用同一预算裁剪，
        # 避免两处构造逻辑分叉——此处原先直接透传完整 parsed，会撑爆平台参数体积上限。
        base_payload["uploaded_file_context"] = bound_uploaded_file_context(
            base_payload["uploaded_file_context"]
        )
    if spec.key == "ag03" and uploaded_files:
        base_payload["result_file_refs"] = [item.file_id for item in uploaded_files]
    context_snapshot = {
        "scope": "direct_agent_chat",
        "project_id": project_id,
        "project_version": project_version,
        "project_stage": spec.project_stage.value,
        "research_topic": research_topic,
        "research_background_summary": background,
        "selected_object_refs": selected_refs,
        "relevant_objects": relevant_objects,
        "source_object_ids": source_object_ids,
        "evidence_ids": evidence_ids,
        "known_constraints": (
            project_context.research_constraints if project_context is not None else []
        ),
        "pending_confirmations": [],
    }
    return AgentRequest(
        schema_version="1.0.0",
        request_id=f"REQ-DIRECT-{spec.key.upper()}-{token}",
        trace_id=f"TRC-DIRECT-{spec.key.upper()}-{token}",
        project_id=project_id,
        base_project_version=project_version,
        session_id=session_id,
        task_type=spec.task_type,
        user_query=normalized_query,
        input_files=uploaded_files,
        context_snapshot=context_snapshot,
        payload=base_payload,
        requested_output={
            "language": requested_language,
            "formats": ["structured_json", "summary_text"],
            "citation_required": spec.key in {"ag01", "ag04"},
        },
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=datetime.now(timezone.utc),
    )


def _prepare_ag04_direct_sources(
    relevant_objects: dict,
    selected_refs: dict,
    user_query: str,
    token: str,
) -> list[str]:
    """Give AG04 only explicit selected traceable objects.

    Existing selected project objects retain their IDs and statuses, but are
    never expanded with invented content.  A writing instruction is intent, not
    a research conclusion, so callers must return a local missing-input prompt
    when no source object was selected.
    """
    primary_id_keys = {
        "research_questions": "research_question_id",
        "candidate_innovations": "innovation_id",
        "hypotheses": "hypothesis_id",
        "experiment_plans": "experiment_plan_id",
        "evaluation_metrics": "metric_id",
        "results": "result_id",
        "conclusions": "conclusion_id",
        "academic_materials": "academic_material_id",
        "evidence": "evidence_id",
    }
    source_ids: list[str] = []
    for collection, primary_key in primary_id_keys.items():
        objects = relevant_objects.get(collection)
        if not isinstance(objects, list):
            continue
        for item in objects:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get(primary_key) or item.get("object_id") or "").strip()
            if not source_id:
                continue
            # Context snapshots expose a generic object_id.  AG04's public
            # workflow registry requires collection-specific primary IDs.
            item[primary_key] = source_id
            if source_id not in source_ids:
                source_ids.append(source_id)

    if source_ids:
        return source_ids

    raise DirectAgentSourceRequiredError(
        "AG04 requires selected confirmed results, conclusions, academic materials, or evidence."
    )


def _extract_ag02_direct_fields(text: str) -> tuple[str, dict, list[str]]:
    """Copy explicit AG02 sections into the workflow's expected payload shape."""
    sections: dict[str, str] = {}
    matches = list(re.finditer(r"(?:^|\n)\s*(研究问题|数据条件|请输出)\s*[：:]", text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[match.end():end].strip()
    question = sections.get("研究问题") or text[:2000].strip()
    lines = [re.sub(r"^[\s\d.、*-]+", "", line).strip("；; ") for line in sections.get("数据条件", "").splitlines()]
    conditions = {"user_provided_conditions": [line for line in lines if line]}
    mapping = {
        "假设": "hypotheses", "实验组": "experiment_matrix", "基线组": "experiment_matrix",
        "消融组": "experiment_matrix", "实验矩阵": "experiment_matrix", "评价指标": "metrics",
        "统计分析计划": "statistical_plan", "统计计划": "statistical_plan", "复现实验注意事项": "implementation_checklist",
    }
    outputs: list[str] = []
    for line in sections.get("请输出", "").splitlines():
        clean = re.sub(r"^[\s\d.、*-]+", "", line)
        for label, value in mapping.items():
            if label in clean and value not in outputs:
                outputs.append(value)
    return question, conditions, outputs or [
        "hypotheses",
        "experiment_matrix",
        "metrics",
        "statistical_plan",
        "implementation_checklist",
    ]


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip()[:1000] for item in value if str(item).strip()][:30]


def _build_direct_ag03_parts(
    *,
    prepared_inputs: dict,
    relevant_objects: dict[str, list[dict]],
    selected_refs: dict[str, list[str]],
    token: str,
) -> tuple[dict, dict[str, list[dict]], dict[str, list[str]]]:
    """Map the chat task state to AG03's public request contract.

    The same function handles an explicitly selected ProjectMemory object and
    a result entered in the current chat.  User-entered rows become temporary
    request context only; they are not written to ProjectMemory and cannot be
    mistaken for AG02 output.  A hypothesis and an experiment plan are created
    in that temporary context only when the user selected *假设验证*.
    """
    analysis_mode = str(prepared_inputs.get("analysis_mode") or "").strip()
    if analysis_mode not in {"descriptive", "hypothesis_validation"}:
        raise DirectAg03InputError("AG03 requires analysis_mode.")

    hypotheses = _ag03_context_objects(relevant_objects, "hypotheses", "hypothesis_id")
    plans = _ag03_context_objects(relevant_objects, "experiment_plans", "experiment_plan_id")
    metrics = _ag03_context_objects(relevant_objects, "evaluation_metrics", "metric_id")
    selected_results = _ag03_result_rows(relevant_objects.get("results", []))
    entered_results = _ag03_result_rows(prepared_inputs.get("structured_results"))
    raw_results = entered_results or selected_results
    if not raw_results:
        raise DirectAg03InputError("AG03 requires structured_results.")

    metric_by_id = {str(item["metric_id"]): item for item in metrics if item.get("metric_id")}
    metric_by_name = {
        _ag03_metric_name(item).casefold(): str(item["metric_id"])
        for item in metrics
        if item.get("metric_id") and _ag03_metric_name(item)
    }
    metric_ids: list[str] = []
    temporary_metrics: list[dict] = []

    def add_metric(metric_id: str, name: str) -> str:
        normalized_id = metric_id.strip()
        normalized_name = name.strip() or normalized_id
        if not normalized_id:
            normalized_id = metric_by_name.get(normalized_name.casefold(), "")
        if not normalized_id:
            normalized_id = f"MET-CHAT-{token}-{len(temporary_metrics) + 1:03d}"
        if normalized_id not in metric_by_id:
            item = {
                "metric_id": normalized_id,
                "name": normalized_name,
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "temporary_request_context": True,
            }
            temporary_metrics.append(item)
            metric_by_id[normalized_id] = item
            metric_by_name.setdefault(normalized_name.casefold(), normalized_id)
        if normalized_id not in metric_ids:
            metric_ids.append(normalized_id)
        return normalized_id

    for name in _string_list(prepared_inputs.get("metrics")):
        add_metric("", name)

    normalized_results: list[dict] = []
    for index, row in enumerate(raw_results, start=1):
        normalized = dict(row)
        metric_name = str(normalized.get("metric_name") or "").strip()
        metric_id = str(normalized.get("metric_id") or "").strip()
        if metric_id and metric_id in metric_by_id and not metric_name:
            metric_name = _ag03_metric_name(metric_by_id[metric_id])
        if not metric_name and not metric_id:
            raise DirectAg03InputError("Each AG03 result requires metric_name or metric_id.")
        normalized["metric_id"] = add_metric(metric_id, metric_name)
        normalized["metric_name"] = metric_name or _ag03_metric_name(metric_by_id[normalized["metric_id"]])
        normalized.setdefault("result_id", f"RES-CHAT-{token}-{index:03d}")
        normalized_results.append(normalized)

    if temporary_metrics:
        metrics.extend(temporary_metrics)
    relevant_objects["evaluation_metrics"] = metrics
    relevant_objects["results"] = selected_results
    if entered_results:
        relevant_objects["user_provided_results"] = normalized_results

    selected_refs["metric_ids"] = metric_ids
    selected_refs["result_ids"] = [str(item["result_id"]) for item in normalized_results]

    plan_id = ""
    if plans:
        plan_id = str(plans[0]["experiment_plan_id"])
    plan_text = str(prepared_inputs.get("experiment_plan") or "").strip()
    if not plan_id and plan_text:
        plan_id = f"PLAN-CHAT-{token}"
        plans.append(
            {
                "experiment_plan_id": plan_id,
                "description": plan_text,
                "experiments": [
                    {"experiment_id": experiment_id}
                    for experiment_id in _ag03_experiment_ids(normalized_results)
                ],
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "temporary_request_context": True,
            }
        )
    if plans:
        relevant_objects["experiment_plans"] = plans
    selected_refs["experiment_plan_ids"] = [plan_id] if plan_id else []

    hypothesis_ids: list[str] = []
    if analysis_mode == "hypothesis_validation":
        hypothesis_ids = [str(item["hypothesis_id"]) for item in hypotheses]
        hypothesis_text = str(prepared_inputs.get("hypothesis") or "").strip()
        if not hypothesis_ids and hypothesis_text:
            hypothesis_id = f"HYP-CHAT-{token}"
            hypotheses.append(
                {
                    "hypothesis_id": hypothesis_id,
                    "statement": hypothesis_text,
                    "confirmation_status": "user_confirmed",
                    "content_nature": "user_input",
                    "temporary_request_context": True,
                }
            )
            hypothesis_ids.append(hypothesis_id)
        if not hypothesis_ids or not plan_id:
            raise DirectAg03InputError("Hypothesis validation requires a hypothesis and experiment plan.")
        relevant_objects["hypotheses"] = hypotheses
    selected_refs["hypothesis_ids"] = hypothesis_ids

    requested_analyses = ["descriptive_summary"]
    if analysis_mode == "hypothesis_validation":
        requested_analyses.append("hypothesis_validation")

    return (
        {
            "hypothesis_ids": hypothesis_ids,
            "experiment_plan_id": plan_id,
            "result_file_refs": [],
            "structured_results": normalized_results,
            "metric_ids": metric_ids,
            "requested_analyses": requested_analyses,
        },
        relevant_objects,
        selected_refs,
    )


def _ag03_context_objects(
    relevant_objects: dict[str, list[dict]], collection: str, id_field: str
) -> list[dict]:
    """Give generic selected-object snapshots AG03's collection-specific ID."""
    normalized: list[dict] = []
    for value in relevant_objects.get(collection, []):
        if not isinstance(value, dict):
            continue
        item = dict(value)
        object_id = str(item.get(id_field) or item.get("object_id") or "").strip()
        if not object_id:
            continue
        item[id_field] = object_id
        normalized.append(item)
    return normalized


def _ag03_result_rows(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        nested = item.get("structured_results")
        if isinstance(nested, list):
            rows.extend(_ag03_result_rows(nested))
            continue
        is_atomic = bool(item.get("experiment_id")) and "value" in item
        is_aggregate = bool(item.get("metric_name")) and "group_a_mean" in item and "group_b_mean" in item
        if not (is_atomic or is_aggregate):
            continue
        if is_atomic and not _is_finite_number(item.get("value")):
            continue
        if is_aggregate and (
            not _is_finite_number(item.get("group_a_mean"))
            or not _is_finite_number(item.get("group_b_mean"))
        ):
            continue
        rows.append(dict(item))
    return rows


def _is_finite_number(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _ag03_metric_name(item: dict) -> str:
    return str(item.get("metric_name") or item.get("name") or item.get("display_name") or "").strip()


def _ag03_experiment_ids(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(
        str(item.get("experiment_id") or "").strip()
        for item in rows
        if str(item.get("experiment_id") or "").strip()
    ))


def build_standalone_ag03_request(
    *,
    session_id: str,
    user_query: str,
    hypothesis: str | None,
    experiment_description: str | None,
    structured_results: list[dict],
    analysis_mode: str | None = None,
    project_id: str | None = None,
    base_project_version: int = 1,
    requested_language: str = "zh-CN",
    input_files: list[FileRef] | None = None,
    result_file_context: list[dict] | None = None,
) -> AgentRequest:
    """Build an AG03 request from this run's user-provided results only.

    A synthetic project association keeps the immutable public AgentRequest
    contract valid for a non-project run. It is never persisted. When the user
    explicitly selects a target project, its ID/version are used solely to
    enable the existing pending-update confirmation flow; no project objects
    are included in this request context.
    """
    spec = get_demo_agent_spec("ag03")
    if spec is None:  # Defensive: AG03 is a fixed local capability.
        raise ValueError("AG03 is unavailable")
    token = uuid4().hex[:12].upper()
    effective_project_id = project_id or f"PRJ-STANDALONE-AG03-{token}"
    normalized_query = user_query.strip()
    if not normalized_query:
        raise ValueError("user_query must not be blank")
    effective_analysis_mode = analysis_mode or (
        "hypothesis_validation" if hypothesis else "descriptive"
    )
    if effective_analysis_mode not in {"descriptive", "hypothesis_validation"}:
        raise ValueError("analysis_mode must be descriptive or hypothesis_validation")
    if effective_analysis_mode == "hypothesis_validation" and not hypothesis:
        raise ValueError("hypothesis is required for hypothesis_validation")
    uploaded_result_files = input_files or []
    uploaded_result_context = result_file_context or []
    metric_ids: dict[str, str] = {}
    projected_results: list[dict] = []
    for index, row in enumerate(structured_results, start=1):
        metric_name = str(row["metric_name"]).strip()
        metric_id = metric_ids.setdefault(metric_name, f"MET-STANDALONE-{len(metric_ids) + 1:03d}")
        projected_results.append(
            {
                "result_id": f"RES-STANDALONE-{token}-{index:03d}",
                "experiment_id": str(row["experiment_id"]).strip(),
                "metric_id": metric_id,
                "metric_name": metric_name,
                "value": row["value"],
                "case_id": row.get("case_id") or f"ROW-{index:03d}",
                "method_id": row.get("method_id") or "",
                "data_source": "user_provided_this_run",
                "demo_only": bool(row.get("demo_only", False)),
            }
        )
    metric_demo_only = {
        metric_id: all(row["demo_only"] for row in projected_results if row["metric_id"] == metric_id)
        for metric_id in metric_ids.values()
    }
    contains_demo_only = any(row["demo_only"] for row in projected_results)
    hypothesis_id = f"HYP-STANDALONE-{token}" if effective_analysis_mode == "hypothesis_validation" else None
    plan_id = f"PLAN-STANDALONE-{token}" if effective_analysis_mode == "hypothesis_validation" else None
    relevant_objects: dict[str, object] = {
        "user_provided_results": projected_results,
        "user_provided_experiment_description": experiment_description,
        "evaluation_metrics": [
            {
                "metric_id": metric_id,
                "name": metric_name,
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "demo_only": metric_demo_only[metric_id],
            }
            for metric_name, metric_id in metric_ids.items()
        ],
    }
    if hypothesis_id is not None:
        relevant_objects["user_provided_hypothesis"] = {
            "hypothesis_id": hypothesis_id,
            "statement": hypothesis,
        }
        relevant_objects["hypotheses"] = [
            {
                "hypothesis_id": hypothesis_id,
                "statement": hypothesis,
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "demo_only": False,
            }
        ]
        relevant_objects["experiment_plans"] = [
            {
                "experiment_plan_id": plan_id,
                "description": experiment_description or "用户本次提供的独立实验比较。",
                "experiments": [
                    {"experiment_id": row["experiment_id"]}
                    for row in projected_results
                ],
                "confirmation_status": "user_confirmed",
                "content_nature": "user_input",
                "demo_only": False,
            }
        ]
    return AgentRequest(
        schema_version="1.0.0",
        request_id=f"REQ-STANDALONE-AG03-{token}",
        trace_id=f"TRC-STANDALONE-AG03-{token}",
        project_id=effective_project_id,
        base_project_version=base_project_version,
        session_id=session_id,
        task_type=spec.task_type,
        user_query=normalized_query,
        input_files=uploaded_result_files,
        context_snapshot={
            "scope": "standalone_ag03_user_provided_results",
            "project_id": effective_project_id,
            "project_version": base_project_version,
            "project_stage": spec.project_stage.value,
            "research_topic": "用户提供的独立结果验证",
            "research_background_summary": experiment_description,
            "selected_object_refs": {
                "research_question_ids": [],
                "innovation_ids": [],
                "hypothesis_ids": [hypothesis_id] if hypothesis_id else [],
                "experiment_plan_ids": [plan_id] if plan_id else [],
                "metric_ids": list(metric_ids.values()),
                "result_ids": [row["result_id"] for row in projected_results],
            },
            "relevant_objects": relevant_objects,
            "result_file_context": uploaded_result_context,
            "known_constraints": [
                "仅基于用户本次提供的脱敏结构化结果分析",
                *(
                    ["输入结果含 demo_only=true，仅用于流程演示，不能形成模型效果或科研结论。"]
                    if contains_demo_only
                    else []
                ),
                "未提供的统计设计、样本量或比较条件不得补充推断",
                "证据不足时必须返回partial_success并说明边界",
                "未选择保存项目时不得生成或保留MemoryUpdate",
            ],
            "pending_confirmations": [],
        },
        payload={
            "hypothesis_ids": [hypothesis_id] if hypothesis_id else [],
            "experiment_plan_id": plan_id or "",
            "result_file_refs": [item.file_id for item in uploaded_result_files],
            "structured_results": projected_results,
            "metric_ids": list(metric_ids.values()),
            "requested_analyses": [
                "descriptive_summary",
                *(["hypothesis_validation"] if effective_analysis_mode == "hypothesis_validation" else []),
            ],
        },
        requested_output={
            "language": requested_language,
            "formats": ["structured_json", "summary_text"],
            "citation_required": False,
        },
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=datetime.now(timezone.utc),
    )


def _template_parts(agent_key: str) -> tuple[dict, dict, dict, str]:
    """Keep Gate-proven payload field names and the display templates in one place."""
    if agent_key == "ag01":
        return (
            {},
            {},
            {
                "research_topic": AG01_GOLDEN_RESEARCH_TOPIC,
                "research_background": AG01_GOLDEN_RESEARCH_BACKGROUND,
                "requested_tasks": [
                    "literature_evidence",
                    "method_comparison",
                    "research_gap",
                    "candidate_innovations",
                ],
                "existing_ideas": [],
                "focus_questions": [
                    "该来源报告了哪些医学图像分割任务、数据集、模型构成与结果？",
                    "该来源中的 CNN-Transformer 混合模型与文中明确点名的基线方法如何比较？",
                    "在该单一来源的证据边界内，哪些比较或证据覆盖仍不足？",
                    "基于这些受限证据，可提出哪些待后续验证的候选创新方向？",
                ],
                "research_constraints": [
                    "仅允许使用指定的单一公开来源作为文献事实依据。",
                    "来源、标题、URL 或摘要不能被核验时，不得构造 EvidenceItem。",
                    "仅陈述该来源明确报告的内容；不得形成领域级性能排名或确定性研究空白结论。",
                    "候选创新只能是待后续验证的建议，不得写成已确认创新。",
                    "任何 MemoryUpdate 必须保持 pending_user，禁止自动写入正式项目知识。",
                ],
                "knowledge_base_scope": [],
                "uploaded_document_refs": [],
            },
            AG01_GOLDEN_USER_QUERY,
        )
    if agent_key == "ag02":
        return (
            {
                "research_question_ids": ["RQ-DEMO-AG02-001"],
                "innovation_ids": [],
                "hypothesis_ids": [],
                "experiment_plan_ids": [],
                "result_ids": [],
            },
            {
                "research_questions": [
                    {
                        "research_question_id": "RQ-DEMO-AG02-001",
                        "question": "在脱敏腹部 MRI 肌肉分割中，注意力增强模块是否提高 Dice 并保持可复现性？",
                        "confirmation_status": "user_confirmed",
                        "content_nature": "user_confirmation",
                        "demo_only": True,
                    }
                ]
            },
            {
                "selected_research_question_ids": ["RQ-DEMO-AG02-001"],
                "selected_innovation_ids": [],
                "dataset_conditions": {
                    "sample_unit": "deidentified_abdominal_mri_image",
                    "data_status": "deidentified_demo_only",
                    "split_strategy": "patient_level_train_validation_test",
                },
                "existing_baselines": ["u_net_baseline", "attention_u_net_baseline"],
                "evaluation_metrics": ["Dice", "HD95"],
                "available_resources": ["single_gpu_demo_environment", "fixed_random_seed"],
                "research_constraints": ["仅使用脱敏演示数据", "关键比较需可复现", "报告效应量与置信区间"],
                "required_outputs": [
                    "hypotheses",
                    "experiment_matrix",
                    "metrics",
                    "statistical_plan",
                    "implementation_checklist",
                ],
            },
            "请为已确认的脱敏研究问题制定可复现实验设计，并明确假设、比较组、指标和统计计划。",
        )
    if agent_key == "ag03":
        return (
            {
                "research_question_ids": [],
                "innovation_ids": [],
                "hypothesis_ids": ["HYP-DEMO-AG03-001"],
                "experiment_plan_ids": ["PLAN-DEMO-AG03-001"],
                "result_ids": ["RES-DEMO-AG03-001"],
            },
            {
                "hypotheses": [
                    {"hypothesis_id": "HYP-DEMO-AG03-001", "statement": "注意力增强模块提高 Dice。", "confirmation_status": "user_confirmed", "content_nature": "user_confirmation", "demo_only": True}
                ],
                "experiment_plans": [
                    {"experiment_plan_id": "PLAN-DEMO-AG03-001", "confirmation_status": "user_confirmed", "content_nature": "user_confirmation", "demo_only": True}
                ],
                "evaluation_metrics": [
                    {"metric_id": "MET-DEMO-AG03-001", "name": "dice_score", "confirmation_status": "user_confirmed", "content_nature": "user_confirmation", "demo_only": True}
                ],
            },
            {
                "hypothesis_ids": ["HYP-DEMO-AG03-001"],
                "experiment_plan_id": "PLAN-DEMO-AG03-001",
                "result_file_refs": [],
                "structured_results": [
                    {"result_id": "RES-DEMO-AG03-001", "metric_name": "dice_score", "group_a_mean": 0.84, "group_b_mean": 0.81, "sample_size": 20, "paired_design": True}
                ],
                "metric_ids": ["MET-DEMO-AG03-001"],
                "requested_analyses": [
                    "descriptive_summary",
                    "model_comparison",
                    "ablation_interpretation",
                    "statistical_testing",
                    "hypothesis_validation",
                ],
            },
            "请对固定脱敏结构化结果进行对比、消融解释、统计判断，并说明结果对假设的支持边界。",
        )
    if agent_key == "ag04":
        return (
            {
                "research_question_ids": ["RQ-DEMO-AG04-001"],
                "innovation_ids": ["INN-DEMO-AG04-001"],
                "hypothesis_ids": [],
                "experiment_plan_ids": ["PLAN-DEMO-AG04-001"],
                "result_ids": [],
            },
            {
                "research_questions": [{"research_question_id": "RQ-DEMO-AG04-001", "confirmation_status": "user_confirmed", "demo_only": True}],
                "candidate_innovations": [{"innovation_id": "INN-DEMO-AG04-001", "confirmation_status": "user_confirmed", "demo_only": True}],
                "experiment_plans": [{"experiment_plan_id": "PLAN-DEMO-AG04-001", "confirmation_status": "user_confirmed", "demo_only": True}],
                "conclusions": [{"conclusion_id": "CON-DEMO-AG04-001", "confirmation_status": "user_confirmed", "demo_only": True}],
            },
            {
                "target_material_type": "results_and_discussion",
                "target_language": "zh-CN",
                "target_style": "academic_concise",
                "source_object_ids": ["RQ-DEMO-AG04-001", "INN-DEMO-AG04-001", "PLAN-DEMO-AG04-001", "CON-DEMO-AG04-001"],
                "allowed_source_statuses": ["user_confirmed", "expert_confirmed", "validated", "partially_supported"],
                "citation_style": "placeholder",
                "required_outputs": [
                    "outline",
                    "section_draft",
                    "figure_captions",
                    "citation_audit",
                    "faithfulness_report",
                ],
            },
            "请基于用户已确认的虚构演示对象整理学术结果与讨论草稿结构。",
        )
    raise ValueError(f"Unsupported demo Agent key: {agent_key}")


def _project_object_snapshot(item: FormalProjectObject) -> dict:
    """Copy a stored object and add only missing status metadata for source checks."""
    snapshot = dict(item.object_json)
    snapshot.setdefault("object_status", item.object_status)
    snapshot.setdefault("confirmation_status", item.confirmation_status)
    return snapshot


def _referenced_result_ids(conclusions: list[FormalProjectObject]) -> list[str]:
    """Collect explicit RES-* references from confirmed conclusion snapshots."""
    found: list[str] = []
    seen: set[str] = set()

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, str) and value.startswith("RES-") and value not in seen:
            seen.add(value)
            found.append(value)

    for conclusion in conclusions:
        visit(conclusion.object_json)
    return found


def _ag03_result_payloads(
    results: list[FormalProjectObject],
    experiment_plans: list[FormalProjectObject],
    evaluation_metrics: list[FormalProjectObject],
) -> list[dict]:
    """Project result objects into AG03's row contract without changing stored objects.

    The fixed demo stores one aggregate comparison for display.  AG03 validates
    structured rows using ``experiment_id``, ``metric_id`` and ``value``.  For
    explicitly marked demo fixtures, ``group_a_mean`` is exposed as the primary
    value and the comparison fields remain available for interpretation.
    Non-demo results are passed through unchanged so missing fields remain visible
    to the workflow rather than being silently invented.
    """
    experiment_id = None
    if experiment_plans:
        experiments = experiment_plans[0].object_json.get("experiments", [])
        if isinstance(experiments, list):
            preferred = next(
                (
                    item.get("experiment_id")
                    for item in experiments
                    if isinstance(item, dict) and item.get("experiment_type") == "official_comparison"
                ),
                None,
            )
            experiment_id = preferred or next(
                (item.get("experiment_id") for item in experiments if isinstance(item, dict)),
                None,
            )
    metric_id = evaluation_metrics[0].object_id if evaluation_metrics else None
    projected: list[dict] = []
    for item in results:
        value = dict(item.object_json)
        if value.get("demo_only") is True and value.get("result_id") == "RES-DEMO-AG03-001":
            # Expand the one legacy aggregate fixture into the platform-verified
            # 24-row case-level golden template.  This is a deterministic fixture
            # projection only; the stored aggregate object remains unchanged.
            for experiment_id, values in AG03_GOLDEN_RESULT_VALUES.items():
                for index, metric_value in enumerate(values, start=1):
                    projected.append(
                        {
                            "result_id": f"RES-DEMO-{experiment_id}-{index:02d}",
                            "experiment_id": experiment_id,
                            "metric_id": value.get("metric_id") or metric_id,
                            "value": metric_value,
                            "case_id": f"CASE-DEMO-{experiment_id}-{index:02d}",
                            "demo_only": True,
                            "data_status": "deidentified_demo_only",
                            "created_by": "user_structured_input",
                        }
                    )
            continue
        if value.get("demo_only") is True and value.get("value") is None and value.get("group_a_mean") is not None:
            value["experiment_id"] = value.get("experiment_id") or experiment_id
            value["metric_id"] = value.get("metric_id") or metric_id
            value["value"] = value["group_a_mean"]
            value["value_source"] = "group_a_mean"
        projected.append(value)
    return projected
