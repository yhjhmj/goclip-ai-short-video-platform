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

type authPayload struct {
	Token string      `json:"token"`
	User  domain.User `json:"user"`
}

func TestRouterUserVideoFeedFlow(t *testing.T) {
	container, err := app.NewContainerWithConfig(config.Config{})
	if err != nil {
		t.Fatalf("new container: %v", err)
	}
	handler := NewRouter(container)

	health := performRequest(handler, http.MethodGet, "/healthz", nil, "")
	if health.Code != http.StatusOK {
		t.Fatalf("expected health 200, got %d: %s", health.Code, health.Body.String())
	}

	auth := registerAndLogin(t, handler, "alice", "secret123")
	if auth.User.ID == "" || auth.Token == "" {
		t.Fatal("expected auth token and user id")
	}

	videoResp := performRequest(handler, http.MethodPost, "/api/v1/videos", map[string]string{
		"title":       "Go recommendation demo",
		"description": "auth protected upload",
		"object_key":  "videos/demo.mp4",
	}, auth.Token)
	if videoResp.Code != http.StatusAccepted {
		t.Fatalf("expected video 202, got %d: %s", videoResp.Code, videoResp.Body.String())
	}
	var video domain.Video
	decodeResponse(t, videoResp, &video)
	waitForPublished(t, handler, video.ID, auth.Token)

	interactionResp := performRequest(handler, http.MethodPost, "/api/v1/interactions", map[string]string{
		"video_id": video.ID,
		"type":     string(domain.InteractionLike),
	}, auth.Token)
	if interactionResp.Code != http.StatusCreated {
		t.Fatalf("expected interaction 201, got %d: %s", interactionResp.Code, interactionResp.Body.String())
	}

	feedResp := performRequest(handler, http.MethodGet, "/api/v1/feed?user_id="+auth.User.ID+"&limit=10", nil, "")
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
	auth := registerAndLogin(t, handler, "alice", "secret123")

	resp := performRequest(handler, http.MethodPost, "/api/v1/interactions", map[string]string{
		"video_id": "v1",
		"type":     "unknown",
	}, auth.Token)
	if resp.Code != http.StatusBadRequest {
		t.Fatalf("expected invalid interaction 400, got %d: %s", resp.Code, resp.Body.String())
	}
}

func TestRouterRejectsAnonymousVideoCreate(t *testing.T) {
	container, err := app.NewContainerWithConfig(config.Config{})
	if err != nil {
		t.Fatalf("new container: %v", err)
	}
	handler := NewRouter(container)

	resp := performRequest(handler, http.MethodPost, "/api/v1/videos", map[string]string{
		"title":      "No auth",
		"object_key": "videos/demo.mp4",
	}, "")
	if resp.Code != http.StatusUnauthorized {
		t.Fatalf("expected unauthorized 401, got %d: %s", resp.Code, resp.Body.String())
	}
}

func registerAndLogin(t *testing.T, handler http.Handler, name, password string) authPayload {
	t.Helper()
	registerResp := performRequest(handler, http.MethodPost, "/api/v1/auth/register", map[string]string{
		"name":     name,
		"password": password,
	}, "")
	if registerResp.Code != http.StatusCreated {
		t.Fatalf("expected register 201, got %d: %s", registerResp.Code, registerResp.Body.String())
	}
	var auth authPayload
	decodeResponse(t, registerResp, &auth)
	loginResp := performRequest(handler, http.MethodPost, "/api/v1/auth/login", map[string]string{
		"name":     name,
		"password": password,
	}, "")
	if loginResp.Code != http.StatusOK {
		t.Fatalf("expected login 200, got %d: %s", loginResp.Code, loginResp.Body.String())
	}
	decodeResponse(t, loginResp, &auth)
	return auth
}

func performRequest(handler http.Handler, method, path string, body any, token string) *httptest.ResponseRecorder {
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
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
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

func waitForPublished(t *testing.T, handler http.Handler, videoID, token string) {
	t.Helper()
	for i := 0; i < 20; i++ {
		resp := performRequest(handler, http.MethodGet, "/api/v1/videos/"+videoID, nil, "")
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
