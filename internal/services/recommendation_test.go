package services

import (
	"testing"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

func TestRecommendFiltersSeenAndRanksByEngagement(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	now := time.Now()
	memoryStore.SaveVideo(domain.Video{
		ID:        "low",
		Status:    domain.VideoPublished,
		Title:     "low",
		CreatedAt: now,
		UpdatedAt: now,
	})
	memoryStore.SaveVideo(domain.Video{
		ID:        "high",
		Status:    domain.VideoPublished,
		Title:     "high",
		LikeCount: 10,
		CreatedAt: now.Add(-time.Minute),
		UpdatedAt: now,
	})
	memoryStore.SaveInteraction(domain.Interaction{
		ID:        "seen",
		UserID:    "u1",
		VideoID:   "high",
		Type:      domain.InteractionView,
		CreatedAt: now,
	})

	service := NewRecommendationService(memoryStore)
	got := service.Recommend("u1", 10)
	if len(got) != 1 || got[0].ID != "low" {
		t.Fatalf("expected only unseen low video, got %#v", got)
	}
}
