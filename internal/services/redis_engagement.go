package services

import (
	"context"

	"github.com/redis/go-redis/v9"

	"goclip/internal/domain"
)

type RedisEngagementCache struct {
	client *redis.Client
}

func NewRedisEngagementCache(addr string) (*RedisEngagementCache, error) {
	client := redis.NewClient(&redis.Options{Addr: addr})
	cache := &RedisEngagementCache{client: client}
	if err := client.Ping(context.Background()).Err(); err != nil {
		_ = client.Close()
		return nil, err
	}
	return cache, nil
}

func (c *RedisEngagementCache) RecordInteraction(ctx context.Context, interaction domain.Interaction) error {
	key := engagementKey(interaction.VideoID)
	field := ""
	switch interaction.Type {
	case domain.InteractionView:
		field = "play"
	case domain.InteractionLike:
		field = "like"
	case domain.InteractionFavorite:
		field = "favorite"
	case domain.InteractionFinish:
		field = "finish"
	case domain.InteractionSkip:
		field = "skip"
	default:
		return nil
	}
	return c.client.HIncrBy(ctx, key, field, 1).Err()
}

func (c *RedisEngagementCache) VideoStats(ctx context.Context, videoID string) (EngagementStats, error) {
	values, err := c.client.HGetAll(ctx, engagementKey(videoID)).Result()
	if err != nil {
		return EngagementStats{}, err
	}
	return EngagementStats{
		LikeCount:     parseInt64(values["like"]),
		FavoriteCount: parseInt64(values["favorite"]),
		PlayCount:     parseInt64(values["play"]),
		FinishCount:   parseInt64(values["finish"]),
		SkipCount:     parseInt64(values["skip"]),
	}, nil
}

func (c *RedisEngagementCache) Close() error {
	return c.client.Close()
}

func engagementKey(videoID string) string {
	return "goclip:video:" + videoID + ":engagement"
}
func (c *RedisEngagementCache) batch(ctx context.Context, videos []domain.Video) map[string]EngagementStats {
	p := c.client.Pipeline()
	cmds := map[string]*redis.MapStringStringCmd{}
	out := map[string]EngagementStats{}
	for _, v := range videos {
		cmds[v.ID] = p.HGetAll(ctx, engagementKey(v.ID))
	}
	if _, err := p.Exec(ctx); err != nil {
		return out
	}
	for id, cmd := range cmds {
		values := cmd.Val()
		out[id] = EngagementStats{LikeCount: parseInt64(values["like"]), FavoriteCount: parseInt64(values["favorite"]), PlayCount: parseInt64(values["play"]), FinishCount: parseInt64(values["finish"]), SkipCount: parseInt64(values["skip"])}
	}
	return out
}
