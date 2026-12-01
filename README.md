# 床垫弹簧台架误差因子

宜岸寝具厂两套压缩台的抽测班的纯后端工作流。同一床垫在中心和侧沿做往复试压，打包前需区分弹簧整体回弹差、侧沿偏软和单表噪声。逐项设限会丢失多测点共有偏差，六种量纲也不方便人工同屏比较。交接可读的因子载荷、唯一路测量噪声、得分与最大剩余误差测点。

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18272/healthz
curl --fail http://127.0.0.1:18272/api/workflow
```

直接访问 API 使用端口 19272，通过网关使用 18272，PostgreSQL 映射至 17772。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `spring-load-bench-q14.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-mattress-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、提交盲验、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、封存盲样、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/spring-bench-loads` 定位 `spring-load-bench-q14.csv`。自有批次通过 `POST /api/spring-bench-loads` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 极大似然因子分析 指标 `holdout_rmse_z`。门槛为 ≤ 0.7，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18272/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-mattress-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 业务发布接口

审批通过后，`GET /api/runs/{id}/release/spring-factor-axes` 发布床垫弹簧台架误差因子的交接结果，主字段为 `factor_1`。
参数 `mode=all|routine|review` 用于筛选，`limit` 和 `offset` 用于分页。可通过 `fields=id,factor_1` 选择交付字段。
按 `worst_channel` 返回分组数量和复核数，可把 `group_totals` 中的键传给 `group` 取得组内分页。
响应包含原始观测批次 SHA-256，便于下游追踪。

## 盲验封存

抽测班可留一批床垫给因子模型做盲验。封存按床垫编号（观测 `id`）全局生效：同一编号换批名重新导入后仍是盲样。

1. 审核员向 `POST /api/blind-seals` 提交 `dataset_id` 与 `mattress_ids` 完成封存，重复提交幂等。试配员领过读数（批次详情预览过的编号会记录领取台账）或已有用它算的可查报告（任一含该编号的批次存在成功运行）时，对应编号拒绝封存，返回 `blind_seal_blocked`。
2. 封存后批次详情预览隐藏封存行并返回 `sealed_rows`；新提交的普通运行自动剔除封存整张再计算，报告的 `blind_excluded` 记录剔除编号，`observations` 为剔除后行数，剔除后不足 35 行会在提交时拒绝。封存前已在队列中的运行同样按剔除后数据重跑，审核以新结果为准；含封存编号的旧报告禁止再审核（`contains_blind_samples`），需重新提交。
3. 封存与发布并发时按先后定论：审核通过（发布）先于封存的产物仍可回读；先封存的编号不会进入任何新发布（`release_sealed`）。
4. 分析员向 `POST /api/blind-validations` 提交 `dataset_id` 与可选 `parameters` 发起盲验：仅用未封存床垫拟合，按原误差线（拟合的 `instrument_noise_z` 与 2.6 阈值）逐张判定封存批，结论在 `report.judgment`（`verdict` 为 `within_error_lines` 或 `beyond_error_lines`）。每批只验一个方案，参数不一致返回 `blind_scheme_locked`；算分失败后可重试（202 重新入队）；出结论后重试返回原结论（200），不改换结果。盲验运行 `kind=blind`，不经审核门槛、不可发布，经 `GET /api/blind-validations/{dataset_id}` 查询。

`GET /api/blind-seals` 列出封存台账，可用 `dataset_id` 过滤某批受影响的编号。封存、入队、重试均写入审计。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `center_n` | 0–900 |
| `edge_n` | 0–900 |
| `return_mm` | 0–100 |
| `side_sag_mm` | 0–80 |
| `damping_s` | 0–20 |
| `twist_deg` | -45–45 |

调优字段为 `components`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
