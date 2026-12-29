# GoClip · Python / FastAPI

[工程化操作手册](docs/engineering.md) · [性能与故障演练报告](docs/performance.md) · [离线评测](docs/evaluation-example.md)

Windows 快速启动：在项目目录执行 `.\start.ps1`。登录后从「处理任务」查看进度与重试失败项。


硅基流动：在根目录 `.env` 增加 `SILICONFLOW_API_KEY`，重启后自动配置 SenseVoiceSmall、BGE-M3、BGE-Reranker-v2-M3、Qwen3-VL-8B-Instruct。新上传的视频会把音频切片和封面、预览帧发给该平台，向量索引（包括已发布视频的后台补建）和精排会发送相关文本。SenseVoice 返回纯文本时，按 15 秒窗口标记近似播放位置。精排处理前 16 条候选，接口不可用时保留原排序。可在启动前设置对应进程环境变量 `GOCLIP_ASR_ENABLED=0`、`GOCLIP_EMBED_ENABLED=0`、`GOCLIP_RERANK_ENABLED=0`、`GOCLIP_VISION_ENABLED=0` 关闭自动配置。显式提供的各模块 `_URL` 优先，需要自行提供对应的 `_KEY`。

本机未指定 `GOCLIP_QDRANT_URL` 时自动使用 `.goclip/qdrant` 内嵌存储（仅限单 API 进程，不能和其他进程同时打开）；Compose 使用独立 Qdrant 服务。更换向量存储后，索引对账会修复缺失点。已有视频不会自动重新转写或重新生成视觉描述。

本地问答配置放在项目根目录 `.env`（Git 和 Docker 构建均忽略）。设置 `GOCLIP_QA_URL=https://meilinew.com/v1/chat/completions`、`GOCLIP_QA_MODEL=gpt-5.4`、`GOCLIP_QA_KEY`，每项一行。重启 API 生效。已设置进程级 `GOCLIP_QA_URL` 时，需在同一环境设置模型和密钥。`GOCLIP_LOAD_ENV=0` 禁用本地自动加载。容器启动使用 `docker compose --env-file .env -f deployments/docker-compose.yml up -d --build`。问答与证据审查会将问题和检索到的片段发送给所配置的服务。

