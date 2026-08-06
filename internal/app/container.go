package app

import (
	"goclip/internal/bus"
	"goclip/internal/services"
	"goclip/internal/store"
)

type Container struct {
	Store           *store.MemoryStore
	Bus             *bus.Bus
	Users           *services.UserService
	Videos          *services.VideoService
	Interactions    *services.InteractionService
	Recommendations *services.RecommendationService
}

func NewContainer() *Container {
	memoryStore := store.NewMemoryStore()
	eventBus := bus.New()
	return &Container{
		Store:           memoryStore,
		Bus:             eventBus,
		Users:           services.NewUserService(memoryStore),
		Videos:          services.NewVideoService(memoryStore, eventBus, services.RuleBasedModeration{}, services.LocalMetadataAgent{}),
		Interactions:    services.NewInteractionService(memoryStore, eventBus),
		Recommendations: services.NewRecommendationService(memoryStore),
	}
}
