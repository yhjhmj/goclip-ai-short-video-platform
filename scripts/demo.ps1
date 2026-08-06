$ErrorActionPreference = "Stop"

Write-Host "Start API in another terminal first:"
Write-Host "  go run ./cmd/api"
Write-Host ""

$user = Invoke-RestMethod -Method Post -Uri "http://localhost:8080/api/v1/users" -ContentType "application/json" -Body '{"name":"alice"}'
Write-Host "created user:" $user.id

$payload = @{
  author_id = $user.id
  title = "Go microservice recommendation demo"
  description = "短视频 推荐 AI agent"
  object_key = "videos/demo.mp4"
} | ConvertTo-Json

$video = Invoke-RestMethod -Method Post -Uri "http://localhost:8080/api/v1/videos" -ContentType "application/json" -Body $payload
Write-Host "created video:" $video.id

Start-Sleep -Seconds 1

$detail = Invoke-RestMethod -Method Get -Uri "http://localhost:8080/api/v1/videos/$($video.id)"
Write-Host "video status:" $detail.status
Write-Host "tags:" ($detail.tags -join ",")

$feed = Invoke-RestMethod -Method Get -Uri "http://localhost:8080/api/v1/feed?user_id=$($user.id)&limit=10"
$feed | ConvertTo-Json -Depth 8

