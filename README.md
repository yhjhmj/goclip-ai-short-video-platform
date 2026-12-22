# GoClip · Python / FastAPI

在项目根目录使用 Python 3.11+ 和 FFmpeg。本机已准备好 .venv 和 FFmpeg，直接执行最后一行即可。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn goclip.main:app --port 8080
```

网页 http://localhost:8080 ，交互文档 /docs，指标 /metrics 。前端继续使用 internal/httpapi/web。首次切换请退出旧账号重新登录。默认 .goclip/ 保存 SQLite、会话签名密钥和媒体文件；GOCLIP_DATA_DIR 可指定持久目录，GOCLIP_FFMPEG 可覆盖二进制路径。不要提交数据目录。

`docker compose -f deployments/docker-compose.yml up --build` 使用 Python API + 独立转码 Worker。GOCLIP_DATABASE_URL 支持 mysql+pymysql，或沿用 GOCLIP_MYSQL_DSN；支持 GOCLIP_REDIS_ADDR、GOCLIP_MINIO_ENDPOINT、GOCLIP_MINIO_ACCESS_KEY、GOCLIP_MINIO_SECRET_KEY、GOCLIP_MINIO_BUCKET、GOCLIP_MINIO_USE_SSL、GOCLIP_RABBITMQ_URL。多实例请统一设置 GOCLIP_JWT_SECRET，使用共享 MySQL 和 MinIO。切换前等待 Go 旧队列清空，备份数据库；Python 使用独立 python_jobs 和 goclip.python.videos 队列，旧库需已有当前 schema 的完整字段。旧密码兼容验证，新注册使用 Argon2，旧版 Go 无法登录新注册账号。本地原 Go 内存数据不会自动导入。

可选模型：配置 GOCLIP_VISION、GOCLIP_ASR、GOCLIP_QA、GOCLIP_EMBED 各自的 _URL（完整接口地址）、_MODEL 和 _KEY；向量检索还需要 GOCLIP_QDRANT_URL，可选 GOCLIP_QDRANT_KEY。AI 调用在配置 Redis 时跨 API 和 Worker 共享额度，否则按进程限制 GOCLIP_AI_CONCURRENCY、GOCLIP_AI_RPM。无模型时按标签和文本检索，问答需已有字幕。

测试：安装 pytest 后运行 `python -m pytest test_python.py`。保留 [原 Go 说明](docs/go-legacy.md) 和 `docker compose -f deployments/docker-compose.go.yml up --build` 作为回退入口。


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

测试使用 127.0.0.1 端口 15433–15435 和 18571，实验数据库独立。本机可加 `--before` 使用 .goclip/baseline 中保存的改动前副本；该副本不随仓库提交。


## 播放、检索与问答

上传后默认生成 MP4 和双档 HLS（长边上限 640/1280，不放大原片，目标 650/2100 kbps，4 秒切片），失败回退到 MP4。`GOCLIP_HLS=0` 可关闭额外转码。旧视频仍用原来的地址。浏览器优先原生 HLS，必要时按需加载 jsDelivr 的 hls.js 1.6.13。观看进度按账号和视频保存在浏览器，播放时预取下一条的清单或 MP4 前 64 KiB。

启动时为旧库增加热度生成列、HLS 地址和索引。大表请先备份并预留 DDL 时间，已有素材执行一次 `python -m goclip.feed` 补建标题、标签和摘要索引。新发布视频也索引字幕。关键词按英文单词、中文双字匹配，每条最多 512 个词，结合最近 50 条的子串检索；通用候选在进程内最多复用 3 秒。登录后 `GET /api/v1/library/{discover|following|mine|like|favorite|history}` 返回 20 条和下一页 cursor，按时间和 ID 翻页。

`POST /api/v1/assistant/stream` 使用 Bearer 登录，JSON 示例 `{"text":"Redis 的用途？","history":[]}`，支持最近三次问题。先发送 sources，再以 SSE 发送 delta。仅检索已发布视频；没有模型时展示相关字幕，无字幕时明确提示。模型需支持 OpenAI 风格流式输出；相同账号、问题、历史和证据的完整答案缓存 300 秒。Redis 共享并发与分钟额度，提供商连续失败三次暂停 30 秒；Redis 配置后故障时暂停模型调用。`/metrics` 的模型指标按进程统计，依赖提供商返回 usage，`GOCLIP_QA_USD_PER_MILLION` 为每百万 token 的美元估价，默认 0，不能替代真实账单。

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
