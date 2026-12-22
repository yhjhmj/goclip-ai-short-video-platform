package services

import (
	"context"
	"errors"
	"goclip/internal/media"
	"log"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type VideoPipelineWorker struct {
	Media     media.Storage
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
	run := func() error {
		var last error
		for _, delay := range []time.Duration{0, time.Second, 4 * time.Second, 16 * time.Second} {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(delay):
			}
			task, cancel := context.WithTimeout(ctx, 5*time.Minute)
			last = w.ProcessVideo(task, payload.VideoID)
			cancel()
			if last == nil {
				return nil
			}
			log.Printf("video %s: %v", payload.VideoID, last)
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		v, e := w.store.GetVideo(payload.VideoID)
		if e != nil {
			return e
		}
		v.Status = domain.VideoFailed
		v.UpdatedAt = time.Now()
		v.ReviewReason = "视频处理失败，请检查文件格式和服务配置"
		if e = w.store.SaveVideo(v); e != nil {
			return e
		}
		return nil
	}
	if locker, ok := w.store.(interface {
		WithVideoLock(context.Context, string, func() error) error
	}); ok {
		err = locker.WithVideoLock(ctx, payload.VideoID, run)
	} else {
		err = run()
	}
	if mq, ok := w.queue.(*RabbitMQEventQueue); ok {
		if err == nil {
			v, e := w.store.GetVideo(payload.VideoID)
			if e != nil {
				err = e
			} else if v.Status == domain.VideoFailed {
				err = mq.dead(ctx)
			}
		}
		return mq.finish(ctx, err)
	}
	return err
}

func (w *VideoPipelineWorker) ProcessVideo(ctx context.Context, videoID string) error {
	video, err := w.store.GetVideo(videoID)
	if err != nil {
		return err
	}
	switch video.Status {
	case domain.VideoUploaded, domain.VideoTranscoding, domain.VideoAIReviewing:
	default:
		return nil
	}
	if video.Status != domain.VideoAIReviewing {
		video.Status = domain.VideoTranscoding
		video.UpdatedAt = time.Now()
		if err := w.store.SaveVideo(video); err != nil {
			return err
		}

		if video.MediaURL != "" {
			if w.Media == nil {
				return errors.New("missing media storage")
			}
			if err := media.Transcode(ctx, w.Media, &video); err != nil {
				return err
			}
		}
		video.Status = domain.VideoAIReviewing
		video.UpdatedAt = time.Now()
		if err := w.store.SaveVideo(video); err != nil {
			return err
		}

	}
	review := w.moderator.Review(video)
	video.RiskLevel = review.RiskLevel
	video.ReviewReason = review.Reason
	if review.Decision != "PASS" {
		video.Status = domain.VideoReviewRejected
		video.UpdatedAt = time.Now()
		return w.store.SaveVideo(video)
	}

	if err := w.transcribe(ctx, video); err != nil {
		log.Printf("video %s: transcript unavailable: %v", video.ID, err)
	}
	meta := w.metadata.Generate(video)
	if video.PreviewURL != "" {
		if err := w.analyze(ctx, video, &meta); err != nil {
			return err
		}
	}
	video.Title = meta.SuggestedTitle
	video.Tags = meta.Tags
	video.Summary = meta.Summary
	check := video
	check.Description += " " + video.Summary
	if verdict := w.moderator.Review(check); verdict.Decision != "PASS" {
		video.Status = domain.VideoReviewRejected
		video.RiskLevel = verdict.RiskLevel
		video.ReviewReason = verdict.Reason
	} else {
		video.Status = domain.VideoPublished
	}
	video.UpdatedAt = time.Now()
	if err := w.store.SaveVideo(video); err != nil {
		return err
	}
	if err := w.indexVideo(ctx, video); err != nil {
		log.Printf("video %s indexing failed: %v", video.ID, err)
	}
	return nil
}
