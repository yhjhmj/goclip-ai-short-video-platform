package services

import (
	"strings"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type UserService struct {
	store *store.MemoryStore
}

func NewUserService(store *store.MemoryStore) *UserService {
	return &UserService{store: store}
}

func (s *UserService) Create(name string) domain.User {
	name = strings.TrimSpace(name)
	if name == "" {
		name = "creator"
	}
	user := domain.User{
		ID:        newID("user"),
		Name:      name,
		CreatedAt: time.Now(),
	}
	s.store.SaveUser(user)
	return user
}
