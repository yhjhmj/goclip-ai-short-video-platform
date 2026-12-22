package httpapi

import (
	"embed"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"net/http"
	"path"
	"strconv"
	"strings"
	"time"

	"goclip/internal/app"
	"goclip/internal/domain"
	"goclip/internal/media"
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
	router.business()
	return withCORS(observe(router.mux))
}

func (r *Router) routes() {
	r.mux.HandleFunc("GET /", r.frontend)
	r.mux.HandleFunc("GET /healthz", r.health)
	r.mux.HandleFunc("POST /api/v1/auth/register", r.register)
	r.mux.HandleFunc("POST /api/v1/auth/login", r.login)
	r.mux.HandleFunc("POST /api/v1/users", r.createUser)
	r.mux.HandleFunc("POST /api/v1/videos", r.createVideo)
	r.mux.HandleFunc("GET /api/v1/media/", r.media)
	r.mux.HandleFunc("GET /api/v1/videos/", r.getVideo)
	r.mux.HandleFunc("POST /api/v1/videos/", r.videoAction)
	r.mux.HandleFunc("POST /api/v1/videos/{id}/ask", r.ask)
	r.mux.HandleFunc("POST /api/v1/interactions", r.createInteraction)
	r.mux.HandleFunc("GET /api/v1/feed", r.feed)
	r.mux.HandleFunc("GET /api/v1/search", r.search)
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
	r.register(w, req)
}

func (r *Router) register(w http.ResponseWriter, req *http.Request) {
	var body struct {
		Name     string `json:"name"`
		Password string `json:"password"`
		Role     string `json:"role"`
	}
	if err := readJSON(req, &body); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	user, err := r.app.Auth.Register(services.RegisterInput{Name: body.Name, Password: body.Password, Role: body.Role})
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	token, err := r.app.Auth.Login(body.Name, body.Password)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"token": token.Token, "user": user})
}

func (r *Router) login(w http.ResponseWriter, req *http.Request) {
	var body struct {
		Name     string `json:"name"`
		Password string `json:"password"`
	}
	if err := readJSON(req, &body); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	result, err := r.app.Auth.Login(body.Name, body.Password)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusOK, result)
}

func (r *Router) createVideo(w http.ResponseWriter, req *http.Request) {
	claims, err := r.requireClaims(req)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	if strings.HasPrefix(req.Header.Get("Content-Type"), "multipart/form-data") {
		r.createUploadedVideo(w, req, claims)
		return
	}
	var input services.CreateVideoInput
	if err := readJSON(req, &input); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	if input.AuthorID != "" && input.AuthorID != claims.Subject {
		writeError(w, http.StatusForbidden, services.ErrForbidden)
		return
	}
	input.AuthorID = claims.Subject
	if input.ObjectKey == "" {
		writeError(w, http.StatusBadRequest, errors.New("object_key is required"))
		return
	}
	video, err := r.app.Videos.Create(input)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusAccepted, video)
}

func (r *Router) createUploadedVideo(w http.ResponseWriter, req *http.Request, claims services.Claims) {
	select {
	case uploads <- struct{}{}:
		defer func() { <-uploads }()
	default:
		w.Header().Set("Retry-After", "5")
		writeError(w, 429, errors.New("上传繁忙，请稍后重试"))
		return
	}
	const maxUpload = 512 << 20
	req.Body = http.MaxBytesReader(w, req.Body, maxUpload)
	if err := req.ParseMultipartForm(8 << 20); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	file, header, err := req.FormFile("video")
	if err != nil {
		writeError(w, http.StatusBadRequest, errors.New("video file is required"))
		return
	}
	defer file.Close()
	input := services.CreateVideoInput{
		AuthorID:    req.FormValue("author_id"),
		Title:       req.FormValue("title"),
		Description: req.FormValue("description"),
	}
	if input.AuthorID != "" && input.AuthorID != claims.Subject {
		writeError(w, http.StatusForbidden, services.ErrForbidden)
		return
	}

	input.AuthorID = claims.Subject
	contentType := header.Header.Get("Content-Type")
	if contentType == "" {
		contentType = "application/octet-stream"
	}
	video, err := r.app.Videos.CreateUploaded(req.Context(), input, file, header.Size, header.Filename, contentType)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusAccepted, video)
}

