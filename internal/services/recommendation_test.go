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
	if err := memoryStore.SaveVideo(domain.Video{
		ID:        "low",
		Status:    domain.VideoPublished,
		Title:     "low",
		CreatedAt: now,
		UpdatedAt: now,
	}); err != nil {
		t.Fatalf("save low video: %v", err)
	}
	if err := memoryStore.SaveVideo(domain.Video{
		ID:        "high",
		Status:    domain.VideoPublished,
		Title:     "high",
		LikeCount: 10,
		CreatedAt: now.Add(-time.Minute),
		UpdatedAt: now,
	}); err != nil {
		t.Fatalf("save high video: %v", err)
	}
	if err := memoryStore.SaveInteraction(domain.Interaction{
		ID:        "seen",
		UserID:    "u1",
		VideoID:   "high",
		Type:      domain.InteractionView,
		CreatedAt: now,
	}); err != nil {
		t.Fatalf("save interaction: %v", err)
	}

	service := NewRecommendationService(memoryStore, NewMemoryEngagementCache())
	got, err := service.Recommend("u1", 10)
	if err != nil {
		t.Fatalf("recommend: %v", err)
	}
	if len(got) != 1 || got[0].ID != "low" {
		t.Fatalf("expected only unseen low video, got %#v", got)
	}
}
