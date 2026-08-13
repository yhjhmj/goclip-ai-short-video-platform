package services

import (
	"context"
	"errors"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type VideoService struct {
	store     store.Store
	queue     EventQueue
	moderator ModerationService
	metadata  MetadataAgent
}

func NewVideoService(store store.Store, queue EventQueue, moderator ModerationService, metadata MetadataAgent) *VideoService {
	return &VideoService{store: store, queue: queue, moderator: moderator, metadata: metadata}
}

type CreateVideoInput struct {
	AuthorID    string `json:"author_id"`
	Title       string `json:"title"`
	Description string `json:"description"`
	ObjectKey   string `json:"object_key"`
}

func (s *VideoService) Create(input CreateVideoInput) (domain.Video, error) {
	now := time.Now()
	video := domain.Video{
		ID:          newID("video"),
		AuthorID:    input.AuthorID,
		Title:       input.Title,
		Description: input.Description,
		ObjectKey:   input.ObjectKey,
		Status:      domain.VideoUploaded,
		CreatedAt:   now,
		UpdatedAt:   now,
	}
	if err := s.store.SaveVideo(video); err != nil {
		return domain.Video{}, err
	}
	if err := s.queue.Publish(context.Background(), domain.Event{
		Type:    domain.EventVideoUploaded,
		Payload: domain.VideoUploadedPayload{VideoID: video.ID},
	}); err != nil {
		return domain.Video{}, err
	}
	return video, nil
}

func (s *VideoService) Get(id string) (domain.Video, error) {
	return s.store.GetVideo(id)
}

func (s *VideoService) Publish(id string) (domain.Video, error) {
	video, err := s.store.GetVideo(id)
	if err != nil {
		return domain.Video{}, err
	}
	if video.Status == domain.VideoReviewRejected {
		return domain.Video{}, errors.New("video was rejected by moderation")
	}
	if video.Status != domain.VideoPublished {
		return domain.Video{}, errors.New("video is not ready to publish")
	}
	return video, nil
}
