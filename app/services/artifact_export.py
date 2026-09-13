"""F2：把一次专业 Agent 运行的产物渲染为一份 Markdown 文档。

渲染规则集中在模块级的两个映射表与若干纯函数里（正文类 → 章节、附表类 → 附表），
后续扩展 Word/PDF 导出时复用同一份结构化遍历即可。引用 ID（evidence_ids、
source_object_ids、FILE-*）在正文中原样保留，这是"可追溯导出"的验收要求。

P029 契约约定（2026-09-13 固化）：`artifacts[*].content` 为自由文本正文，
`structured_data` 为结构化正文——两者任一非空即视为有正文；`content` 为空时
以 `structured_data` 的可读渲染兜底（`_render_content_block`），消费方不得
假定 content 恒非空（AG02 等工作流可能仅填充 structured_data）。
"""

from __future__ import annotations

from typing import Any

# 正文类 artifact：按出现顺序进入文档主体章节。
BODY_ARTIFACT_TYPES = {
    "paper_outline",
    "section_draft",
    "research_question_set",
    "candidate_innovation_set",
    "research_hypothesis_set",
    "conclusion_validation_report",
    "supplementary_experiment_plan",
    "statistical_analysis_plan",
    "implementation_checklist",
    "risk_register",
    "method_comparison",
    "research_status_summary",
    "evidence_chain",
}

# 附表类 artifact：集中放到文末附表区。
APPENDIX_ARTIFACT_TYPES = {
    "literature_evidence_table",
    "result_summary_table",
    "experiment_matrix",
    "citation_audit",
    "faithfulness_report",
    "statistical_test_report",
    "figure",
    "figure_caption",
    "table_caption",
}

_ARTIFACT_TYPE_LABELS = {
    "paper_outline": "论文结构建议",
    "section_draft": "章节草稿",
    "research_question_set": "研究问题",
    "candidate_innovation_set": "候选创新点",
    "research_hypothesis_set": "研究假设",
    "conclusion_validation_report": "结论验证报告",
    "supplementary_experiment_plan": "补充实验计划",
    "statistical_analysis_plan": "统计分析计划",
    "implementation_checklist": "实施清单",
    "risk_register": "风险登记",
    "method_comparison": "方法比较",
    "research_status_summary": "研究现状",
    "evidence_chain": "证据链",
    "literature_evidence_table": "文献证据表",
    "result_summary_table": "结果汇总表",
    "experiment_matrix": "实验矩阵",
    "citation_audit": "引用审计",
    "faithfulness_report": "忠实度报告",
    "statistical_test_report": "统计检验报告",
    "figure": "图",
    "figure_caption": "图注",
    "table_caption": "表注",
}


def render_run_markdown(payload: dict[str, Any], *, run_id: str) -> str:
    """Render one specialist run payload (display_result) as a Markdown document."""
    agent_title = str(payload.get("agent_title") or payload.get("agent_key") or "专业 Agent")
    summary = str(payload.get("summary_text") or "").strip()
    artifacts = [item for item in (payload.get("artifacts") or []) if isinstance(item, dict)]
    evidence = [item for item in (payload.get("evidence") or []) if isinstance(item, dict)]

    lines: list[str] = [f"# {agent_title} 产物", ""]
    lines.append(f"- 运行 ID：`{run_id}`")
    lines.append(f"- 状态：`{payload.get('response_status') or payload.get('call_state') or '-'}`")
    lines.append("")
    if summary:
        lines.extend(["## 摘要", "", summary, ""])

    body_items = [item for item in artifacts if str(item.get("artifact_type")) in BODY_ARTIFACT_TYPES]
    appendix_items = [item for item in artifacts if str(item.get("artifact_type")) in APPENDIX_ARTIFACT_TYPES]
    other_items = [
        item
        for item in artifacts
        if str(item.get("artifact_type")) not in BODY_ARTIFACT_TYPES
        and str(item.get("artifact_type")) not in APPENDIX_ARTIFACT_TYPES
    ]

    if body_items:
        lines.append("## 正文")
        lines.append("")
        for item in body_items:
            lines.extend(_render_artifact(item, level=3))
    if appendix_items:
        lines.append("## 附表")
        lines.append("")
        for item in appendix_items:
            lines.extend(_render_artifact(item, level=3))
    if other_items:
        lines.append("## 其他产物")
        lines.append("")
        for item in other_items:
            lines.extend(_render_artifact(item, level=3))
    if evidence:
        lines.extend(_render_evidence_table(evidence))
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("由智研工坊（ZhiYanAgent）生成；引用 ID 与来源标识原样保留，供追溯核对。")
    lines.append("")
    return "\n".join(lines)


def _render_artifact(artifact: dict[str, Any], *, level: int) -> list[str]:
    """Render one artifact as a section; the mapping stays data-driven for new types."""
    heading = "#" * max(2, level)
    artifact_type = str(artifact.get("artifact_type") or "")
    label = _ARTIFACT_TYPE_LABELS.get(artifact_type, artifact_type or "产物")
    title = str(artifact.get("title") or "").strip()
    heading_text = f"{label}：{title}" if title else label
    lines = [f"{heading} {heading_text}", ""]
    evidence_ids = artifact.get("evidence_ids") or []
    if evidence_ids:
        rendered_ids = "、".join(f"`{item}`" for item in evidence_ids)
        lines.extend([f"引用证据：{rendered_ids}", ""])
    lines.append(_render_content_block(artifact))
    lines.append("")
    return lines


def _render_content_block(artifact: dict[str, Any]) -> str:
    """Prefer the free-text content; fall back to a structured rendering of structured_data."""
    content = artifact.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    structured = artifact.get("structured_data")
    if isinstance(structured, dict) and structured:
        return _render_structured(structured).strip()
    summary = str(artifact.get("summary") or "").strip()
    return summary or "（该产物未携带正文内容）"


def _render_structured(data: Any, *, depth: int = 0) -> str:
    """Generic, readable rendering of structured_data values (dict/list/scalar)."""
    if depth > 4:
        return str(data)
    indent = "  " * depth
    if isinstance(data, dict):
        lines: list[str] = []
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{indent}- **{key}**：")
                lines.append(_render_structured(value, depth=depth + 1))
            else:
                lines.append(f"{indent}- **{key}**：{value}")
        return "\n".join(lines)
    if isinstance(data, list):
        lines = []
        for item in data:
            if isinstance(item, (dict, list)):
                nested = _render_structured(item, depth=depth + 1).lstrip()
                lines.append(f"{indent}- {nested}")
            else:
                lines.append(f"{indent}- {item}")
        return "\n".join(lines)
    return f"{indent}{data}"


def _render_evidence_table(evidence: list[dict[str, Any]]) -> list[str]:
    """Render the run's evidence list as a traceable appendix table (FILE-* + page kept)."""
    lines = ["## 证据清单", "", "| 证据 ID | 来源 | 页码 | 标题 | 摘要 |", "| --- | --- | --- | --- | --- |"]
    for item in evidence:
        evidence_id = str(item.get("evidence_id") or "-")
        source = str(item.get("source_id") or item.get("file_id") or "-")
        page = str(item.get("page") or "-")
        title = str(item.get("title") or "").replace("|", "\\|")
        text = str(item.get("evidence_summary") or item.get("summary") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{evidence_id}` | `{source}` | {page} | {title} | {text} |")
    lines.append("")
    return lines
