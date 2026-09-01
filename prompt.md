你正在分析“智研工坊”项目中已导出的 `AG01.yml` 工作流配置，目标是为用户提供**星辰平台内的精确修复方案**。本轮只读分析，禁止修改任何文件、代码、数据库、环境变量或平台资源。

## 已知故障

P7-1 网页真实 AG01 端到端验收已证明以下链路正常：

```text
网页 → AG00 → 真实 AG01 HTTP 调用 → 页面错误展示 → Trace 持久化
```

但 AG01 业务输出失败：

```text
page_status=failed
公共错误类别=E102_SCHEMA_VALIDATION_FAILED
```

已知线索：

```text
retrieval_queries[*].source_scope
```

被 AG01 上游生成成：

```text
dynamic_literature
```

而当前 AG01 内部某个结构/质量校验预期：

```text
knowledge_base
```

因此流程未进入证据获取阶段。

注意：这不是 FastAPI、网页、Trace、SQLite、公共 `AgentRequest` 或公共 `AgentResponse` 的问题，而是 AG01 工作流内部字段契约不一致的候选原因。

## 最高约束

1. `05_智研工坊Agent接口与项目数据结构.md` 是唯一公共接口合同，不得修改其字段、枚举、ID、错误码及 `request_json / response_json` 语义。
2. `source_scope` 如未出现在公共接口合同中，应视为 AG01 内部字段；但仍不得未经证据擅自改名、删除或扩展。
3. 公共 AG01 输入的 `knowledge_base_scope` 为：

```json
[
  "KB01_AI_CS_Authoritative",
  "KB03_AI_Paper_Corpus",
  "KB04_Project_Cases"
]
```

4. AG01 正常输出可建议 `sources`、`evidence`、`claims`、`research_questions`、`candidate_innovations`、`evidence_graph` 等 `memory_updates`；候选创新点必须保持 `proposed / pending_user`，不得直接视为正式知识。
5. 不得因本轮分析而解除 AG02—AG04 的 `blocked / E300_AGENT_UNAVAILABLE`。
6. 不得访问真实 API、网络、`.env`、密钥或真实数据库；不得运行真实调用、Gate、Uvicorn 或浏览器测试。
7. 不得执行 Git 写操作，包括 `git add`、`git commit`、`reset`、`checkout`。
8. 不得修改 `prompt.md`、`test.py`、`test.md` 或其他既有未提交改动。

## 分析任务

### 1. 精确定位字段全链路

在 `AG01.yml` 中搜索并逐一列出以下关键字的所有出现位置：

```text
retrieval_queries
source_scope
dynamic_literature
knowledge_base
knowledge_base_scope
retrieval
validate
schema
quality
E102_SCHEMA_VALIDATION_FAILED
```

按实际工作流顺序重建这一条内部数据流：

```text
检索计划生成节点
→ JSON 解析/结构化节点
→ source_scope 校验节点
→ 条件分支或检索路由节点
→ 知识库/动态文献检索节点
→ 证据抽取节点
→ 最终 AgentResponse 构造节点
```

每一步必须给出：

* 节点名称；
* 节点 ID；
* 节点类型；
* 输入字段；
* 输出字段；
* 与 `source_scope` 有关的原始配置片段或 Prompt 片段；
* 该节点在失败链路中的作用。

若 YAML 中没有某个节点或字段，明确写“未找到”，不得猜测。

### 2. 区分两种可能的根因

必须判断以下哪一种情况有 YAML 证据支持：

**方案 A：动态文献检索是实际存在且应保留的能力**

只有当 YAML 中确实存在可消费 `dynamic_literature` 的下游动态检索/论文检索节点，且该节点输出会进入后续证据处理时，才可推荐方案 A。

此时应统一内部允许值为：

```text
knowledge_base
dynamic_literature
```

并说明：

* 两种值分别由哪个下游节点处理；
* `knowledge_base_scope` 中的 KB01、KB03、KB04 如何映射；
* 校验节点应如何允许两种值；
* 条件分支如何避免将 `dynamic_literature` 错误送入仅支持知识库的节点；
* 遇到未知值时应返回哪一类现有公共错误，不得静默兜底或伪造检索结果。

**方案 B：当前工作流实际上只支持知识库检索**

若 YAML 中没有真实可用的动态文献检索分支，或 `dynamic_literature` 无下游消费者，则推荐方案 B：

* 保持内部校验仅允许 `knowledge_base`；
* 修改检索计划生成节点的 Prompt、JSON 示例或字段说明，使模型只能生成 `knowledge_base`；
* 如存在上游规范化节点，说明它是否应在严格校验前执行，以及是否会隐藏非法输入；
* 禁止以简单字符串替换掩盖下游缺失能力。

### 3. 排除“测试断言本身错误”的可能性

请特别核实：

* `knowledge_base` 是否真是 AG01 内部运行时校验器的要求，还是仅 P7-1 自动化脚本的断言；
* `dynamic_literature` 是否真导致工作流进入 AG01 错误路径；
* 最终 `E102_SCHEMA_VALIDATION_FAILED` 是由 AG01 内部生成，还是 AG00/网页适配层映射。

必须用 YAML 证据和现有代码引用分别说明，不得根据现象直接推断。

### 4. 输出可执行的平台修改清单

不要修改任何文件。最终只输出一份“建议在星辰平台中执行的修改清单”，每一项必须包含：

```text
节点名称 / 节点 ID：
当前配置中的原始字段、Prompt 或条件：
建议修改后的精确文本或枚举：
修改理由：
上游输入影响：
下游输出影响：
是否影响公共接口合同：否 / 如是必须停止并报告
```

如需要修改 Prompt，请直接提供可粘贴的最小替换段落；不要重写整个 AG01 工作流 Prompt。

### 5. 给出修复后的最小平台调试用例

只设计测试，不执行测试。使用以下脱敏输入：

```text
研究主题：
Vision Transformer 在图像分类中的研究洞察

研究背景：
拟基于公开图像分类基准研究 Vision Transformer 与卷积神经网络的代表方法、实验设置、性能差异及可验证的后续研究方向。

研究问题：
请梳理代表性研究、方法比较、已知局限，并提出需后续证据验证的候选创新方向。
```

验收标准必须分层：

1. `retrieval_queries[*].source_scope` 全部属于最终冻结的内部允许值；
2. 检索计划校验通过；
3. 至少进入一个实际证据获取节点；
4. 最终返回合法公共 `AgentResponse`；
5. 状态为 `success` 或 `partial_success`；
6. 不得凭空生成文献或证据；
7. 如输出 `memory_updates`，每条必须符合公共合同并保持 `pending_user`，不得直接写入正式对象。

## 最终报告格式

```markdown
## 结论

## source_scope 是否属于公共接口

## 失败节点与证据

## 方案选择
- 方案 A / 方案 B / 无法判断
- 选择理由

## 星辰平台精确修改清单

## 修复后最小调试用例与预期结果

## 不应修改的内容

## 风险与待确认事项
```

禁止实际修改 YAML、平台配置、代码、数据库或任何凭证。若无法从现有 `AG01.yml` 精确判断方案 A 或 B，明确列出缺失的节点配置或 Trace 信息，停止在分析结论，不得自行假设。
