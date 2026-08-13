package services

import (
	"strings"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type UserService struct {
	store store.Store
}

func NewUserService(store store.Store) *UserService {
	return &UserService{store: store}
}

func (s *UserService) Create(name string) (domain.User, error) {
	name = strings.TrimSpace(name)
	if name == "" {
		name = "creator"
	}
	user := domain.User{
		ID:        newID("user"),
		Name:      name,
		CreatedAt: time.Now(),
	}
	if err := s.store.SaveUser(user); err != nil {
		return domain.User{}, err
	}
	return user, nil
}
