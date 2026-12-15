# Relay · 管理驾驶舱与配置后台

Relay 用 27,768 条合成事件演示招聘运营的两项工作. 运营人员可以在管理驾驶舱按渠道、城市、站点和进线日期查看招聘漏斗及名额缺口, 也可以在配置后台调整名额, 通过另一位员工的复核后发布, 再回到驾驶舱核对变化

## 本地启动

在仓库根目录运行 Docker Compose. 首次启动会构建 React 前端和 FastAPI 服务, 初始化 PostgreSQL 16、pgvector 和 Valkey 7.2, 并载入合成数据

```sh
docker compose up --build
```

打开 [管理驾驶舱](http://127.0.0.1:8000/) 和 [接口文档](http://127.0.0.1:8000/docs). 应用仅监听本机映射端口, 可用 `RELAY_PORT=8100 docker compose up --build` 更换端口. 首次启动时, 数据库和签名密钥在本地命名卷中随机生成. `docker compose down` 停止服务并保留数据

这个演示使用模拟身份和虚构的业务数据, 适合本机试用. 编辑员与复核员通过任务 5 的本地模拟接口获得各自的 JWT. 任务 3 的业务事件和任务 1 的质检数据来自 [合成脚本](app/seed.py). Valkey 用于服务连通性检查, 业务数据和导出记录保存在数据库中

## 复核指标与导出

首次打开时, 数据覆盖 2026-11-16 至 2026-12-13, 共 3 个城市和 6 个站点. 日期筛选包含起止两天, 事件按会话的进线日期归属. 使用 [校验 SQL](sql/verify.sql) 可以独立核对全量结果

```sh
docker compose exec -T db psql -U relay -d relay < sql/verify.sql
```

| 指标 | 全量结果 | 计算口径 |
| --- | ---: | --- |
| 进线 | 7,226 | 发起报名的会话数 |
| AI 接待率 | 87.74% | 有 AI 回复的会话数 / 进线数 |
| 报名完整率 | 69.60% | 完成报名数 / 进线数 |
| AI 首响 | 均值 1,006.31 ms, P95 2,282 ms | 有 AI 回复的会话中, 首次回复耗时的均值和第 95 百分位数 |
| 预约到面率 | 75.36% | 到面数 / 预约数 |
| 转人工率 | 19.43% | 请求转人工的会话数 / 进线数 |
| 入职 | 893 | 完成入职的会话数 |

选择员工推荐、星汀、星港站及 2026-11-16 至 2026-11-20, 管理驾驶舱应显示 36 次进线和 11 人入职. 导出 CSV 或 Excel 后, 文件顶部会显示筛选范围和水印. 使用水印中的导出编号可在导出记录中核对操作人和时间

## 配置发布与回滚

在配置后台保存草稿后, 线上版本继续生效. 发布和回滚沿用同一复核流程

1. 以编辑员身份打开站点与名额, 修改星港站的开放名额, 保存草稿
2. 切换到复核员, 在版本历史中查看差异, 确认后点击复核通过、发布
3. 返回管理驾驶舱, 核对星港站的名额和缺口. 在配置后台点击历史版本的回滚, 切换到另一位员工复核并发布, 即可恢复该版本
4. 仅需恢复单个城市的政策时, 从该城市的已发布政策中选取历史版本, 保存草稿并复核发布. 修改政策正文时需使用新版本号

配置还包括采集字段、对话流程和模拟业务账号. 年龄校验与未成年终止分支固定在流程开头. 关闭某个采集字段的大模型可见开关并发布后, 导出的任务 1 配置中该字段带有 `forbid_model: true`. 发布事件与生效版本在同一事务中写入. 本地模拟接收端校验 HMAC-SHA256 签名, `GET /api/v1/config/outbox` 中的 `mock_ack` 表示模拟签收

## 自动化测试

在仓库根目录执行一条命令即可运行前端请求测试、TypeScript 检查、前端构建和 Python 测试. Python 测试使用独立临时 SQLite 数据库, [OpenAPI 快照](openapi.json) 与服务接口契约同步校验

```sh
docker compose --profile test run --build --rm tests
```

使用 Python 3.12 和 Node.js 22.12+ 也可以直接启动. 此方式默认使用 SQLite, Valkey 健康检查处于关闭状态

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
(cd web && npm ci --ignore-scripts && npm test && npm run build)
.venv/bin/python -m unittest discover -v
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Compose 服务就绪后, 执行 `python3 scripts/smoke.py` 可核对首页、健康状态、pgvector 扩展、OpenAPI 契约、指标与 SQL 结果以及任务 1 的字段标记. 在公开仓库中推送至 `main` 时, [GitHub Actions](.github/workflows/compose.yml) 会在隔离环境执行相同检查及自动化测试, 结束后清理本次运行的容器和数据卷

本地实测覆盖 SQLite 和 PostgreSQL 16.16 两种模式下的实际 HTTP 请求、全量 SQL 对账、双人发布和回滚、两种文件导出及操作记录. Docker Compose 配置校验通过, 容器启动、pgvector 扩展与 Valkey 服务的运行结果以集成检查为准
