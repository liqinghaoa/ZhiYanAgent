"""Fixed, high-quality AG01--AG04 demonstration inputs with no implicit project writes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from app.schemas.agent import AgentRequest
from app.schemas.enums import ProjectStage, TaskType
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext


AG01_GOLDEN_SOURCE_TITLE = (
    "SE-Swin: An improved Swin-Transformer network of self-ensemble feature "
    "extraction framework for image retrieval"
)
AG01_GOLDEN_SOURCE_DOI = "10.1049/ipr2.12929"
AG01_GOLDEN_SOURCE_URL = "https://doi.org/10.1049/ipr2.12929"
AG01_GOLDEN_SOURCE_REFERENCE = (
    f"《{AG01_GOLDEN_SOURCE_TITLE}》；DOI: {AG01_GOLDEN_SOURCE_DOI}；"
    f"公开落地页: {AG01_GOLDEN_SOURCE_URL}"
)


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


DEMO_AGENT_SPECS: dict[str, DemoAgentSpec] = {
    "ag01": DemoAgentSpec(
        key="ag01",
        agent_id="AG01_ResearchInsight",
        task_type=TaskType.RESEARCH_INSIGHT,
        flow_setting_name="ag01_flow_id",
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        title="AG01 研究洞察",
        input_summary="单篇可核查文献的受控 research_gap 快速模板。",
        output_summary="单篇证据、方法与数据集、结果边界和研究空白；该快速模板不生成候选创新点。",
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
        bot_id="AG02_ExperimentDesign_DEV_v0.1",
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
        bot_id="AG03_ResultValidation_DEV_v0.1",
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
        bot_id="AG04_AcademicOutput",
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
        research_topic = "Image retrieval based on self-ensemble Vision Transformer 的方法与证据边界"
        background = (
            "仅验证单篇研究从候选来源、核验、EvidenceItem、Claim、Research Status 到 "
            f"Research Gap 的完整链路。已知待核验公开来源：{AG01_GOLDEN_SOURCE_REFERENCE}。"
            "不得将图像检索研究外推为自然图像分类领域结论。"
        )
        known_constraints = [
            "最多处理一个候选来源",
            f"仅核验已知公开来源 DOI: {AG01_GOLDEN_SOURCE_DOI}",
            "只使用可访问摘要或正文中的事实",
            "证据不足时必须返回partial_success，不得补充推断",
        ]
        pending_confirmations = []
    elif spec.key == "ag04":
        # This business context is the AG04 HTTP Gate's verified golden template.
        # Correlation fields above remain scoped to the active web project.
        research_topic = "脱敏图像分割演示学术成果整理"
        background = "仅用于验证已发布工作流的虚构脱敏演示上下文。"
    selected_object_refs, relevant_objects, payload, user_query = _template_parts(spec.key)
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
        context_snapshot={
            "project_id": project_context.project_id,
            "project_version": project_context.project_version,
            "project_stage": spec.project_stage.value,
            "research_topic": research_topic,
            "research_background_summary": background,
            "selected_object_refs": selected_object_refs,
            "relevant_objects": relevant_objects,
            "known_constraints": known_constraints,
            "pending_confirmations": pending_confirmations,
        },
        payload=payload,
        requested_output={
            "language": requested_language,
            "formats": ["structured_json", "summary_text"],
            "citation_required": True,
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
                "research_topic": "Image retrieval based on self-ensemble Vision Transformer 的方法与证据边界",
                "research_background": (
                    "仅验证单篇研究从候选来源、核验、EvidenceItem、Claim、Research Status 到 "
                    f"Research Gap 的完整链路。已知待核验公开来源：{AG01_GOLDEN_SOURCE_REFERENCE}。"
                    "不得将图像检索研究外推为自然图像分类领域结论。"
                ),
                "requested_tasks": ["research_gap"],
                "existing_ideas": [],
                "focus_questions": [
                    f"仅核验《{AG01_GOLDEN_SOURCE_TITLE}》（DOI: {AG01_GOLDEN_SOURCE_DOI}）："
                    "该研究实际报告了哪些方法、实验数据集和结果，以及当前证据不能支持哪些更广泛结论？",
                ],
                "research_constraints": [
                    "候选来源最多一个",
                    "研究问题最多一个",
                    "不得生成CandidateInnovation",
                    "不得形成领域整体研究现状结论",
                ],
                "knowledge_base_scope": [],
                "uploaded_document_refs": [],
            },
            f"请仅核验并分析已知公开来源《{AG01_GOLDEN_SOURCE_TITLE}》"
            f"（DOI: {AG01_GOLDEN_SOURCE_DOI}；公开落地页: {AG01_GOLDEN_SOURCE_URL}）。"
            "梳理其方法、实验数据集和已报告结果，并明确当前证据不能支持哪些结论；"
            "若该来源无法核验，返回partial_success，且不生成研究空白或候选创新。",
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
                "required_outputs": ["outline", "section_draft", "figure_captions", "citation_audit"],
            },
            "请基于用户已确认的虚构演示对象整理学术结果与讨论草稿结构。",
        )
    raise ValueError(f"Unsupported demo Agent key: {agent_key}")
