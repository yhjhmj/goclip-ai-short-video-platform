package services

import (
	"context"
	"testing"
	"time"

	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
)

func TestInteractionRecordsEngagementCache(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	engagement := NewMemoryEngagementCache()
	service := NewInteractionService(memoryStore, bus.New(), engagement)
	now := time.Now()

	if err := memoryStore.SaveUser(domain.User{ID: "u1", Name: "alice", CreatedAt: now}); err != nil {
		t.Fatalf("save user: %v", err)
	}
	if err := memoryStore.SaveVideo(domain.Video{ID: "v1", Status: domain.VideoPublished, CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatalf("save video: %v", err)
	}

	if _, err := service.Create("u1", "v1", domain.InteractionLike); err != nil {
		t.Fatalf("create interaction: %v", err)
	}

	stats, err := engagement.VideoStats(context.Background(), "v1")
	if err != nil {
		t.Fatalf("video stats: %v", err)
	}
	if stats.LikeCount != 1 {
		t.Fatalf("expected cached like count 1, got %d", stats.LikeCount)
	}
}

func TestRecommendUsesCachedEngagementForRanking(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	engagement := NewMemoryEngagementCache()
	service := NewRecommendationService(memoryStore, engagement)
	now := time.Now()

	for _, video := range []domain.Video{
		{ID: "cold", Status: domain.VideoPublished, Title: "cold", CreatedAt: now, UpdatedAt: now},
		{ID: "hot", Status: domain.VideoPublished, Title: "hot", CreatedAt: now.Add(-time.Minute), UpdatedAt: now},
	} {
		if err := memoryStore.SaveVideo(video); err != nil {
			t.Fatalf("save video %s: %v", video.ID, err)
		}
	}
	if err := engagement.RecordInteraction(context.Background(), domain.Interaction{
		ID:        "i1",
		UserID:    "u1",
		VideoID:   "hot",
		Type:      domain.InteractionFavorite,
		CreatedAt: now,
	}); err != nil {
		t.Fatalf("record engagement: %v", err)
	}

	got, err := service.Recommend("u1", 10)
	if err != nil {
		t.Fatalf("recommend: %v", err)
	}
	if len(got) < 2 || got[0].ID != "hot" {
		t.Fatalf("expected cached engagement to rank hot first, got %#v", got)
	}
}
