package services

import (
	"context"
	"strconv"
	"sync"

	"goclip/internal/domain"
)

type EngagementStats struct {
	LikeCount     int64
	FavoriteCount int64
	PlayCount     int64
	FinishCount   int64
	SkipCount     int64
}

type EngagementCache interface {
	RecordInteraction(ctx context.Context, interaction domain.Interaction) error
	VideoStats(ctx context.Context, videoID string) (EngagementStats, error)
	Close() error
}

type MemoryEngagementCache struct {
	mu    sync.RWMutex
	stats map[string]EngagementStats
}

func NewMemoryEngagementCache() *MemoryEngagementCache {
	return &MemoryEngagementCache{stats: make(map[string]EngagementStats)}
}

func (c *MemoryEngagementCache) RecordInteraction(_ context.Context, interaction domain.Interaction) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	stats := c.stats[interaction.VideoID]
	switch interaction.Type {
	case domain.InteractionView:
		stats.PlayCount++
	case domain.InteractionLike:
		stats.LikeCount++
	case domain.InteractionFavorite:
		stats.FavoriteCount++
	case domain.InteractionFinish:
		stats.FinishCount++
	case domain.InteractionSkip:
		stats.SkipCount++
	}
	c.stats[interaction.VideoID] = stats
	return nil
}

func (c *MemoryEngagementCache) VideoStats(_ context.Context, videoID string) (EngagementStats, error) {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return c.stats[videoID], nil
}

func (c *MemoryEngagementCache) Close() error {
	return nil
}

func scoreWithEngagement(video domain.Video, stats EngagementStats) float64 {
	video.LikeCount = max(video.LikeCount, stats.LikeCount)
	video.PlayCount = max(video.PlayCount, stats.PlayCount)
	video.FavoriteCount = max(video.FavoriteCount, stats.FavoriteCount)
	return score(video) + float64(stats.FinishCount*10-stats.SkipCount*3)
}

func parseInt64(value string) int64 {
	if value == "" {
		return 0
	}
	n, _ := strconv.ParseInt(value, 10, 64)
	return n
}
