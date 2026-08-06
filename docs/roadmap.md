# Roadmap

## Phase 1: Runnable MVP

- Standard library HTTP API
- In-memory repositories
- In-process event bus
- Video status lifecycle
- Local AI moderation and metadata agent
- Basic recommendation ranking

## Phase 2: Real Infrastructure

- MySQL repositories
- Redis counters and hot ranking
- RabbitMQ or Kafka events
- MinIO object storage
- ffmpeg transcode worker

## Phase 3: Recommendation Service

- Integrate Gorse for collaborative recommendation
- Send view, like, favorite, finish and skip feedback
- Add candidate filtering, ranking and reranking
- Add cold start rules and creator diversity

## Phase 4: AI Native Content Pipeline

- Video key frame extraction
- Text, image and video moderation
- Title, tag and summary generation
- AI risk score affects feed ranking
- Manual review queue

## Phase 5: Production Readiness

- JWT authentication
- Rate limiting
- OpenTelemetry tracing
- Prometheus and Grafana dashboards
- Docker Compose one-command startup
- Load test report