func (r *Router) media(w http.ResponseWriter, req *http.Request) {
	key := strings.TrimPrefix(req.URL.Path, "/api/v1/media/")
	if key == "" || strings.Contains(key, "..") || strings.HasPrefix(key, "/") {
		writeError(w, http.StatusNotFound, media.ErrNotFound)
		return
	}
	if m, ok := r.app.Media.(*media.MinIOStorage); ok {
		e := m.ServeRange(w, req, key)
		if e == media.ErrRange {
			w.WriteHeader(416)
		} else if e != nil {
			writeError(w, 404, e)
		}
		return
	}
	reader, contentType, err := r.app.Media.Get(req.Context(), key)
	if errors.Is(err, media.ErrNotFound) {
		writeError(w, http.StatusNotFound, err)
		return
	}
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}
	defer reader.Close()
	w.Header().Set("Content-Type", contentType)
	if seek, ok := reader.(io.ReadSeeker); ok {
		http.ServeContent(w, req, key, time.Time{}, seek)
		return
	}
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, reader)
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
	claims, err := r.requireClaims(req)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	parts := strings.Split(strings.TrimPrefix(req.URL.Path, "/api/v1/videos/"), "/")
	if len(parts) != 2 || parts[1] != "publish" {
		writeError(w, http.StatusNotFound, store.ErrNotFound)
		return
	}
	video, err := r.app.Videos.Get(parts[0])
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	if claims.Role != "admin" && video.AuthorID != claims.Subject {
		writeError(w, http.StatusForbidden, services.ErrForbidden)
		return
	}
	published, err := r.app.Videos.Publish(parts[0])
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusOK, published)
}

func (r *Router) createInteraction(w http.ResponseWriter, req *http.Request) {
	claims, err := r.requireClaims(req)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	var body struct {
		VideoID string                 `json:"video_id"`
		Type    domain.InteractionType `json:"type"`
	}
	if err := readJSON(req, &body); err != nil {
		writeError(w, http.StatusBadRequest, err)
		return
	}
	if body.VideoID == "" || body.Type == "" {
		writeError(w, http.StatusBadRequest, errors.New("video_id and type are required"))
		return
	}
	interaction, err := r.app.Interactions.Create(claims.Subject, body.VideoID, body.Type)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, http.StatusCreated, interaction)
}

func (r *Router) feed(w http.ResponseWriter, req *http.Request) {
	userID := req.URL.Query().Get("user_id")
	limit, _ := strconv.Atoi(req.URL.Query().Get("limit"))
	videos, err := r.app.Recommendations.RecommendContext(req.Context(), userID, limit)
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
	if errors.Is(err, services.ErrUnauthorized) {
		return http.StatusUnauthorized
	}
	if errors.Is(err, services.ErrForbidden) {
		return http.StatusForbidden
	}
	return http.StatusBadRequest
}

func (r *Router) requireClaims(req *http.Request) (services.Claims, error) {
	token, err := services.ParseBearer(req.Header.Get("Authorization"))
	if err != nil {
		return services.Claims{}, services.ErrUnauthorized
	}
	claims, err := r.app.Auth.Verify(token)
	if err != nil {
		return services.Claims{}, services.ErrUnauthorized
	}
	return claims, nil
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

func (r *Router) ask(w http.ResponseWriter, req *http.Request) {

	_, err := r.requireClaims(req)
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}

	var input struct {
		Question string `json:"question"`
	}
	req.Body = http.MaxBytesReader(w, req.Body, 4096)
	if json.NewDecoder(req.Body).Decode(&input) != nil || strings.TrimSpace(input.Question) == "" || len([]rune(input.Question)) > 500 {
		writeError(w, 400, errors.New("请输入 1 到 500 字的问题"))
		return
	}
	a, err := r.app.Videos.Ask(req.Context(), req.PathValue("id"), strings.TrimSpace(input.Question))
	if errors.Is(err, services.ErrNoTranscript) {
		writeError(w, 404, err)
		return
	}
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, 200, a)
}

func (r *Router) search(w http.ResponseWriter, req *http.Request) {
	q := strings.TrimSpace(req.URL.Query().Get("q"))
	if q == "" || len([]rune(q)) > 300 {
		writeError(w, 400, errors.New("请输入 1 至 300 字的搜索内容"))
		return
	}
	items, err := r.app.Recommendations.Search(req.Context(), q)
	if err != nil {
		writeError(w, 500, err)
		return
	}
	writeJSON(w, 200, map[string]any{"items": items})
}
