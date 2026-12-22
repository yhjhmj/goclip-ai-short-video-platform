# GoClip - AI Native Short Video Platform

GoClip is a Go MVP for an interview-ready short video platform. It keeps the core architecture small while supporting MySQL persistence, Redis engagement caching and RabbitMQ-backed video processing.

## What is included

- Browser console at `http://localhost:8080`
- User creation
- Video upload and lifecycle status
- MinIO-backed source video storage with generated cover and preview assets
- RabbitMQ-backed video processing queue with in-memory fallback
- Simulated transcode worker
- Rule-based AI moderation service
- Local AI metadata agent for title, tags and summary
- Redis engagement counters with in-memory fallback
- Feed recommendation with filtering and cached engagement ranking

## Architecture

```mermaid
flowchart LR
  Client[Browser or API client] --> API[HTTP API]
  API --> Users[User service]
  API --> Videos[Video service]
  API --> Interactions[Interaction service]
  API --> Feed[Recommendation service]
  Users --> Store[(Store interface)]
  Videos --> Store
  Interactions --> Store
  Feed --> Store
  Store --> Memory[MemoryStore]
  Store --> MySQL[(MySQLStore)]
  Videos --> Queue[EventQueue]
  Queue --> MQ[(RabbitMQ)]
  Queue --> MemQueue[Memory queue]
  MQ --> Worker[Pipeline worker]
  MemQueue --> Worker
  Worker --> Store
  Interactions --> Redis[(Redis engagement cache)]
  Feed --> Redis
  API --> Media[Media storage]
  Media --> MinIO[(MinIO)]
  Media --> MemMedia[Memory storage]
```

The services are wired in `internal/app/container.go`. Business services depend on small interfaces, so the app can run with memory-backed dependencies by default or switch to MySQL, Redis and RabbitMQ through configuration.

## Configuration

Configuration is read from environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `GOCLIP_ADDR` | `:8080` | API listen address |
| `GOCLIP_MYSQL_DSN` | empty | Enables MySQL persistence when set |
| `GOCLIP_REDIS_ADDR` | empty | Enables Redis engagement counters when set |
| `GOCLIP_RABBITMQ_URL` | empty | Enables RabbitMQ video task queue when set |
| `GOCLIP_MINIO_ENDPOINT` | empty | Enables MinIO object storage when set |
| `GOCLIP_MINIO_ACCESS_KEY` | `goclip` | MinIO access key |
| `GOCLIP_MINIO_SECRET_KEY` | `goclip123` | MinIO secret key |
| `GOCLIP_MINIO_BUCKET` | `goclip-media` | Object bucket |
| `GOCLIP_MINIO_USE_SSL` | `false` | Use HTTPS for MinIO |
| `GOCLIP_SCHEMA_PATH` | `deployments/schema.sql` | Schema path used by `cmd/migrate` |

`configs/app.example.yaml` documents the same settings for deployment planning, while the runtime stays dependency-light by reading environment variables directly.

## Run

```bash
go run ./cmd/api
```

Open the browser UI:

```text
http://localhost:8080
```

## Docker Compose

Run the full local stack with API, worker, MySQL, Redis, RabbitMQ, MinIO and migration:

```bash
docker compose -f deployments/docker-compose.yml up --build
```

If Docker Hub is slow or unavailable, use a mirror prefix:

```bash
DOCKERHUB_REGISTRY=docker.m.daocloud.io docker compose -f deployments/docker-compose.yml up --build
```

On Windows cmd:

```cmd
set DOCKERHUB_REGISTRY=docker.m.daocloud.io
docker compose -f deployments/docker-compose.yml up --build
```

The Docker build uses `GOPROXY=https://goproxy.cn,direct` by default to make Go module downloads more reliable in mainland China. Override it with `--build-arg GOPROXY=...` if needed.

Or use Make:

```bash
make docker-up
```

The API will be available at:

```text
http://localhost:8080
```

MinIO is available at:

```text
API endpoint: http://localhost:9000
Console: http://localhost:9001
Username: goclip
Password: goclip123
```

Stop the stack:

```bash
make docker-down
```

## MySQL

The app uses the in-memory store by default. To persist data in MySQL, start the compose database and provide a DSN:

```bash
docker compose -f deployments/docker-compose.yml up -d mysql
```

```bash
GOCLIP_MYSQL_DSN="root:goclip@tcp(127.0.0.1:3306)/goclip?parseTime=true&charset=utf8mb4&loc=Local" go run ./cmd/api
```

The schema is in `deployments/schema.sql` and is mounted into the MySQL container on first initialization. You can also run it manually:

```bash
GOCLIP_MYSQL_DSN="root:goclip@tcp(127.0.0.1:3306)/goclip?parseTime=true&charset=utf8mb4&loc=Local" go run ./cmd/migrate
```

