package services

import (
	"time"

	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
)

type InteractionService struct {
	store *store.MemoryStore
	bus   *bus.Bus
}

func NewInteractionService(store *store.MemoryStore, bus *bus.Bus) *InteractionService {
	return &InteractionService{store: store, bus: bus}
}

func (s *InteractionService) Create(userID, videoID string, typ domain.InteractionType) domain.Interaction {
	interaction := domain.Interaction{
		ID:        newID("event"),
		UserID:    userID,
		VideoID:   videoID,
		Type:      typ,
		CreatedAt: time.Now(),
	}
	s.store.SaveInteraction(interaction)
	s.bus.Publish(domain.Event{
		Type:    domain.EventInteractionMade,
		Payload: domain.InteractionPayload{Interaction: interaction},
	})
	return interaction
}
