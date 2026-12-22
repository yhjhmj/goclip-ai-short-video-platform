package services

import (
	"context"
	"sort"
	"strings"
	"sync"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type RecommendationService struct {
	mu         sync.Mutex
	until      time.Time
	snapshot   []domain.Video
	store      store.Store
	engagement EngagementCache
}

func NewRecommendationService(store store.Store, engagement EngagementCache) *RecommendationService {
	return &RecommendationService{store: store, engagement: engagement}
}

func (s *RecommendationService) Recommend(userID string, limit int) ([]domain.Video, error) {
	return s.RecommendContext(context.Background(), userID, limit)
}
func (s *RecommendationService) RecommendContext(ctx context.Context, userID string, limit int) ([]domain.Video, error) {
	if limit <= 0 || limit > 50 {
		limit = 20
	}
	videos, err := s.recent()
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
	tags := map[string][]string{}
	for _, v := range videos {
		tags[v.ID] = v.Tags
	}
	// Older positive interactions may fall outside the recent window.
	sort.SliceStable(interactions, func(i, j int) bool { return interactions[i].CreatedAt.After(interactions[j].CreatedAt) })
	interactions = interactions[:min(100, len(interactions))]
	missing := 0
	for _, a := range interactions {
		if _, ok := tags[a.VideoID]; !ok && missing < 8 {
			missing++
			if v, e := s.store.GetVideo(a.VideoID); e == nil && v.Status == domain.VideoPublished {
				tags[v.ID] = v.Tags
			}
		}
	}
	interest := map[string]float64{}
	for _, i := range interactions {
		var weight float64
		switch i.Type {
		case domain.InteractionLike:
			weight = 3
		case domain.InteractionFavorite:
			weight = 5
		case domain.InteractionFinish:
			weight = 2
		case domain.InteractionSkip:
			weight = -2
		}
		for _, tag := range tags[i.VideoID] {
			interest[tag] += weight
		}
	}
	top := []string{}
	for t, w := range interest {
		if w > 0 {
			top = append(top, t)
		}
	}
	sort.Strings(top)
	sort.SliceStable(top, func(i, j int) bool { return interest[top[i]] > interest[top[j]] })
	top = top[:min(5, len(top))]
	ctx, cancel := context.WithTimeout(ctx, 180*time.Millisecond)
	defer cancel()
	result := make(chan []semanticHit, 1)
	go func() { result <- nearest(ctx, strings.Join(top, " "), "", true) }()
	if db, ok := s.store.(interface {
		Recall([]string) ([]domain.Video, error)
	}); ok {
		more, _ := db.Recall(top)
		videos = append(videos, more...)
	}
	similarity := map[string]float64{}
	for _, v := range videos {
		tags[v.ID] = v.Tags
	}
	for _, hit := range <-result {
		id := hit.Payload.Video
		similarity[id] = hit.Score
		if _, ok := tags[id]; !ok && !seen[id] {
			if v, e := s.store.GetVideo(id); e == nil {
				videos = append(videos, v)
				tags[id] = v.Tags
			}
		}
	}
	filtered := make([]domain.Video, 0, len(videos))
	for _, v := range videos {
		if !seen[v.ID] && v.Status == domain.VideoPublished && v.RiskLevel != "HIGH" {
			filtered = append(filtered, v)
			seen[v.ID] = true
		}
	}

	stats := map[string]EngagementStats{}
	if r, ok := s.engagement.(*RedisEngagementCache); ok {
		stats = r.batch(ctx, filtered)
	} else if s.engagement != nil {
		for _, v := range filtered {
			if item, e := s.engagement.VideoStats(ctx, v.ID); e == nil {
				stats[v.ID] = item
			}
		}
	}
	followed := map[string]bool{}
	if userID != "" {
		ids, _ := s.store.Following(userID)
		for _, id := range ids {
			followed[id] = true
		}
	}
	scores := map[string]float64{}
	for _, v := range filtered {
		value := scoreWithEngagement(v, stats[v.ID])
		if followed[v.AuthorID] {
			value += 8
		}
		for _, tag := range v.Tags {
			value += interest[tag]
		}
		scores[v.ID] = value + 10*similarity[v.ID]
	}
	sort.SliceStable(filtered, func(i, j int) bool { return scores[filtered[i].ID] > scores[filtered[j].ID] })
	if len(filtered) > limit {
		filtered = filtered[:limit]
	}
	return filtered, nil
}

func score(video domain.Video) float64 {
	return float64(video.LikeCount*3+video.FavoriteCount*4+video.CommentCount*2+video.PlayCount) + video.CompletionRate*10
}
