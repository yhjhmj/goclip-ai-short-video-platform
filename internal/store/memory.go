package store

import (
	"errors"
	"sort"
	"sync"

	"goclip/internal/domain"
)

var ErrNotFound = errors.New("not found")

type MemoryStore struct {
	edges        map[[2]string]bool
	threads      map[string][]Comment
	reactions    map[[3]string]bool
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

func (s *MemoryStore) SaveUser(user domain.User) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.users[user.ID] = user
	return nil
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

func (s *MemoryStore) GetUserByName(name string) (domain.User, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	for _, user := range s.users {
		if user.Name == name {
			return user, nil
		}
	}
	return domain.User{}, ErrNotFound
}

func (s *MemoryStore) SaveVideo(video domain.Video) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if existing, ok := s.videos[video.ID]; ok {
		video.LikeCount = existing.LikeCount
		video.CommentCount = existing.CommentCount
		video.FavoriteCount = existing.FavoriteCount
		video.PlayCount = existing.PlayCount
		video.CompletionRate = existing.CompletionRate
	}
	s.videos[video.ID] = video
	return nil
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

func (s *MemoryStore) ListPublishedVideos() ([]domain.Video, error) {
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
	return videos, nil
}

func (s *MemoryStore) SaveInteraction(interaction domain.Interaction) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	video, ok := s.videos[interaction.VideoID]
	if !ok {
		return ErrNotFound
	}
	if interaction.Type == domain.InteractionLike || interaction.Type == domain.InteractionFavorite {
		if s.reactions == nil {
			s.reactions = map[[3]string]bool{}
		}
		key := [3]string{interaction.UserID, interaction.VideoID, string(interaction.Type)}
		if s.reactions[key] {
			return ErrRepeated
		}
		s.reactions[key] = true
	}
	s.interactions = append(s.interactions, interaction)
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
	return nil
}

func (s *MemoryStore) ListInteractionsByUser(userID string) ([]domain.Interaction, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	items := make([]domain.Interaction, 0)
	for _, interaction := range s.interactions {
		if interaction.UserID == userID {
			items = append(items, interaction)
		}
	}
	return items, nil
}
