package services

import (
	"errors"
	"time"

	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
)

type VideoService struct {
	store     *store.MemoryStore
	bus       *bus.Bus
	moderator ModerationService
	metadata  MetadataAgent
}

func NewVideoService(store *store.MemoryStore, bus *bus.Bus, moderator ModerationService, metadata MetadataAgent) *VideoService {
	service := &VideoService{store: store, bus: bus, moderator: moderator, metadata: metadata}
	bus.Subscribe(domain.EventVideoUploaded, service.handleVideoUploaded)
	return service
}

type CreateVideoInput struct {
	AuthorID    string `json:"author_id"`
	Title       string `json:"title"`
	Description string `json:"description"`
	ObjectKey   string `json:"object_key"`
}

func (s *VideoService) Create(input CreateVideoInput) domain.Video {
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
	s.store.SaveVideo(video)
	s.bus.Publish(domain.Event{
		Type:    domain.EventVideoUploaded,
		Payload: domain.VideoUploadedPayload{VideoID: video.ID},
	})
	return video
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
	video.Status = domain.VideoPublished
	video.UpdatedAt = time.Now()
	s.store.SaveVideo(video)
	s.bus.Publish(domain.Event{
		Type:    domain.EventVideoPublished,
		Payload: domain.VideoPublishedPayload{VideoID: video.ID},
	})
	return video, nil
}

func (s *VideoService) handleVideoUploaded(event domain.Event) {
	payload, ok := event.Payload.(domain.VideoUploadedPayload)
	if !ok {
		return
	}
	video, err := s.store.GetVideo(payload.VideoID)
	if err != nil {
		return
	}
	video.Status = domain.VideoTranscoding
	video.CoverURL = "/objects/" + video.ID + "/cover.jpg"
	video.DurationSec = 42
	video.UpdatedAt = time.Now()
	s.store.SaveVideo(video)

	video.Status = domain.VideoAIReviewing
	video.UpdatedAt = time.Now()
	s.store.SaveVideo(video)

	review := s.moderator.Review(video)
	video.RiskLevel = review.RiskLevel
	video.ReviewReason = review.Reason
	if review.Decision != "PASS" {
		video.Status = domain.VideoReviewRejected
		video.UpdatedAt = time.Now()
		s.store.SaveVideo(video)
		return
	}

	meta := s.metadata.Generate(video)
	video.Title = meta.SuggestedTitle
	video.Tags = meta.Tags
	video.Summary = meta.Summary
	video.Status = domain.VideoPublished
	video.UpdatedAt = time.Now()
	s.store.SaveVideo(video)
	s.bus.Publish(domain.Event{
		Type:    domain.EventVideoPublished,
		Payload: domain.VideoPublishedPayload{VideoID: video.ID},
	})
}
