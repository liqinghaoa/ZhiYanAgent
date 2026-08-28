# P1-3 持久化基础设施验证记录

## 范围与边界

本轮仅建立同步 SQLAlchemy 2.x、SQLite 与 Alembic 的基础设施：

- `Base` 是唯一的 SQLAlchemy `DeclarativeBase`；当前未声明任何 ORM 模型；
- Engine 与 Session factory 仅在显式调用时惰性创建；SQLite 连接启用外键约束；
- Alembic 从 `Settings` 读取数据库配置，并以 `Base.metadata` 作为目标 metadata；
- revision `p1_03_baseline` 是空基线迁移，仅允许 Alembic 创建版本追踪表。

未实现 ProjectMemory 模型、Repository、Service、任何项目或对象业务表、FastAPI 启动连库、
AG01--AG04 调用、Router 或业务接口。

## 职责划分

- SQLAlchemy：提供后续 ORM 共用的 Base、同步 Engine 与 Session 生命周期；
- SQLite：当前本地持久化后端，外键约束在每个连接启用；
- Alembic：唯一允许显式创建数据库基础设施和未来迁移的路径。

## 验证结果

```powershell
python -m pytest tests/unit/test_database.py -q
# 4 passed in 0.74s

python -m pytest -q
# 23 passed, 1 warning in 0.76s

python -m alembic upgrade head
python -m alembic current
# p1_03_baseline (head)

python -m alembic upgrade head
# 未应用新的 revision
```

当前数据库仅有 `alembic_version` 表；不存在 ProjectMemory 或任何业务表。
`data/zhiyan.db` 已由 `.gitignore` 的 `data/*.db` 规则忽略。

本记录不包含数据库 URL、`.env` 内容、密钥或 API 配置。
