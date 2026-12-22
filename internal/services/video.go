package services

import (
	"context"
	"errors"
	"fmt"
	"io"
	"path/filepath"
	"strings"
	"time"

	"goclip/internal/domain"
	"goclip/internal/media"
	"goclip/internal/store"
)

type VideoService struct {
	store     store.Store
	queue     EventQueue
	moderator ModerationService
	metadata  MetadataAgent
	media     media.Storage
}

func NewVideoService(store store.Store, queue EventQueue, moderator ModerationService, metadata MetadataAgent, mediaStorage ...media.Storage) *VideoService {
	var storage media.Storage
	if len(mediaStorage) > 0 {
		storage = mediaStorage[0]
	}
	return &VideoService{store: store, queue: queue, moderator: moderator, metadata: metadata, media: storage}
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
	if _, ok := s.store.(*store.MySQLStore); ok {
		return video, nil
	}
	if err := s.queue.Publish(context.Background(), domain.Event{
		Type:    domain.EventVideoUploaded,
		Payload: domain.VideoUploadedPayload{VideoID: video.ID},
	}); err != nil {
		return domain.Video{}, err
	}
	return video, nil
}

func (s *VideoService) CreateUploaded(ctx context.Context, input CreateVideoInput, reader io.Reader, size int64, filename, contentType string) (domain.Video, error) {
	if s.media == nil {
		return domain.Video{}, errors.New("media storage is not configured")
	}
	videoID := newID("video")
	baseName := filepath.Base(filename)
	if baseName == "." || baseName == string(filepath.Separator) || baseName == "" {
		baseName = "upload.mp4"
	}
	baseName = strings.ReplaceAll(baseName, " ", "_")
	sourceKey := fmt.Sprintf("videos/%s/source/%s", videoID, baseName)
	if err := s.media.Put(ctx, sourceKey, reader, size, contentType); err != nil {
		return domain.Video{}, err
	}
	now := time.Now()
	video := domain.Video{
		ID: videoID, AuthorID: input.AuthorID, Title: input.Title, Description: input.Description,
		ObjectKey: sourceKey, MediaURL: "/api/v1/media/" + sourceKey,
		Status: domain.VideoUploaded, CreatedAt: now, UpdatedAt: now,
	}
	if err := s.store.SaveVideo(video); err != nil {
		_ = s.media.Delete(ctx, sourceKey)
		return domain.Video{}, err
	}
	if _, ok := s.store.(*store.MySQLStore); ok {
		return video, nil
	}
	if err := s.queue.Publish(ctx, domain.Event{Type: domain.EventVideoUploaded, Payload: domain.VideoUploadedPayload{VideoID: video.ID}}); err != nil {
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
