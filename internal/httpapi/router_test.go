package httpapi

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"goclip/internal/app"
	"goclip/internal/config"
	"goclip/internal/domain"
)

func TestRouterUserVideoFeedFlow(t *testing.T) {
	container, err := app.NewContainerWithConfig(config.Config{})
	if err != nil {
		t.Fatalf("new container: %v", err)
	}
	handler := NewRouter(container)

	health := performRequest(handler, http.MethodGet, "/healthz", nil)
	if health.Code != http.StatusOK {
		t.Fatalf("expected health 200, got %d: %s", health.Code, health.Body.String())
	}

	userResp := performRequest(handler, http.MethodPost, "/api/v1/users", map[string]string{"name": "alice"})
	if userResp.Code != http.StatusCreated {
		t.Fatalf("expected user 201, got %d: %s", userResp.Code, userResp.Body.String())
	}
	var user domain.User
	decodeResponse(t, userResp, &user)
	if user.ID == "" {
		t.Fatal("expected user id")
	}

	videoResp := performRequest(handler, http.MethodPost, "/api/v1/videos", map[string]string{
		"author_id":  user.ID,
		"title":      "Go recommendation demo",
		"object_key": "videos/demo.mp4",
	})
	if videoResp.Code != http.StatusAccepted {
		t.Fatalf("expected video 202, got %d: %s", videoResp.Code, videoResp.Body.String())
	}
	var video domain.Video
	decodeResponse(t, videoResp, &video)
	waitForPublished(t, handler, video.ID)

	interactionResp := performRequest(handler, http.MethodPost, "/api/v1/interactions", map[string]string{
		"user_id":  user.ID,
		"video_id": video.ID,
		"type":     string(domain.InteractionLike),
	})
	if interactionResp.Code != http.StatusCreated {
		t.Fatalf("expected interaction 201, got %d: %s", interactionResp.Code, interactionResp.Body.String())
	}

	feedResp := performRequest(handler, http.MethodGet, "/api/v1/feed?user_id="+user.ID+"&limit=10", nil)
	if feedResp.Code != http.StatusOK {
		t.Fatalf("expected feed 200, got %d: %s", feedResp.Code, feedResp.Body.String())
	}
}

func TestRouterRejectsInvalidInteraction(t *testing.T) {
	container, err := app.NewContainerWithConfig(config.Config{})
	if err != nil {
		t.Fatalf("new container: %v", err)
	}
	handler := NewRouter(container)

	resp := performRequest(handler, http.MethodPost, "/api/v1/interactions", map[string]string{
		"user_id":  "u1",
		"video_id": "v1",
		"type":     "unknown",
	})
	if resp.Code != http.StatusBadRequest {
		t.Fatalf("expected invalid interaction 400, got %d: %s", resp.Code, resp.Body.String())
	}
}

func performRequest(handler http.Handler, method, path string, body any) *httptest.ResponseRecorder {
	var payload *bytes.Reader
	if body == nil {
		payload = bytes.NewReader(nil)
	} else {
		raw, _ := json.Marshal(body)
		payload = bytes.NewReader(raw)
	}
	req := httptest.NewRequest(method, path, payload)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	return rec
}

func decodeResponse(t *testing.T, resp *httptest.ResponseRecorder, target any) {
	t.Helper()
	if err := json.NewDecoder(resp.Body).Decode(target); err != nil {
		t.Fatalf("decode response: %v", err)
	}
}

func waitForPublished(t *testing.T, handler http.Handler, videoID string) {
	t.Helper()
	for i := 0; i < 20; i++ {
		resp := performRequest(handler, http.MethodGet, "/api/v1/videos/"+videoID, nil)
		if resp.Code != http.StatusOK {
			t.Fatalf("expected get video 200, got %d: %s", resp.Code, resp.Body.String())
		}
		var video domain.Video
		decodeResponse(t, resp, &video)
		if video.Status == domain.VideoPublished {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("video was not published")
}
