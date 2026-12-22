package domain

import "time"

type VideoStatus string

const (
	VideoUploaded       VideoStatus = "UPLOADED"
	VideoTranscoding    VideoStatus = "TRANSCODING"
	VideoAIReviewing    VideoStatus = "AI_REVIEWING"
	VideoReviewRejected VideoStatus = "REVIEW_REJECTED"
	VideoPublished      VideoStatus = "PUBLISHED"
	VideoFailed         VideoStatus = "FAILED"
	VideoDeleted        VideoStatus = "DELETED"
)

type User struct {
	ID           string    `json:"id"`
	Name         string    `json:"name"`
	Role         string    `json:"role"`
	PasswordHash string    `json:"-"`
	CreatedAt    time.Time `json:"created_at"`
}

type Video struct {
	ID             string      `json:"id"`
	AuthorID       string      `json:"author_id"`
	Title          string      `json:"title"`
	Description    string      `json:"description"`
	ObjectKey      string      `json:"object_key"`
	MediaURL       string      `json:"media_url"`
	CoverURL       string      `json:"cover_url"`
	PreviewURL     string      `json:"preview_url"`
	DurationSec    int         `json:"duration_sec"`
	Status         VideoStatus `json:"status"`
	Tags           []string    `json:"tags"`
	Summary        string      `json:"summary"`
	RiskLevel      string      `json:"risk_level"`
	ReviewReason   string      `json:"review_reason"`
	LikeCount      int64       `json:"like_count"`
	CommentCount   int64       `json:"comment_count"`
	FavoriteCount  int64       `json:"favorite_count"`
	PlayCount      int64       `json:"play_count"`
	CompletionRate float64     `json:"completion_rate"`
	CreatedAt      time.Time   `json:"created_at"`
	UpdatedAt      time.Time   `json:"updated_at"`
}

type InteractionType string

const (
	InteractionView     InteractionType = "view"
	InteractionLike     InteractionType = "like"
	InteractionFavorite InteractionType = "favorite"
	InteractionFinish   InteractionType = "finish_watch"
	InteractionSkip     InteractionType = "skip"
)

type Interaction struct {
	ID        string          `json:"id"`
	UserID    string          `json:"user_id"`
	VideoID   string          `json:"video_id"`
	Type      InteractionType `json:"type"`
	CreatedAt time.Time       `json:"created_at"`
}

type ModerationResult struct {
	RiskLevel  string   `json:"risk_level"`
	Decision   string   `json:"decision"`
	Categories []string `json:"categories"`
	Reason     string   `json:"reason"`
}

type MetadataResult struct {
	SuggestedTitle string   `json:"suggested_title"`
	Tags           []string `json:"tags"`
	Summary        string   `json:"summary"`
	EmbeddingText  string   `json:"embedding_text"`
}
