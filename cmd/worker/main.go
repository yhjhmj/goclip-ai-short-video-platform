package main

import (
	"context"
	"log"
	"time"

	"goclip/internal/app"
	"goclip/internal/config"
	"goclip/internal/domain"
)

func main() {
	cfg := config.Load()
	if cfg.RabbitMQ.URL == "" {
		log.Fatal("GOCLIP_RABBITMQ_URL is required for the standalone worker")
	}
	container, err := app.NewContainerWithConfig(cfg)
	if err != nil {
		log.Fatal(err)
	}
	defer container.Close()

	log.Println("goclip worker booted; consuming", domain.EventVideoUploaded)
	for {
		if err := container.PipelineWorker.ProcessNext(context.Background()); err != nil {
			log.Println("worker process error:", err)
			time.Sleep(time.Second)
		}
	}
}
