package store

import (
	"testing"
	"time"

	"goclip/internal/domain"
)

func TestSaveVideoPreservesEngagementCounters(t *testing.T) {
	memoryStore := NewMemoryStore()
	now := time.Now()
	if err := memoryStore.SaveVideo(domain.Video{
		ID:        "v1",
		Status:    domain.VideoPublished,
		CreatedAt: now,
		UpdatedAt: now,
	}); err != nil {
		t.Fatalf("save video: %v", err)
	}
	if err := memoryStore.SaveInteraction(domain.Interaction{
		ID:        "i1",
		UserID:    "u1",
		VideoID:   "v1",
		Type:      domain.InteractionLike,
		CreatedAt: now,
	}); err != nil {
		t.Fatalf("save interaction: %v", err)
	}

	if err := memoryStore.SaveVideo(domain.Video{
		ID:        "v1",
		Status:    domain.VideoAIReviewing,
		CreatedAt: now,
		UpdatedAt: now.Add(time.Second),
	}); err != nil {
		t.Fatalf("save video update: %v", err)
	}

	got, err := memoryStore.GetVideo("v1")
	if err != nil {
		t.Fatalf("get video: %v", err)
	}
	if got.LikeCount != 1 {
		t.Fatalf("expected like count to be preserved, got %d", got.LikeCount)
	}
}

func TestSaveInteractionRejectsMissingVideo(t *testing.T) {
	memoryStore := NewMemoryStore()
	err := memoryStore.SaveInteraction(domain.Interaction{
		ID:      "i1",
		UserID:  "u1",
		VideoID: "missing",
		Type:    domain.InteractionLike,
	})
	if err == nil {
		t.Fatal("expected missing video to be rejected")
	}
	if _, err := memoryStore.GetVideo("missing"); err == nil {
		t.Fatal("expected missing video to remain absent")
	}
}
