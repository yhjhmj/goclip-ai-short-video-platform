package services

import (
	"context"
	"sort"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type RecommendationService struct {
	store      store.Store
	engagement EngagementCache
}

func NewRecommendationService(store store.Store, engagement EngagementCache) *RecommendationService {
	return &RecommendationService{store: store, engagement: engagement}
}

func (s *RecommendationService) Recommend(userID string, limit int) ([]domain.Video, error) {
	if limit <= 0 || limit > 50 {
		limit = 20
	}
	videos, err := s.store.ListPublishedVideos()
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	interactions, err := s.store.ListInteractionsByUser(userID)
	if err != nil {
		return nil, err
	}
	for _, interaction := range interactions {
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
		left := score(filtered[i])
		right := score(filtered[j])
		if s.engagement != nil {
			if stats, err := s.engagement.VideoStats(context.Background(), filtered[i].ID); err == nil {
				left = scoreWithEngagement(filtered[i], stats)
			}
			if stats, err := s.engagement.VideoStats(context.Background(), filtered[j].ID); err == nil {
				right = scoreWithEngagement(filtered[j], stats)
			}
		}
		return left > right
	})
	if len(filtered) > limit {
		filtered = filtered[:limit]
	}
	return filtered, nil
}

func score(video domain.Video) float64 {
	return float64(video.LikeCount*3+video.FavoriteCount*4+video.CommentCount*2+video.PlayCount) + video.CompletionRate*10
}
