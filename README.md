# GoClip - AI Native Short Video Platform

GoClip is a Go MVP for an interview-ready short video platform. It keeps the core architecture small while supporting MySQL persistence, Redis engagement caching and RabbitMQ-backed video processing.

## What is included

- Browser console at `http://localhost:8080`
- User creation
- Video creation and lifecycle status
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

Run the full local stack with API, worker, MySQL, Redis, RabbitMQ and migration:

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

Create a video:

```bash
curl -X POST http://localhost:8080/api/v1/videos \
  -H "Content-Type: application/json" \
  -d "{\"author_id\":\"user_xxx\",\"title\":\"Go microservice recommendation demo\",\"description\":\"短视频 推荐 AI agent\",\"object_key\":\"videos/demo.mp4\"}"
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
- Publishing a video metadata record
- Watching the simulated AI pipeline result
- Viewing recommendation feed items
- Sending view, like, favorite and finish-watch interactions
- Inspecting moderation risk, AI tags and summary
