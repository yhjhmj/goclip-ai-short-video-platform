package services

import (
	"testing"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

func TestPublishRejectsUnreviewedVideo(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	service := NewVideoService(memoryStore, NewMemoryEventQueue(), RuleBasedModeration{}, LocalMetadataAgent{})
	now := time.Now()
	if err := memoryStore.SaveVideo(domain.Video{
		ID:        "v1",
		Status:    domain.VideoUploaded,
		CreatedAt: now,
		UpdatedAt: now,
	}); err != nil {
		t.Fatalf("save video: %v", err)
	}

	if _, err := service.Publish("v1"); err == nil {
		t.Fatal("expected unreviewed video publish to be rejected")
	}

	got, err := memoryStore.GetVideo("v1")
	if err != nil {
		t.Fatalf("get video: %v", err)
	}
	if got.Status != domain.VideoUploaded {
		t.Fatalf("expected status to remain uploaded, got %s", got.Status)
	}
}
