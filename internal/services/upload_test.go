package services

import (
	"bytes"
	"context"
	"fmt"
	"goclip/internal/domain"
	"goclip/internal/media"
	"goclip/internal/store"
	"net/http"
	"net/http/httptest"
	"os/exec"
	"testing"
)

func TestRealUpload(t *testing.T) {
	path, err := exec.LookPath(media.FFmpeg())
	if err != nil {
		t.Skip("requires ffmpeg")
	}
	data, err := exec.Command(path, "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=320x240:d=2", "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1").Output()
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, `{"choices":[{"message":{"content":"{\"title\":\"Blue\",\"summary\":\"Blue screen\",\"tags\":[\"blue\"]}"}}]}`)
	}))
	defer server.Close()
	t.Setenv("GOCLIP_VISION_URL", server.URL)
	t.Setenv("GOCLIP_VISION_KEY", "")
	s := store.NewMemoryStore()
	q := NewMemoryEventQueue()
	m := media.NewMemoryStorage()
	ctx := context.Background()
	svc := NewVideoService(s, q, RuleBasedModeration{}, LocalMetadataAgent{}, m)
	w := NewVideoPipelineWorker(s, q, RuleBasedModeration{}, LocalMetadataAgent{})
	w.Media = m
	v, err := svc.CreateUploaded(ctx, CreateVideoInput{}, bytes.NewReader(data), int64(len(data)), "clip.mp4", "video/mp4")
	if err != nil {
		t.Fatal(err)
	}
	if err = w.ProcessNext(ctx); err != nil {
		t.Fatal(err)
	}
	got, err := s.GetVideo(v.ID)
	if err != nil || got.Status != domain.VideoPublished || got.Title != "Blue" || got.DurationSec != 2 || got.MediaURL == v.MediaURL {
		t.Fatal(got, err)
	}
	server.Close()
	if err = w.ProcessVideo(ctx, v.ID); err != nil {
		t.Fatal(err)
	}
}
