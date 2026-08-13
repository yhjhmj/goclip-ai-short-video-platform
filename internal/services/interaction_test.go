package services

import (
	"testing"
	"time"

	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
)

func TestInteractionCreateValidatesReferencesAndType(t *testing.T) {
	memoryStore := store.NewMemoryStore()
	service := NewInteractionService(memoryStore, bus.New(), NewMemoryEngagementCache())

	if _, err := service.Create("missing-user", "missing-video", domain.InteractionLike); err == nil {
		t.Fatal("expected missing user to be rejected")
	}

	now := time.Now()
	if err := memoryStore.SaveUser(domain.User{ID: "u1", Name: "alice", CreatedAt: now}); err != nil {
		t.Fatalf("save user: %v", err)
	}
	if err := memoryStore.SaveVideo(domain.Video{ID: "v1", Status: domain.VideoPublished, CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatalf("save video: %v", err)
	}

	if _, err := service.Create("u1", "v1", domain.InteractionType("unknown")); err == nil {
		t.Fatal("expected invalid interaction type to be rejected")
	}

	if _, err := service.Create("u1", "missing-video", domain.InteractionLike); err == nil {
		t.Fatal("expected missing video to be rejected")
	}

	interaction, err := service.Create("u1", "v1", domain.InteractionLike)
	if err != nil {
		t.Fatalf("expected valid interaction: %v", err)
	}
	if interaction.VideoID != "v1" || interaction.UserID != "u1" {
		t.Fatalf("unexpected interaction: %#v", interaction)
	}
}
