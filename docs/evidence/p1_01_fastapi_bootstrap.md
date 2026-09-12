# P1-1 FastAPI 最小应用壳验证记录

## 本轮范围

仅建立 FastAPI 应用工厂和 `GET /healthz`。应用只读取安全的 `APP_ENV`，不返回任何配置内容。

## 明确未实现项

未实现或访问数据库、SQLAlchemy、Alembic、ProjectMemory、AG01、Router、业务接口、HTML 页面、Docker、AG02、AG03 或 AG04。

## 自动化测试

```powershell
python -m pytest tests/unit/test_health.py -q
```

结果：`3 passed, 1 warning in 0.43s`。警告来自 FastAPI TestClient 依赖的
Starlette 弃用提示，不影响本轮断言。

## 手工启动与访问

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Invoke-RestMethod http://127.0.0.1:8000/healthz
```

脱敏实际响应：

```json
{"status":"ok","service":"zhiyan-agent","environment":"dev","version":"0.1.0-dev"}
```

不记录 `.env` 内容、密钥、API Base 或 Flow ID。
