package httpapi

import (
	"embed"
	"encoding/json"
	"errors"
	"io/fs"
	"net/http"
	"path"
	"strconv"
	"strings"

	"goclip/internal/app"
	"goclip/internal/domain"
	"goclip/internal/services"
	"goclip/internal/store"
)

//go:embed web/*
var webFiles embed.FS

type Router struct {
	app *app.Container
	mux *http.ServeMux
}

func NewRouter(app *app.Container) http.Handler {
	router := &Router{
		app: app,
		mux: http.NewServeMux(),
	}
	router.routes()
	return withCORS(router.mux)
}

func (r *Router) routes() {
	r.mux.HandleFunc("GET /", r.frontend)
	r.mux.HandleFunc("GET /healthz", r.health)
	r.mux.HandleFunc("POST /api/v1/users", r.createUser)
	r.mux.HandleFunc("POST /api/v1/videos", r.createVideo)
	r.mux.HandleFunc("GET /api/v1/videos/", r.getVideo)
	r.mux.HandleFunc("POST /api/v1/videos/", r.videoAction)
	r.mux.HandleFunc("POST /api/v1/interactions", r.createInteraction)
	r.mux.HandleFunc("GET /api/v1/feed", r.feed)
}

func (r *Router) frontend(w http.ResponseWriter, req *http.Request) {
	name := strings.TrimPrefix(path.Clean(req.URL.Path), "/")
	if name == "" || name == "." {
		name = "index.html"
	}
	filePath := "web/" + name
	content, err := webFiles.ReadFile(filePath)
	if err != nil {
		if errors.Is(err, fs.ErrNotExist) {
			content, err = webFiles.ReadFile("web/index.html")
		}
		if err != nil {
			writeError(w, http.StatusNotFound, err)
			return
		}
	}
	switch {
	case strings.HasSuffix(filePath, ".css"):
		w.Header().Set("Content-Type", "text/css; charset=utf-8")
	case strings.HasSuffix(filePath, ".js"):
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	default:
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
	}
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(content)
}

func (r *Router) health(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (r *Router) createUser(w http.ResponseWriter, req *http.Request) {
	var body struct {
		Name string `json:"name"`
	}
	if err := readJSON(req, &body); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	user, err := r.app.Users.Create(body.Name)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusCreated, user)
}

func (r *Router) createVideo(w http.ResponseWriter, req *http.Request) {
	var input services.CreateVideoInput
	if err := readJSON(req, &input); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	if input.AuthorID == "" || input.ObjectKey == "" {
		writeError(w, http.StatusBadRequest, errors.New("author_id and object_key are required"))
		return
	}
	video, err := r.app.Videos.Create(input)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusAccepted, video)
}

func (r *Router) getVideo(w http.ResponseWriter, req *http.Request) {
	id := strings.TrimPrefix(req.URL.Path, "/api/v1/videos/")
	if strings.Contains(id, "/") {
		writeError(w, http.StatusNotFound, store.ErrNotFound)
		return
	}
	video, err := r.app.Videos.Get(id)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusOK, video)
}

func (r *Router) videoAction(w http.ResponseWriter, req *http.Request) {
	parts := strings.Split(strings.TrimPrefix(req.URL.Path, "/api/v1/videos/"), "/")
	if len(parts) != 2 || parts[1] != "publish" {
		writeError(w, http.StatusNotFound, store.ErrNotFound)
		return
	}
	video, err := r.app.Videos.Publish(parts[0])
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusOK, video)
}

func (r *Router) createInteraction(w http.ResponseWriter, req *http.Request) {
	var body struct {
		UserID  string                 `json:"user_id"`
		VideoID string                 `json:"video_id"`
		Type    domain.InteractionType `json:"type"`
	}
	if err := readJSON(req, &body); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	if body.UserID == "" || body.VideoID == "" || body.Type == "" {
		writeError(w, http.StatusBadRequest, errors.New("user_id, video_id and type are required"))
		return
	}
	interaction, err := r.app.Interactions.Create(body.UserID, body.VideoID, body.Type)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusCreated, interaction)
}

func (r *Router) feed(w http.ResponseWriter, req *http.Request) {
	userID := req.URL.Query().Get("user_id")
	limit, _ := strconv.Atoi(req.URL.Query().Get("limit"))
	videos, err := r.app.Recommendations.Recommend(userID, limit)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": videos})
}

func readJSON(req *http.Request, target any) error {
	defer req.Body.Close()
	return json.NewDecoder(req.Body).Decode(target)
}

func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}

func writeError(w http.ResponseWriter, status int, err error) {
	writeJSON(w, status, map[string]string{"error": err.Error()})
}

func statusCode(err error) int {
	if errors.Is(err, store.ErrNotFound) {
		return http.StatusNotFound
	}
	return http.StatusBadRequest
}

func withCORS(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
		if req.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, req)
	})
}
