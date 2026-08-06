package services

import (
	"strings"

	"goclip/internal/domain"
)

type ModerationService interface {
	Review(video domain.Video) domain.ModerationResult
}

type MetadataAgent interface {
	Generate(video domain.Video) domain.MetadataResult
}

type RuleBasedModeration struct{}

func (RuleBasedModeration) Review(video domain.Video) domain.ModerationResult {
	text := strings.ToLower(video.Title + " " + video.Description)
	blocked := []string{"nsfw", "violence", "spam", "赌博", "色情", "暴力"}
	for _, word := range blocked {
		if strings.Contains(text, word) {
			return domain.ModerationResult{
				RiskLevel:  "HIGH",
				Decision:   "REJECT",
				Categories: []string{"policy_risk"},
				Reason:     "matched high risk moderation keyword: " + word,
			}
		}
	}
	return domain.ModerationResult{
		RiskLevel:  "LOW",
		Decision:   "PASS",
		Categories: []string{"normal"},
		Reason:     "no obvious risk found by local rule engine",
	}
}

type LocalMetadataAgent struct{}

func (LocalMetadataAgent) Generate(video domain.Video) domain.MetadataResult {
	tags := make([]string, 0, 4)
	text := strings.ToLower(video.Title + " " + video.Description)
	candidates := map[string]string{
		"go":          "Go",
		"golang":      "Go",
		"微服务":         "Microservices",
		"backend":     "Backend",
		"推荐":          "Recommendation",
		"ai":          "AI",
		"agent":       "Agent",
		"短视频":         "ShortVideo",
		"ffmpeg":      "FFmpeg",
		"kubernetes":  "Kubernetes",
		"distributed": "DistributedSystem",
	}
	for needle, tag := range candidates {
		if strings.Contains(text, needle) && !contains(tags, tag) {
			tags = append(tags, tag)
		}
	}
	if len(tags) == 0 {
		tags = append(tags, "ShortVideo", "Creator")
	}
	title := strings.TrimSpace(video.Title)
	if title == "" {
		title = "Untitled creator clip"
	}
	return domain.MetadataResult{
		SuggestedTitle: title,
		Tags:           tags,
		Summary:        "Auto-generated summary for " + title,
		EmbeddingText:  strings.Join(append([]string{title, video.Description}, tags...), " "),
	}
}

func contains(items []string, value string) bool {
	for _, item := range items {
		if item == value {
			return true
		}
	}
	return false
}