## Redis and RabbitMQ

Redis and RabbitMQ are optional in local development. If their environment variables are empty, GoClip uses in-memory implementations.

```bash
GOCLIP_REDIS_ADDR="127.0.0.1:6379" \
GOCLIP_RABBITMQ_URL="amqp://guest:guest@127.0.0.1:5672/" \
GOCLIP_MYSQL_DSN="root:goclip@tcp(127.0.0.1:3306)/goclip?parseTime=true&charset=utf8mb4&loc=Local" \
go run ./cmd/api
```

Run the worker separately when RabbitMQ is enabled:

```bash
GOCLIP_RABBITMQ_URL="amqp://guest:guest@127.0.0.1:5672/" \
GOCLIP_MYSQL_DSN="root:goclip@tcp(127.0.0.1:3306)/goclip?parseTime=true&charset=utf8mb4&loc=Local" \
go run ./cmd/worker
```

## API Documentation

OpenAPI documentation is available at:

```text
docs/openapi.yaml
```

You can import it into Swagger UI, Apifox, Postman or other OpenAPI-compatible tools.

Health check:

```bash
curl http://localhost:8080/healthz
```

Create a user:

```bash
curl -X POST http://localhost:8080/api/v1/users \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"alice\"}"
```

Upload a video:

```bash
curl -X POST http://localhost:8080/api/v1/videos \
  -F "author_id=user_xxx" \
  -F "title=Go microservice recommendation demo" \
  -F "description=Short video recommendation AI agent" \
  -F "video=@demo.mp4"
```

Get feed:

```bash
curl "http://localhost:8080/api/v1/feed?user_id=user_xxx&limit=10"
```

## Next milestones

1. Add ffmpeg workers for real transcoding, cover extraction and key frame sampling.
2. Add periodic Redis-to-MySQL counter flush jobs.
3. Connect Gorse as the recommendation recall engine.
4. Replace local AI rules with a multimodal moderation and metadata service.
5. Add OpenTelemetry, Prometheus and Grafana.

## UI

The UI is embedded into the Go binary from `internal/httpapi/web`.

It supports:

- Creating a creator user
- Uploading a video file
- Viewing generated cover and preview assets
- Watching the simulated AI pipeline result
- Viewing recommendation feed items
- Sending view, like, favorite and finish-watch interactions
- Inspecting moderation risk, AI tags and summary

### 视频问答与字幕定位

在启动前配置环境变量。Compose 下可在 deployments/.env 设置，运行 `go run ./cmd/api` 时需在当前终端设置环境变量。仅对新上传的带音轨视频转写。

- Worker：`GOCLIP_ASR_URL` 设为完整的 `/v1/audio/transcriptions` 地址，`GOCLIP_ASR_MODEL` 默认 `whisper-1`，`GOCLIP_ASR_KEY` 为对应密钥。需要支持 `verbose_json` 的分段时间戳。音频超过 24 MB、无音轨或服务不可用时不阻止发布。
- API：`GOCLIP_QA_URL` 设为完整的 `/v1/chat/completions` 地址，另设 `GOCLIP_QA_MODEL` 和 `GOCLIP_QA_KEY`。未配置或调用失败时直接展示匹配字幕。未配置 ASR 时不会自动生成字幕。
- 登录后选中已发布视频，在视频问答框输入问题，点击字幕跳到对应时间。接口为 `POST /api/v1/videos/{id}/ask`，请求 `{"question":"如何处理缓存穿透？"}`。检索范围是当前视频，按中文双字和英文单词匹配，最多返回四段。时间来自转写片段。

### 内容索引、搜索与推荐

在 deployments/.env 设置 GOCLIP_EMBED_URL（完整 OpenAI 兼容 /v1/embeddings 入口）、GOCLIP_EMBED_MODEL、GOCLIP_EMBED_KEY。运行 `docker compose -f deployments/docker-compose.yml up --build`。本地 Go 进程需在终端设置相同变量及 GOCLIP_QDRANT_URL=http://localhost:6333 ，可选 GOCLIP_QDRANT_KEY。Compose 提供持久化 Qdrant。MySQL 标签召回需要 8.0.17+。

新发布视频按模型名分集合写入标题、描述、摘要、标签和已有字幕的向量。索引失败记录日志，不回滚发布；历史数据不会自动补建。GET /api/v1/search?q=缓存 检索元数据和字幕，再补充最新 500 条中的文字匹配。问答仅使用本视频字幕。推荐合并近期、热门、兴趣标签及相似内容，过滤已看、跳过及高风险视频。无向量配置或服务异常时保留本地检索和非向量推荐。
