# GoClip - AI Native Short Video Platform

GoClip is a Go MVP for an interview-ready short video platform. The current code is intentionally dependency-light so it can run without downloading external packages.

## What is included

- Browser console at `http://localhost:8080`
- User creation
- Video creation and lifecycle status
- In-process event bus
- Simulated transcode worker
- Rule-based AI moderation service
- Local AI metadata agent for title, tags and summary
- Interaction collection
- Feed recommendation with filtering and engagement ranking

## Architecture

```text
Client -> API Gateway -> Video/User/Interaction/Feed services
Video uploaded -> Event bus -> Transcode -> AI moderation -> AI metadata -> Publish
User interactions -> Recommendation service -> Feed ranking
```

The services are wired in `internal/app/container.go`. Replace the in-memory store and event bus with MySQL, Redis, RabbitMQ/Kafka and Gorse as the project grows.

## Run

```bash
go run ./cmd/api
```

Open the browser UI:

```text
http://localhost:8080
```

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

1. Replace `store.MemoryStore` with MySQL repositories.
2. Replace `bus.Bus` with RabbitMQ or Kafka.
3. Add ffmpeg workers for real transcoding, cover extraction and key frame sampling.
4. Connect Gorse as the recommendation recall engine.
5. Replace local AI rules with a multimodal moderation and metadata service.
6. Add Redis counters, hot ranking and feed cache.
7. Add OpenTelemetry, Prometheus and Grafana.

## UI

The UI is embedded into the Go binary from `internal/httpapi/web`.

It supports:

- Creating a creator user
- Publishing a video metadata record
- Watching the simulated AI pipeline result
- Viewing recommendation feed items
- Sending view, like, favorite and finish-watch interactions
- Inspecting moderation risk, AI tags and summary
