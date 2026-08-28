请完成且只完成 **P4-3：受控真实 AG01 集成验证**。

## 目标

使用 P4-1 的请求构造服务和 P4-2 的 `XingchenAg01Client`，通过本机已存在且被 Git 忽略的 `.env`，执行**一次**真实、非敏感的 AG01 调用。

验证新适配器能否获得并严格校验公共 `AgentResponse`。本轮不接入 FastAPI、不写 ProjectMemory、不写 `pending_updates`、不写 `agent_traces`。

## 约束

1. 先读取公共合同第 13、14、28、33、35 节，以及现有 `scripts/ag01_api_gate.py`、P4-1、P4-2 实现。
2. `.env` 仅允许被配置模块读取；不得打印、修改、复制或提交 `.env`。
3. 不得输出 Key、Secret、Authorization、Flow ID、完整端点、原始请求、原始响应或完整 `response_json`。
4. 本轮只允许一条真实正向请求；不做真实负向请求，不修改 Flow ID。
5. 不使用真实患者、学生、联系方式、未脱敏资料或上传文件。
6. 默认 pytest 不得触发真实网络；真实调用必须要求显式 `--real` 参数。
7. 真实失败必须如实报告，不得以 HTTP 200、Mock 通过或旧 P0 Gate 代替本轮成功。
8. 不执行 Git commit。

## 实现

建议新增：

```text
scripts/ag01_real_integration.py
docs/evidence/p4_03_real_ag01_integration.md
```

脚本必须：

* 仅在命令含 `--real` 时允许网络调用，否则安全退出；
* 通过现有 Settings 加载本机 `.env`；
* 使用 P4-1 的 `prepare_ag01_request(...)` 构造请求，使用 P4-2 适配器发送；
* 不自行复制或重写 Xingchen 请求协议；
* 使用固定、非敏感、无文件的测试输入，例如：

  * 研究主题：`小样本腹部 MRI 骨骼肌分割方法研究`
  * 研究背景：`项目使用已脱敏的研究样例，拟比较多序列信息对骨骼肌分割稳定性的影响，并需要梳理研究空白与候选创新。`
  * 目标：`形成可验证的研究问题与候选创新方向`
  * 约束：`["仅使用脱敏项目材料", "关键结论需要证据支持"]`
  * `input_files=[]`
* 构造一个仅在内存中的测试项目上下文，使用新生成的 `PRJ-`、`REQ-`、`TRC-`；不连接数据库；
* 调用一次后只输出脱敏摘要 JSON，至少含：

```json
{
  "event": "p4_real_ag01_integration",
  "mode": "real",
  "call_state": "success|failed|blocked",
  "contract_valid": true,
  "response_status": "success|partial_success|need_user_input|...",
  "failure_code": null,
  "response_id_prefix_valid": true,
  "request_trace_project_correlated": true,
  "artifacts_count": 0,
  "memory_updates_count": 0,
  "warnings_count": 0,
  "errors_count": 0
}
```

不得输出摘要正文、ID 全值、响应内容或外层 API 数据。

## 判定规则

* 适配器返回合法、关联字段一致的 `AgentResponse`：
  `transport_and_contract_pass=true`。
* `status="success"` 或 `partial_success`：
  `workflow_output_pass=true`。
* `status="need_user_input"`：
  `transport_and_contract_pass=true`，但 `workflow_output_pass=false`；报告 AG01 仍要求补充的字段，不伪装为洞察成功。
* `blocked`、`E301`、`E302`、`E102` 或其他失败：
  如实记录安全摘要；本轮不通过。
* 无论结果如何，项目版本、对象、待确认更新和 Trace 表均不得变化。

## 文档与验证

`docs/evidence/p4_03_real_ag01_integration.md` 只能记录：

* 本轮真实调用次数：`1`；
* 是否加载到必需配置（仅布尔值）；
* 脱敏摘要字段；
* 是否通过传输与合同校验；
* 是否达到工作流输出成功；
* 不包含任何密钥、端点、Flow ID、完整 ID、原始请求或响应。

先运行离线回归：

```powershell
python -m pytest -q
git diff --check
```

再且仅再运行一次：

```powershell
python scripts/ag01_real_integration.py --real
```

完成后报告：

1. 创建/修改文件；
2. 真实调用次数；
3. 脱敏终端摘要；
4. `transport_and_contract_pass` 与 `workflow_output_pass` 的分别结果；
5. 全量测试、`git diff --check`、Git 状态；
6. 明确说明未写数据库、Trace、ProjectMemory 或待确认更新；
7. P4-3 是否通过。

不要执行 Git commit。
