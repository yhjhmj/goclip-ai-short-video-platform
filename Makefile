.PHONY: run test migrate docker-up docker-down

run:
	go run ./cmd/api

test:
	go test ./...

migrate:
	go run ./cmd/migrate

docker-up:
	docker compose -f deployments/docker-compose.yml up --build

docker-down:
	docker compose -f deployments/docker-compose.yml down
