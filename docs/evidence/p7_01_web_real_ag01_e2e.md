# P7-1：网页真实 AG01 端到端验收

## 范围
本轮通过真实浏览器完成一次网页新建项目、研究信息保存和 AG01 调用。使用独立 SQLite 数据库 `data/p7_01_web_e2e.db`，未调用 AG02—AG04。该数据库为 Git 忽略的专用测试产物；本轮使用新的演示会话/项目，并仅核验该新项目的关联记录。

## 脱敏结果
```json
{
  "event": "p7_01_web_real_ag01_e2e",
  "browser_e2e": true,
  "real_ag01_click_count": 1,
  "page_status": "failed",
  "workflow_output_pass": false,
  "ai_disclosure_visible": true,
  "trace_persisted": true,
  "trace_correlation_valid": true,
  "pending_updates_count": 0,
  "formal_object_count": 0,
  "project_version_before": 1,
  "project_version_after_profile_save": 2
}
```

页面真实调用返回了受控失败状态 `E102_SCHEMA_VALIDATION_FAILED`：AG01 工作流内部的研究问题计划未通过结构/质量校验，因此未进入证据获取阶段。页面展示了公共错误类别与 AI 辅助提示；本轮未获得业务输出通过，因此 P7-1 不通过。未重试、未进行第二次点击。

## 数据库只读核验
针对本轮新建项目的只读核验：关联 AG01 Trace 数为 1，Trace 关联校验通过；项目版本为 2；待确认更新数为 0，正式科研对象数为 0；另有 1 条项目头字段更新产生的 `version_history` 审计记录。

## 安全边界
未输出凭证、Authorization、Flow ID、完整端点、完整请求/响应、完整 ID 或 Trace 正文。未污染主数据库，未执行 Git commit。现有同目录截图仅保留为此前一次失败验收的脱敏记录；本次页面截图已在受控浏览器会话中核验，未写入原始响应。
