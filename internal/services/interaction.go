package services

import (
	"context"
	"errors"
	"log"
	"time"

	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
)

type InteractionService struct {
	store      store.Store
	bus        *bus.Bus
	engagement EngagementCache
}

func NewInteractionService(store store.Store, bus *bus.Bus, engagement EngagementCache) *InteractionService {
	return &InteractionService{store: store, bus: bus, engagement: engagement}
}

func (s *InteractionService) Create(userID, videoID string, typ domain.InteractionType) (domain.Interaction, error) {
	if !validInteractionType(typ) {
		return domain.Interaction{}, errors.New("invalid interaction type")
	}
	if _, err := s.store.GetUser(userID); err != nil {
		return domain.Interaction{}, err
	}
	interaction := domain.Interaction{
		ID:        newID("event"),
		UserID:    userID,
		VideoID:   videoID,
		Type:      typ,
		CreatedAt: time.Now(),
	}
	if err := s.store.SaveInteraction(interaction); err != nil {
		if errors.Is(err, store.ErrRepeated) {
			interaction.ID = ""
			return interaction, nil
		}
		return domain.Interaction{}, err
	}
	if s.engagement != nil {
		ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
		defer cancel()
		if err := s.engagement.RecordInteraction(ctx, interaction); err != nil {
			log.Print("engagement cache: ", err)
		}
	}
	s.bus.Publish(domain.Event{
		Type:    domain.EventInteractionMade,
		Payload: domain.InteractionPayload{Interaction: interaction},
	})
	return interaction, nil
}

func validInteractionType(typ domain.InteractionType) bool {
	switch typ {
	case domain.InteractionView, domain.InteractionLike, domain.InteractionFavorite, domain.InteractionFinish, domain.InteractionSkip:
		return true
	default:
		return false
	}
}
