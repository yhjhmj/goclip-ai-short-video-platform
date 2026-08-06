package services

import (
	"sort"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type RecommendationService struct {
	store *store.MemoryStore
}

func NewRecommendationService(store *store.MemoryStore) *RecommendationService {
	return &RecommendationService{store: store}
}

func (s *RecommendationService) Recommend(userID string, limit int) []domain.Video {
	if limit <= 0 || limit > 50 {
		limit = 20
	}
	videos := s.store.ListPublishedVideos()
	seen := map[string]bool{}
	for _, interaction := range s.store.ListInteractionsByUser(userID) {
		if interaction.Type == domain.InteractionView || interaction.Type == domain.InteractionFinish || interaction.Type == domain.InteractionSkip {
			seen[interaction.VideoID] = true
		}
	}
	filtered := videos[:0]
	for _, video := range videos {
		if !seen[video.ID] && video.RiskLevel != "HIGH" {
			filtered = append(filtered, video)
		}
	}
	sort.SliceStable(filtered, func(i, j int) bool {
		return score(filtered[i]) > score(filtered[j])
	})
	if len(filtered) > limit {
		filtered = filtered[:limit]
	}
	return filtered
}

func score(video domain.Video) float64 {
	return float64(video.LikeCount*3+video.FavoriteCount*4+video.CommentCount*2+video.PlayCount) + video.CompletionRate*10
}