在项目根目录使用 Python 3.11+ 和 FFmpeg。可通过 requirements-dev.txt 安装内置 FFmpeg 后备程序。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn goclip.main:app --port 8080
```

网页 http://localhost:8080 ，交互文档 /docs，指标 /metrics 。前端继续使用 internal/httpapi/web。首次切换请退出旧账号重新登录。默认 .goclip/ 保存 SQLite、会话签名密钥和媒体文件；GOCLIP_DATA_DIR 可指定持久目录，GOCLIP_FFMPEG 可覆盖二进制路径。不要提交数据目录。

`docker compose -f deployments/docker-compose.yml up --build` 使用 Python API + 独立转码 Worker。GOCLIP_DATABASE_URL 支持 mysql+pymysql，或沿用 GOCLIP_MYSQL_DSN；支持 GOCLIP_REDIS_ADDR、GOCLIP_MINIO_ENDPOINT、GOCLIP_MINIO_ACCESS_KEY、GOCLIP_MINIO_SECRET_KEY、GOCLIP_MINIO_BUCKET、GOCLIP_MINIO_USE_SSL、GOCLIP_RABBITMQ_URL。多实例请统一设置 GOCLIP_JWT_SECRET，使用共享 MySQL 和 MinIO。切换前等待 Go 旧队列清空，备份数据库；Python 使用独立 python_jobs 和 goclip.python.videos 队列，旧库需已有当前 schema 的完整字段。旧密码兼容验证，新注册使用 Argon2，旧版 Go 无法登录新注册账号。本地原 Go 内存数据不会自动导入。

可选模型：配置 GOCLIP_VISION、GOCLIP_ASR、GOCLIP_QA、GOCLIP_EMBED 各自的 _URL（完整接口地址）、_MODEL 和 _KEY；向量检索还需要 GOCLIP_QDRANT_URL，可选 GOCLIP_QDRANT_KEY。AI 调用在配置 Redis 时跨 API 和 Worker 共享额度，否则按进程限制 GOCLIP_AI_CONCURRENCY、GOCLIP_AI_RPM。无模型时按标签和文本检索，问答需已有语音转写或画面文字。

测试：安装 `requirements-dev.txt` 后运行 `python -m pytest tests -q`。保留 [原 Go 说明](docs/go-legacy.md) 和 `docker compose -f deployments/docker-compose.go.yml up --build` 作为回退入口。


## 热点写入、续传与故障演练

同一 API 进程内按视频合并 5 ms 内的互动，在一个事务中批量落库，提交后才返回成功。跨进程仍依赖 MySQL 的视频行锁。Redis 排行榜按批累加，数据库为准。

网页对超过 8 MiB 的视频按 8 MiB 分片，最大 512 MiB。使用 localhost 或 HTTPS，网络中断后用同一浏览器、账号重新选择同一文件，24 小时内可续传。分片上传到 API 暂存目录，合并后写入配置的存储。Compose 为 API 挂载 upload_data 卷，多个 API 实例需要共享支持硬链接的分片目录。过期分片在启动时清理。Worker 的 GOCLIP_LEASE_SECONDS 默认 45 秒，约每三分之一租期续约，失联后其他 Worker 可重新领取。消息可能重复投递，任务以数据库记录为准。

本机单轮测试：Windows 本地 Python API、独立 Worker、Docker MySQL 8、Redis 7、RabbitMQ 3。每轮 32 个账号、32 并发、640 次 HTTP 写入同一视频。每 5 次有 1 次点赞，其他为观看，最终两轮均是 512 播放、32 赞、Redis 608 分，0 个 HTTP 错误。基线 94.20 请求/秒、P95 547.57 ms、P99 887.99 ms；合并写入后 146.10 请求/秒、P95 468.48 ms、P99 600.47 ms。短测不代表持续吞吐上限。RabbitMQ 用于视频任务，未测其吞吐极限。媒体为本地存储。

`scripts/recovery.py` 实测 12,261,912 字节 MP4，损坏分片与缺片提交被拒绝；首片后停止 API，重启续传并重复提交，视频 ID 一致。强制结束领取任务的 Worker，6 秒测试租约下第 2 次领取成功，8.86 秒后发布且 Range 返回 206。

```powershell
docker compose -p goclip_lab_py -f deployments/lab.yml up -d --wait
.\.venv\Scripts\python scripts/lab.py
.\.venv\Scripts\python scripts/recovery.py
docker compose -p goclip_lab_py -f deployments/lab.yml down
```

测试使用 127.0.0.1 端口 15433–15435 和 18571（续传演练使用动态端口），实验数据库独立。本机可加 `--before` 使用 .goclip/baseline 中保存的改动前副本；该副本不随仓库提交。


## 个人知识库与对话

升级已有虚拟环境：`.\.venv\Scripts\python -m pip install -r requirements.txt`，重启 API 和独立 Worker。MySQL 需先执行 `python -m alembic upgrade head`，SQLite 默认自动升级。打开「问视频」，选择收藏、点赞、观看历史或我的发布，也可以点「新建集合」→「加入当前视频」。集合只属于当前账号；每个集合最多 60 条，可移除成员。切换范围会打开新对话。

跨视频 SSE 的 `sources` 事件附带 `session_id`。下次请求传回同一 `session_id` 和 `scope`，服务端使用最近三轮问题处理追问；“第二个视频呢”限定在上一轮按引用顺序去重后的第二条视频，并重新检查范围和发布状态。找不到时不扩大范围。历史列表展示最近 30 个会话，每个展示最近 30 轮，可删除整段对话。已保存的答案是当时的快照，不会随视频变化更新。

- `GET/POST /api/v1/knowledge`：读取自己的集合和会话 / 使用 `{"title":"Redis"}` 新建集合。
- `GET /api/v1/knowledge/{set_id}` 查看成员，`PUT /api/v1/knowledge/{set_id}/{video_id}` 发送 `{}` 加入或 `{"remove":true}` 移除。
- `GET/DELETE /api/v1/conversations/{session_id}` 查看或删除自己的会话。以上接口均需 Bearer 登录。

## 恢复、索引和监控

- `ai_steps` 保存转码产物路径、每 600 秒 ASR 返回、OCR 轨道和元数据，默认有效期 24 小时。Worker 重新领取同一视频时复用成功结果；HLS 仍会重新生成。语音和画面单路异常可降级发布，已发布的视频不会仅因模型恢复而自动重新转写。深度分析断点按用户、范围内视频、问题、模型和证据版本隔离，非后台常驻任务。
- 视频发布与 `vector_outbox` 记录同事务提交。API 后台线程直接轮询数据库，不依赖 RabbitMQ 投递索引消息。未配置 `GOCLIP_EMBED_URL`、`GOCLIP_EMBED_MODEL`、`GOCLIP_QDRANT_URL` 时不调用向量服务。每分钟补登记最多 500 条缺失任务，按模型分别维护，每批 16 个点，成功后推进游标。失败指数退避，连续 5 次标记 failed 后仍会重试，最长间隔 1 小时。每小时核对当前模型的点数，缺失则重建，视频已删除或不再可见时清理向量。对账检查数量，不能发现等量内容替换。可查询 `SELECT state,attempts,offset_idx,expected,error FROM vector_outbox WHERE video_id=...`。
- `/metrics` 提供 `goclip_stage_seconds`、`goclip_events_total` 和 `goclip_index_jobs`，独立 Worker 暴露内部 `:9091/metrics`。HTTP 响应 `X-Trace-ID` 可关联 API、转码、并行识别及异步向量写入，问答记录检索、生成、审查阶段。可单独配置 `OTEL_EXPORTER_OTLP_ENDPOINT` 启用 OTLP HTTP 导出。
- 本机监控栈：`docker compose -f deployments/docker-compose.yml -f deployments/observability.yml up -d --build`。Grafana http://localhost:3000 （GoClip 看板），Prometheus http://localhost:9090 ，Jaeger http://localhost:16686 。这些服务默认只绑定本机。

## 检索消融实验

运行 `python -m scripts.evaluate`，读取 [示例标注](docs/eval-sample.json)，生成 `.goclip/evaluation.md` 及逐题 `.json`。可用 `--dataset 文件名 --output 输出前缀` 指定自己的标注。依次比较 BM25、向量、RRF、轻量重排和增加画面文字。前四组只含 ASR，最后一组包含 OCR。Recall@5、Precision@5、MRR、nDCG@10 只统计可答题；empty_correct 为无答案题空召回比例，rank_p95_ms 仅计内存排序。**[示例报告](docs/evaluation-example.md) 使用人工预设相似度，不能作为实际模型准确率。**

`python -m scripts.evaluate --live` 使用已配置的 Embedding 与 QA 接口（会调用模型）；在内存中计算余弦相似度，不修改业务向量库。最后一组保存生成草稿、审查结果、标注引用命中率、可答题回答率、无答案拒答率、平均 QA 延迟、Token 和估算成本。费用依赖模型的 usage 和 `GOCLIP_QA_USD_PER_MILLION`。引用命中不等于事实正确，需人工复核原句和结论。请用自己的真实样本再做结论。

## 视频分析和多模态检索

- 在 Windows 虚拟环境运行 `python -m pip install -r requirements-ocr.txt` 即可开启本地中英文 RapidOCR；Docker 镜像已包含依赖。`GOCLIP_OCR=0` 可关闭，`GOCLIP_OCR_FRAMES` 默认 20，最大 100。只处理新上传的视频，旧字幕仍可读取，旧视频需要重新上传才能生成画面证据。FFmpeg 按场景变化和间隔抽帧，dHash 去重后识别；帧时间为采样位置，结束时间为估算值，短暂弹出的文字可能漏检。
- 语音需配置 `GOCLIP_ASR_URL`、`GOCLIP_ASR_MODEL`、`GOCLIP_ASR_KEY`，兼容 Whisper `verbose_json`。每 600 秒独立转写，回填时间偏移、合并连续短句，与 OCR 并行。语音或画面识别失败时保留可用的另一路。
- 登录后点击「问视频」，选择自动、快速问答或深度分析。示例：`POST /api/v1/assistant/stream`，`{"text":"对比两个视频的 Redis 过期策略","mode":"analysis","scope":"watched","history":[]}`。`mode` 为 `auto`（默认，按问题措辞路由）、`quick` 或 `analysis`；`scope` 为 `all`（默认）、`watched`（仅 view）、`favorite`、`like`、`mine` 或私有集合 ID（各个人范围最多 60 条）。
- 单视频和跨视频问答共用片段检索：针对指代追问拼接上一问题，候选内 BM25 与可选 Qdrant 向量结果按 RRF 融合，再按短语和词项覆盖率重排，合并相邻命中及重叠的画面与语音证据。`sources` 包含 `source`、`start`、`end`、`segment_id` 和 `segment_ids`，时间单位为秒。
- 单视频、快速问答与深度分析生成结论均需要 `GOCLIP_QA_URL`、`GOCLIP_QA_MODEL`、`GOCLIP_QA_KEY` 对应的 OpenAI 兼容服务支持非流式 `response_format=json_object`。深度分析 SSE 先返回 `stage=plan/execute/critic`，最多 3 个检索短语，服务端核对引用 ID 和原文后由模型审查语义及目标覆盖。最多补检一次，最多 5 次 QA 调用，按 55 秒剩余预算发起模型调用。最后返回 `sources`、`verified`（是否通过完整性校验）及 `delta`。未配置模型、返回格式错误或证据不足时仅列出通过的部分或原文，避免把草稿作为结论输出。分析随当前请求执行，断线后可在 15 分钟内重新提交相同请求复用规划与草稿，引用会重新检索和审查。

### 引用核验

单视频 `/api/v1/videos/{vid}/ask` 响应及跨视频 SSE 的 `sources` 事件都包含 `verification`：`verified` 完整通过，`partial` 只返回获支持的部分，`excerpts` 仅列原文，`empty` 未找到证据。`claims[].citation` 为 `sources` 中从 1 开始的编号，`quote` 为对应原文摘录。点击编号可回到原始语音或画面时间。检索时合并相邻片段，核验时分回原始片段，不允许跨片段拼接引文。服务端验证片段、时间范围（有已知时长时检查上限）和逐字匹配，语义支持与完整性由模型判断，不能证明视频本身的内容正确。

## 播放、检索与问答

上传后默认生成 MP4 和双档 HLS（长边上限 640/1280，不放大原片，目标 650/2100 kbps，4 秒切片），失败回退到 MP4。`GOCLIP_HLS=0` 可关闭额外转码。旧视频仍用原来的地址。浏览器优先原生 HLS，必要时按需加载 jsDelivr 的 hls.js 1.6.13。观看进度按账号和视频保存在浏览器，播放时预取下一条的清单或 MP4 前 64 KiB。

迁移会为旧库增加热度生成列、HLS 地址和索引。大表请先备份并预留 DDL 时间，已有素材执行一次 `python -m goclip.feed` 补建标题、标签和摘要索引。新发布视频也索引转写和画面文字。关键词按英文单词、中文双字匹配，按 500 词分批写入，结合最近 50 条的子串检索；通用候选在进程内最多复用 3 秒。登录后 `GET /api/v1/library/{discover|following|mine|like|favorite|history}` 返回 20 条和下一页 cursor，按时间和 ID 翻页。

`POST /api/v1/assistant/stream` 使用 Bearer 登录，JSON 示例 `{"text":"Redis 的用途？","history":[]}`，支持最近三次问题。快速问答跳过规划，通常调用两次模型（生成与审查），最多补检一轮。SSE 可先返回进度 stage，校验完成后发送 sources，再按结论发送 delta。仅检索已发布视频；没有模型时展示相关片段。单视频和快速问答只缓存首轮完整通过的结论 300 秒，缓存键包含账号、范围、改写后的问题、模型和原始证据。Redis 共享并发与分钟额度，提供商连续失败三次暂停 30 秒；Redis 配置后故障时暂停模型调用。`/metrics` 的模型指标按进程统计，依赖提供商返回 usage，`GOCLIP_QA_USD_PER_MILLION` 为每百万 token 的美元估价，默认 0，不能替代真实账单。

`docker compose -f deployments/docker-compose.yml --profile gateway up --build` 可通过本机 8088 访问 Nginx 代理。CI 运行 Python、JS、Compose 检查并构建镜像。

## 混合负载实验

```powershell
.\.venv\Scripts\python -m pip install psutil
docker compose -p goclip_lab_py -f deployments/lab.yml up -d --wait
.\.venv\Scripts\python scripts/seed.py
.\.venv\Scripts\python scripts/mixed.py --output soak
docker compose -p goclip_lab_py -f deployments/lab.yml down
```

也可在安装 psutil 后执行 `python scripts/soak.py` 自动启动、造数、压测并关闭专用实验栈。

10 万合成账号、10 万视频元数据、100 万观看事件。响应后再发下一次请求，推荐/搜索/点赞/评论/上传权重 45/25/20/9/1，写操作中点赞和评论有 60% 指向同一视频，上传真实 2 秒 MP4。默认每档 360 秒，共 30 分钟发压，另计建连与收尾。每档结束生成 `.goclip/bench/soak.json` 与同名 HTML。主机 CPU、内存包含压测端；数据库连接获取耗时包括 pre-ping，任务积压来自 python_jobs；吞吐包含失败请求，错误包含客户端读错误。上传成功表示受理，不能代表处理成功。

[交互报告](docs/mixed-short.html) · [短测数据](docs/mixed-short.json)：每档 15 秒；前三档连续，后两档因监控连接断开而另起进程补测。查询计划显示热榜走 by_heat 倒序索引、关键词走 by_term。单机客户端与服务端争用资源，延迟较高，不能据此承诺生产容量。

| 并发 | 请求数 | 请求/秒 | 推荐 P95 ms | 错误数 |
|---:|---:|---:|---:|---:|
| 50 | 750 | 48.05 | 2844.0 | 0 |
| 100 | 807 | 50.15 | 4672.0 | 1 |
| 200 | 826 | 48.28 | 8609.0 | 3 |
| 300 | 889 | 47.1 | 8985.0 | 6 |
| 500 | 1024 | 51.52 | 9047.0 | 22 |
