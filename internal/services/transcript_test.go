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

func TestTimestampQA(t *testing.T) {
	path, err := exec.LookPath(media.FFmpeg())
	if err != nil {
		t.Skip("requires ffmpeg")
	}
	data, err := exec.Command(path, "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=320x240:d=3", "-f", "lavfi", "-i", "sine=duration=3", "-c:v", "libx264", "-c:a", "aac", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1").Output()
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/qa" {
			fmt.Fprint(w, `{"choices":[{"message":{"content":"使用布隆过滤器。"}}]}`)
			return
		}
		file, h, e := r.FormFile("file")
		if e != nil || h.Size < 100 {
			t.Error("missing audio")
			w.WriteHeader(400)
			return
		}
		file.Close()
		fmt.Fprint(w, `{"segments":[{"start":0,"end":1,"text":"介绍"},{"start":1.25,"end":2.8,"text":"布隆过滤器可以减少缓存穿透"}]}`)
	}))
	defer server.Close()
	t.Setenv("GOCLIP_VISION_URL", "")
	t.Setenv("GOCLIP_ASR_URL", server.URL)
	t.Setenv("GOCLIP_ASR_KEY", "")
	t.Setenv("GOCLIP_QA_URL", server.URL+"/qa")
	t.Setenv("GOCLIP_QA_KEY", "")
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
	if err = w.ProcessVideo(ctx, v.ID); err != nil {
		t.Fatal(err)
	}
	a, err := svc.Ask(ctx, v.ID, "如何处理缓存穿透？")
	if err != nil || len(a.Sources) != 1 || a.Sources[0].Start != 1.25 || a.Answer != "使用布隆过滤器。" {
		t.Fatal(a, err)
	}
	v.Status = domain.VideoReviewRejected
	if err = s.SaveVideo(v); err != nil {
		t.Fatal(err)
	}
	if _, err = svc.Ask(ctx, v.ID, "缓存"); err != ErrNoTranscript {
		t.Fatal(err)
	}
}
