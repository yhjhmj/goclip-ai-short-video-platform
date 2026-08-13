package services

import (
	"context"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type VideoPipelineWorker struct {
	store     store.Store
	queue     EventQueue
	moderator ModerationService
	metadata  MetadataAgent
}

func NewVideoPipelineWorker(store store.Store, queue EventQueue, moderator ModerationService, metadata MetadataAgent) *VideoPipelineWorker {
	return &VideoPipelineWorker{store: store, queue: queue, moderator: moderator, metadata: metadata}
}

func (w *VideoPipelineWorker) ProcessNext(ctx context.Context) error {
	event, err := w.queue.Consume(ctx, domain.EventVideoUploaded)
	if err != nil {
		return err
	}
	payload, ok := event.Payload.(domain.VideoUploadedPayload)
	if !ok {
		return nil
	}
	return w.ProcessVideo(ctx, payload.VideoID)
}

func (w *VideoPipelineWorker) ProcessVideo(_ context.Context, videoID string) error {
	video, err := w.store.GetVideo(videoID)
	if err != nil {
		return err
	}
	video.Status = domain.VideoTranscoding
	video.CoverURL = "/objects/" + video.ID + "/cover.jpg"
	video.DurationSec = 42
	video.UpdatedAt = time.Now()
	if err := w.store.SaveVideo(video); err != nil {
		return err
	}

	video.Status = domain.VideoAIReviewing
	video.UpdatedAt = time.Now()
	if err := w.store.SaveVideo(video); err != nil {
		return err
	}

	review := w.moderator.Review(video)
	video.RiskLevel = review.RiskLevel
	video.ReviewReason = review.Reason
	if review.Decision != "PASS" {
		video.Status = domain.VideoReviewRejected
		video.UpdatedAt = time.Now()
		return w.store.SaveVideo(video)
	}

	meta := w.metadata.Generate(video)
	video.Title = meta.SuggestedTitle
	video.Tags = meta.Tags
	video.Summary = meta.Summary
	video.Status = domain.VideoPublished
	video.UpdatedAt = time.Now()
	return w.store.SaveVideo(video)
}
