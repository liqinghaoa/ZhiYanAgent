"""Contract tests for local specialist readiness before any provider call."""

from app.services.specialist_tasks import prepare_specialist_task


def test_ag02_generic_request_collects_missing_fields() -> None:
    result = prepare_specialist_task(
        agent_key="ag02",
        user_message="请帮我设计实验。",
        previous_state=None,
        project_context=None,
        selected_context=None,
        attachments=None,
    )

    assert result.status == "need_user_input"
    assert {item["field"] for item in result.questions} == {
        "research_question", "dataset_conditions", "baselines", "metrics", "resource_constraints",
    }
    assert result.task_state["status"] == "need_user_input"


def test_ag02_merges_labeled_follow_up_fields() -> None:
    first = prepare_specialist_task(
        agent_key="ag02",
        user_message="研究问题：轻量化 Transformer 是否能提高小样本肝脏分割的 Dice？\n数据条件：100 例 CT，训练验证测试按 7:1:2 划分",
        previous_state=None,
        project_context=None,
        selected_context=None,
        attachments=None,
    )
    second = prepare_specialist_task(
        agent_key="ag02",
        user_message="基线：UNet、nnU-Net\n评价指标：Dice、HD95\n资源约束：单张 24GB GPU，训练不超过 12 小时",
        previous_state=first.task_state,
        project_context=None,
        selected_context=None,
        attachments=None,
    )

    assert second.status == "ready"
    assert second.task_state["fields"]["baselines"] == ["UNet", "nnU-Net"]
    assert second.task_state["fields"]["metrics"] == ["Dice", "HD95"]


def test_ag04_requires_selected_source_instead_of_promoting_instruction() -> None:
    missing_source = prepare_specialist_task(
        agent_key="ag04",
        user_message="请撰写论文结果部分。",
        previous_state=None,
        project_context=None,
        selected_context=None,
        attachments=None,
    )
    with_source = prepare_specialist_task(
        agent_key="ag04",
        user_message="请撰写论文结果部分。",
        previous_state=missing_source.task_state,
        project_context=None,
        selected_context={"relevant_objects": {"conclusions": [{"object_id": "CON-001"}]}},
        attachments=None,
    )

    assert missing_source.status == "need_user_input"
    assert any(item["field"] == "source_objects" for item in missing_source.questions)
    assert with_source.status == "ready"
    assert "conclusions" in with_source.task_state["fields"]["selected_collections"]


def test_ag03_descriptive_analysis_does_not_require_a_hypothesis() -> None:
    result = prepare_specialist_task(
        agent_key="ag03",
        user_message=(
            "分析模式：描述性分析\n"
            "评价指标：Dice\n"
            "结构化结果：[{\"experiment_id\":\"baseline\",\"metric_name\":\"Dice\",\"value\":0.72}]"
        ),
        previous_state=None,
        project_context=None,
        selected_context=None,
        attachments=None,
    )

    assert result.status == "ready"
    assert "hypothesis" not in result.task_state["pending_fields"]


def test_ag03_maps_uploaded_table_after_user_supplies_column_mapping() -> None:
    result = prepare_specialist_task(
        agent_key="ag03",
        user_message=(
            "分析模式：描述性分析\n"
            "结果字段映射：实验 ID=experiment；指标=metric；数值=value"
        ),
        previous_state=None,
        project_context=None,
        selected_context=None,
        attachments=[
            {
                "file_id": "FILE-TABLE-001",
                "name": "results.csv",
                "parsed": {
                    "kind": "table",
                    "tables": [
                        {
                            "sheet_name": "CSV",
                            "columns": ["experiment", "metric", "value"],
                            "rows": [{"experiment": "baseline", "metric": "Dice", "value": "0.81"}],
                        }
                    ],
                },
            }
        ],
    )

    assert result.status == "ready"
    assert result.task_state["fields"]["structured_results"] == [
        {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.81, "source_row": 1}
    ]
