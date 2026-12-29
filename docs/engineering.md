# GoClip 工程化交付与操作手册

## 运行

在解压后的项目根目录执行 `.\start.ps1`。需要 Python 3.11+。首次运行会创建 `.venv` 并安装开发依赖，缺 FFmpeg 时由 imageio-ffmpeg 提供。打开 http://127.0.0.1:8080 ，停止用 Ctrl+C。其他系统执行 `python -m pip install -r requirements-dev.txt`、`python -m uvicorn goclip.main:app --port 8080`。本地 SQLite、媒体和签名密钥保存在 `.goclip`，不随源码分发。未开模型时可以测试上传、转码、播放和任务管理。

## 代码分工

- `goclip/main.py`：生命周期、路由组装、异常响应和健康探针。`core/config.py` 负责环境读取，`core/http.py` 共享认证与校验。`modules` 按用户、视频、互动、发现、助手、处理任务分组；视频写入走 router → service → repository，普通上传与分片合并共用入库事务。保留原有 `goclip.main:app` 和 `python -m goclip.worker` 入口。
- `worker.py`：租约、处理阶段、错误类型和时间。`timeline.py`：单个 ASR 窗口为空时再试一次，已成功窗口复用检查点；OCR 单独降级。`outbox.py`：向量任务可续传，未启用向量服务时跳过周期全库补偿扫描。
- `providers.py`：模型适配接口。启动时用 `register("QA", provider)` 注册实现 `request(kind, **kwargs)` 的适配器；调用入口仍由 `ai.model` 检查 URL、共享配额及熔断。`goclip/prompts/v1.json` 保存系统指令。新版本新增文件并扩展版本白名单，设置 `GOCLIP_PROMPT_VERSION` 后重启 API 和 Worker。版本加内容摘要参与问答缓存和元数据检查点，问答的 `provenance` 返回模型、版本和召回上限。已有视频不会自动重生成。

## 处理任务

登录后点击「处理任务」查看最近 50 个任务。筛选按视频处理状态，索引失败单独展示。最近耗时只算最近一次执行，按秒记录。审核不通过是终态，不允许靠重试绕过。查询及重试均使用当前账号的 Bearer 登录态。

| 操作 | 接口 | 行为 |
|---|---|---|
| 查询 | `GET /api/v1/jobs?state=failed&limit=50` | 状态可选 queued/running/failed/done，最多 100 条 |
| 详情 | `GET /api/v1/jobs/{video_id}` | 包含阶段、尝试次数、错误类型、时间戳和索引进度 |
| 重试 | `POST /api/v1/jobs/{video_id}/retry?kind=video` | 在同一事务重置失败任务与视频；只接受一次 |
| 重试索引 | `POST /api/v1/jobs/{video_id}/retry?kind=index` | 只处理当前模型的失败索引，保留批次偏移，不触发转码 |

成功受理返回 202。未登录 401，其他账号或不存在的任务 404，非失败任务 409。先处理存储、资源或供应商问题，再重试。错误只公开异常类型，完整原因从 Worker 日志按视频 ID 查找。

## 迁移与发布

MySQL 8 上先备份数据库和媒体，停止写入，然后以同一数据库配置执行 `python -m alembic upgrade head`。`0001` 兼容原版现有库，`0002` 增加任务列，`0003` 新增单词倒序时间索引。`python -m alembic current` 检查版本。MySQL 服务默认只校验，Compose 的 migrate 容器负责迁移。SQLite 单机自动升级，可设置 `GOCLIP_AUTO_MIGRATE=0` 改为手动。MySQL DDL 隐式提交，先在副本演练。仅离线且确认不需要任务诊断数据时可执行 `python -m alembic downgrade 0001`，它会删除新增列和新索引；禁止自动删除基线表。

- CI 在 push/PR 执行静态检查、测试、离线评测、MySQL/Redis/RabbitMQ 故障演练、构建及隔离容器冒烟。`v*` 标签会生成可下载的 `goclip.tar.gz` 镜像制品。下载后 `docker load -i goclip.tar.gz`。CI 不直接修改线上服务。
- 自行构建：`docker build -t goclip:local .`，检查：`python scripts/release.py smoke goclip:local`。该命令在独立临时容器内检查 `/readyz` 与推荐接口。
- 部署脚本适用于已准备好依赖镜像、共享存储和配置的同一 Compose 工程。先用 `docker compose -f deployments/docker-compose.yml pull mysql redis rabbitmq minio qdrant` 准备依赖，启动 `qdrant` 后再启用向量检索。`python scripts/release.py deploy goclip:local` 会按镜像 ID 固定版本，检查 API 与 Worker；失败尝试恢复上一次记录。`python scripts/release.py rollback` 切回前一成功镜像，依赖 `.goclip/release.json` 和仍保留的镜像。第一次发布没有自动回退目标。应用回滚要求数据库向前兼容，不能代替数据库恢复。仓库 Compose 为开发配置，外部部署需另配持久卷、凭据和入口。

## 本地交付验证

- 12 个测试通过。Edge 实际登录态下验证空列表、提交、刷新、状态筛选及 390px 宽度；MySQL 额外验证任务列表、重试冲突与推荐读取。
- Docker 镜像 `goclip:eng-final` 构建通过，隔离容器检查 `/readyz` 及 `/api/v1/feed`。已校验 Compose 合并配置、Ruff、JavaScript、离线评测和 Worker 恢复。未在远端实际触发 GitHub Actions，未发布生产环境或演练线上回滚。未调用付费模型，未取得 30 条真实视频和 100 题标注。

## 验证与监控

`python -m pytest tests -q` 隔离测试数据且禁用真实模型；`python -m scripts.evaluate --check` 以 6 个固定样例对比五组检索方法，要求最后一组 Recall@5、MRR、空召回正确率均为 1。固定分数仅用于回归。真实评测使用 `python -m scripts.evaluate --live --dataset path/to/labels.json --check`，需自有标注、模型及计费配置。样本同时包含有答案与无答案题，门槛为 Recall@5 ≥ 0.85，引用命中率与正确拒答率 ≥ 0.90，可答题回答率 ≥ 0.80。证据 ID 命中不能代替人工审核语义。推荐按 30 条自有视频、100 道问题准备独立留出集，覆盖口语改写、跨视频对比、画面文字、无答案和数字否定。

`GET /healthz` 检查进程，`GET /readyz` 检查任务表可读，`GET /metrics` 输出队列、模型与连接池指标。用 `docker compose -f deployments/docker-compose.yml -f deployments/observability.yml up -d --build` 加载监控；Prometheus 9090、Grafana 3000、Jaeger 16686。`deployments/alerts.yml` 检查抓取失败、积压、任务失败和首条证据耗时；没有配置外部通知。首条证据耗时是 Agent 开始到产出来源前，不包含客户端网络时间。按种类统计 Token、估算美元成本和缺失 usage/价格次数，缺失时不能把零当作免费。模型价格环境变量为 `GOCLIP_<种类>_USD_PER_MILLION`。

[压测记录及复现](performance.md) · [离线评测](evaluation-example.md)
