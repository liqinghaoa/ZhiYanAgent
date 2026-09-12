# P2-1.1 ProjectMemory 初始项目字段可空性修正记录

## 范围

本轮仅修正 `projects` 表中以下初始研究信息字段的 SQL 可空性：

- `research_topic`
- `research_background`
- `research_objective`

ORM 映射已同步为可空类型。迁移 revision
`p2_01_1_nullable_initial_fields` 使用 SQLite `batch_alter_table` 重建方式移除三个
`NOT NULL` 约束；未增加默认值、未改写已有数据、未生成业务数据。

## 数据安全与降级

`downgrade()` 在恢复 `NOT NULL` 前检查三个字段。若任一项目已有 SQL `NULL`，迁移明确
抛出错误并拒绝降级；不会把未知值改写为空字符串或其他占位值。

## 验证

```powershell
python -m pytest tests/unit/test_projectmemory_models.py -q
# 6 passed in 0.90s

python -m pytest tests/integration/test_projectmemory_migration.py -q
# 1 passed in 0.55s

python -m pytest -q
# 30 passed, 1 warning in 1.34s

python -m alembic current
# p2_01_1_nullable_initial_fields (head)
```

临时 SQLite 验证已确认：三列可写入并读回 SQL `NULL`，原有 `project_version >= 1` 与
`PRJ-` 前缀约束仍生效；完整迁移表清单仍为六张表。

未实现 Repository、P2-2 项目生命周期、业务写入、API 路由、AG01 调用或其他业务逻辑。
本记录不含真实项目内容、数据库 URL、`.env` 内容或密钥。
