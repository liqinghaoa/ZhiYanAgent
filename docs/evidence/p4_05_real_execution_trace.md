# P4-5：真实 AG01 经 AG00 执行服务的 Trace 集成复验

## 范围与安全边界

本轮使用 P4-1 请求构造、P4-2 适配器和 P4-4 AG00 执行服务，执行一次受控真实正向调用。运行使用独立、Git 忽略的 SQLite 文件；不使用主 Demo 数据库。

- 真实调用次数：`1`；
- 固定非敏感、无文件测试输入；
- 不记录凭证、Flow ID、端点、完整 ID、原始请求、原始响应或供应商 envelope；
- 仅记录脱敏摘要、Trace 持久化、暂存分支和项目状态计数。

## 验证结果

- `python -m pytest -q`：122 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过；
- `python scripts/ag01_execution_real_integration.py --real`：执行一次真实正向调用，退出码 `0`。

脱敏终端摘要：

```json
{
  "call_state": "success",
  "contract_valid": true,
  "response_status": "partial_success",
  "failure_code": null,
  "artifacts_count": 1,
  "warnings_count": 2,
  "errors_count": 0,
  "memory_updates_count": 0,
  "trace_persisted": true,
  "trace_correlated": true,
  "trace_sanitized": true,
  "staging_branch_triggered": false,
  "staging_state": "not_applicable",
  "staged_update_count": 0,
  "pending_update_count": 0,
  "project_version": 1,
  "formal_object_count": 0,
  "main_database_untouched": true
}
```

真实暂存分支未触发：AG01 本次返回的 `memory_updates` 为空。该结果只证明真实 Trace 持久化链路；不代表用户确认或正式对象写入闭环已经完成。
