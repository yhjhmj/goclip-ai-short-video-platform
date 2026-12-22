# API Examples

## Health

```bash
curl http://localhost:8080/healthz
```

## Create User

```bash
curl -X POST http://localhost:8080/api/v1/users \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"alice\"}"
```

## Upload Video

```bash
curl -X POST http://localhost:8080/api/v1/videos \
  -F "author_id=user_xxx" \
  -F "title=Go microservice recommendation demo" \
  -F "description=Short video recommendation AI agent" \
  -F "video=@demo.mp4"
```

The response includes `object_key`, `media_url`, `cover_url` and `preview_url`.
When `GOCLIP_MINIO_ENDPOINT` is set, objects are stored in MinIO. Otherwise the
API uses in-memory media storage for local development.

## Create Video Metadata (Legacy)

```bash
curl -X POST http://localhost:8080/api/v1/videos \
  -H "Content-Type: application/json" \
  -d "{\"author_id\":\"user_xxx\",\"title\":\"Go microservice recommendation demo\",\"description\":\"短视频 推荐 AI agent\",\"object_key\":\"videos/demo.mp4\"}"
```

## Get Video

```bash
curl http://localhost:8080/api/v1/videos/video_xxx
```

## Create Interaction

```bash
curl -X POST http://localhost:8080/api/v1/interactions \
  -H "Content-Type: application/json" \
  -d "{\"user_id\":\"user_xxx\",\"video_id\":\"video_xxx\",\"type\":\"like\"}"
```

## Feed

```bash
curl "http://localhost:8080/api/v1/feed?user_id=user_xxx&limit=10"
```
