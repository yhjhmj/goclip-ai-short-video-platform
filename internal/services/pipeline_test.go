package services

import (
	"context"
	"testing"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

func TestVideoCreatePublishesUploadTaskWithoutInlinePipeline(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	queue := NewMemoryEventQueue()
	service := NewVideoService(memoryStore, queue, RuleBasedModeration{}, LocalMetadataAgent{})

	video, err := service.Create(CreateVideoInput{
		AuthorID:  "u1",
		Title:     "Go demo",
		ObjectKey: "videos/demo.mp4",
	})
	if err != nil {
		t.Fatalf("create video: %v", err)
	}

	got, err := memoryStore.GetVideo(video.ID)
	if err != nil {
		t.Fatalf("get video: %v", err)
	}
	if got.Status != domain.VideoUploaded {
		t.Fatalf("expected video to remain uploaded before worker consumes task, got %s", got.Status)
	}
	if queue.PublishedCount(domain.EventVideoUploaded) != 1 {
		t.Fatalf("expected one uploaded task, got %d", queue.PublishedCount(domain.EventVideoUploaded))
	}
}

func TestVideoWorkerConsumesUploadTaskAndPublishesVideo(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	queue := NewMemoryEventQueue()
	service := NewVideoService(memoryStore, queue, RuleBasedModeration{}, LocalMetadataAgent{})
	worker := NewVideoPipelineWorker(memoryStore, queue, RuleBasedModeration{}, LocalMetadataAgent{})

	video, err := service.Create(CreateVideoInput{
		AuthorID:  "u1",
		Title:     "Go demo",
		ObjectKey: "videos/demo.mp4",
	})
	if err != nil {
		t.Fatalf("create video: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	if err := worker.ProcessNext(ctx); err != nil {
		t.Fatalf("process task: %v", err)
	}

	got, err := memoryStore.GetVideo(video.ID)
	if err != nil {
		t.Fatalf("get video: %v", err)
	}
	if got.Status != domain.VideoPublished {
		t.Fatalf("expected published video, got %s", got.Status)
	}
}
