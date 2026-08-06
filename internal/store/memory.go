package store

import (
	"errors"
	"sort"
	"sync"

	"goclip/internal/domain"
)

var ErrNotFound = errors.New("not found")

type MemoryStore struct {
	mu           sync.RWMutex
	users        map[string]domain.User
	videos       map[string]domain.Video
	interactions []domain.Interaction
}

func NewMemoryStore() *MemoryStore {
	return &MemoryStore{
		users:  make(map[string]domain.User),
		videos: make(map[string]domain.Video),
	}
}

func (s *MemoryStore) SaveUser(user domain.User) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.users[user.ID] = user
}

func (s *MemoryStore) GetUser(id string) (domain.User, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	user, ok := s.users[id]
	if !ok {
		return domain.User{}, ErrNotFound
	}
	return user, nil
}

func (s *MemoryStore) SaveVideo(video domain.Video) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.videos[video.ID] = video
}

func (s *MemoryStore) GetVideo(id string) (domain.Video, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	video, ok := s.videos[id]
	if !ok {
		return domain.Video{}, ErrNotFound
	}
	return video, nil
}

func (s *MemoryStore) ListPublishedVideos() []domain.Video {
	s.mu.RLock()
	defer s.mu.RUnlock()
	videos := make([]domain.Video, 0, len(s.videos))
	for _, video := range s.videos {
		if video.Status == domain.VideoPublished {
			videos = append(videos, video)
		}
	}
	sort.Slice(videos, func(i, j int) bool {
		return videos[i].CreatedAt.After(videos[j].CreatedAt)
	})
	return videos
}

func (s *MemoryStore) SaveInteraction(interaction domain.Interaction) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.interactions = append(s.interactions, interaction)
	video := s.videos[interaction.VideoID]
	switch interaction.Type {
	case domain.InteractionView:
		video.PlayCount++
	case domain.InteractionLike:
		video.LikeCount++
	case domain.InteractionFavorite:
		video.FavoriteCount++
	case domain.InteractionFinish:
		video.CompletionRate = (video.CompletionRate + 1) / 2
	case domain.InteractionSkip:
		video.CompletionRate = video.CompletionRate / 2
	}
	s.videos[interaction.VideoID] = video
}

func (s *MemoryStore) ListInteractionsByUser(userID string) []domain.Interaction {
	s.mu.RLock()
	defer s.mu.RUnlock()
	items := make([]domain.Interaction, 0)
	for _, interaction := range s.interactions {
		if interaction.UserID == userID {
			items = append(items, interaction)
		}
	}
	return items
}
