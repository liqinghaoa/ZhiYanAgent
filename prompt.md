你正在继续实施挑战杯项目“智研工坊”的自建 `AG00_Zhiyan_Main` 系统。

当前阶段：**P0-3：冻结本地安全配置与运行基线**。
已完成并验收：P0-2 的 AG01 真实 API Gate 已通过；真实调用返回 `need_user_input`，说明 API/响应合同通路正常，但尚未验证完整业务产物和 `memory_updates`。

本阶段不得实现 FastAPI 路由、数据库模型、ProjectMemory、页面、Docker 镜像或 AG02—AG04。只完成安全配置、配置加载、运行前检查与自动化测试。

## 必须遵守的约束

先完整读取并遵守：

* `00_智研工坊统一项目背景与协作规范.md`
* `05_智研工坊Agent接口与项目数据结构.md`
* `01_李庆浩_主Agent研究洞察与项目知识沉淀任务提示词.md`
* 已有 `docs/evidence/ag01_api_gate_result.md`
* 现有 `.gitignore`、`.env.example`、`pyproject.toml`
* 已验证的 `scripts/ag01_api_gate.py`

公共接口合同不可修改。真实密钥不得进入代码、Git、终端输出、测试报告、日志、截图或文档。

项目根目录：

```text
E:\projects\tiaozhanbei\ZhiYanAgent
```

运行环境：

```text
conda 环境：zhiyan_agent
```

## 本阶段目标

建立唯一的本地配置来源，使以下组件后续使用同一套环境变量：

* AG01 API Gate 脚本；
* 后续 FastAPI 服务；
* 后续 Docker Compose 容器。

真实密钥仅保存于项目根目录 `.env` 或部署环境变量；`.env.example` 只保留变量名与安全的非敏感默认值。

## 需要完成的工作

### 1. 审计并修正 Git 忽略规则

检查 `.gitignore`，确保至少忽略：

```gitignore
.env
.env.*
!.env.example

data/*.db
data/*.sqlite
data/*.sqlite3
data/raw_api_responses/
data/uploads/*
!data/uploads/.gitkeep

__pycache__/
*.py[cod]
.pytest_cache/
.coverage
htmlcov/

.idea/
.vscode/
.DS_Store
Thumbs.db

api_inform.md
*.pem
*.key
```

规则要求：

* 不得用宽泛规则忽略 `docs/evidence/`、`scripts/`、`tests/` 或 `app/`；
* `api_inform.md` 即使误放进项目根目录，也必须被 Git 忽略；
* 不删除项目已有的合理忽略规则。

### 2. 冻结 `.env.example`

读取 `scripts/ag01_api_gate.py` 和官方 Demo 的实际配置读取方式，确定 AG01 调用所需的**真实环境变量名称**。不得猜测或额外发明鉴权字段。

更新 `.env.example`：

* 保留 `APP_ENV=dev`、`LOG_LEVEL=INFO`；
* 保留 SQLite 的非敏感 URL，例如 `DATABASE_URL=sqlite:///data/zhiyan.db`；
* 写入 AG01 实际需要的 API Base、API Key、API Secret、Flow ID、超时等变量名；
* 密钥和 Flow ID 的值必须为空；
* 非敏感超时可保留当前实际使用的安全默认值；
* 明确注释：真实 `.env` 仅在本机或服务器保存，绝不提交 Git；
* AG02—AG04 可以只保留空变量名，不实现调用；
* 星火 Router 尚未真实验证时，不得伪造其可用配置；如预留变量，必须标注 `待 API Gate 验证`。

### 3. 创建统一配置加载模块

创建：

```text
app/core/__init__.py
app/core/config.py
```

使用 `pydantic-settings` 实现最小 `Settings`。

要求：

* 从项目根目录 `.env` 加载；
* 允许部署环境变量覆盖 `.env`；
* 配置项类型明确：字符串、整数、`Literal["dev", "release"]` 等；
* 必填项仅限应用正常启动所需的本地安全配置；
* AG01 真实调用必需的密钥与 `flow_id` 不能给虚假默认值；
* 不在模块导入时打印配置；
* 不提供任何会暴露密钥的 `dict()`、`repr()`、日志输出或调试函数；
* 仅允许安全显示以下配置摘要：`APP_ENV`、`LOG_LEVEL`、数据库 URL 是否存在、AG01 的 Base 是否已配置、Key/Secret/Flow ID 是否已配置、超时值；
* 使用缓存式 `get_settings()`，避免每次请求重新读取文件；
* 不创建真实 `.env`，更不写入、复制或迁移真实密钥。

### 4. 让 Gate 脚本复用统一配置

在不改变已通过的官方调用流程、鉴权逻辑、请求格式和响应校验逻辑的前提下，修改 `scripts/ag01_api_gate.py`：

* 从 `app.core.config` 获取配置；
* 不再读取 `docs/api_inform.md`；
* 不再依赖人工在 PowerShell 当前进程中临时设置环境变量；
* 如果 `.env` 缺失，或 AG01 必需配置缺失，脚本应明确失败并给出“缺少变量名”，但绝不输出变量值；
* `--negative` 行为保持：只在内存中替换无效 `flow_id`，不修改 `.env`；
* 不降低或删除现有的响应合同校验与脱敏输出。

注意：用户将自行把已经确认有效的 AG01 配置填入本机 `.env`。你不得要求其粘贴密钥，也不得读取或回显 `.env` 内容。

### 5. 增加不依赖真实密钥的单元测试

创建：

```text
tests/unit/test_config.py
```

测试内容：

* 可从临时环境变量加载测试配置；
* 环境变量优先级高于 `.env`；
* `APP_ENV` 的非法枚举值会被拒绝；
* AG01 Key、Secret、Flow ID 缺失时，安全检查可准确列出**变量名**；
* 安全摘要不包含任意测试密钥值；
* 测试不访问网络、不调用 AG01、不读取真实 `.env`。

如有必要，可新增专门的安全配置校验函数，但不得把业务逻辑放入其中。

### 6. 运行验证

在 `zhiyan_agent` 环境依次执行：

```powershell
python -m pytest tests/unit/test_config.py -q
python scripts/ag01_api_gate.py
python scripts/ag01_api_gate.py --negative
git check-ignore -v --no-index .env api_inform.md data\raw_api_responses\example.json
git status --short
```

如果用户尚未填入 `.env`，前两条 API Gate 命令可以受控失败；此时必须清楚区分：

* 配置完整时的真实 API Gate 结果；
* 配置缺失导致的本地启动前阻断。

不得用 Mock 成功代替真实 API 结果。

## 需要提交给用户的结果

最终回复必须包含：

1. 创建或修改的文件清单；
2. `.env.example` 中固定的变量名列表（只列名称，绝不列值）；
3. 单元测试结果；
4. 安全配置检查结果；
5. AG01 Gate 脚本是否仍保持通过，或受控阻断的直接原因；
6. `git check-ignore` 与 `git status --short` 结果；
7. 明确确认：没有读取、显示、提交或写入任何真实密钥；
8. P0-3 是否通过，以及是否可以进入 P0 的下一项。

不要进行 Git commit；由用户确认后自行提交。
