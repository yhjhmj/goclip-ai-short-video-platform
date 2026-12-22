package httpapi

import (
	"errors"
	"fmt"
	"goclip/internal/services"
	"net/http"
	"strings"
	"sync/atomic"
	"time"
)

var uploads = make(chan struct{}, 4)
var requests, active, elapsed atomic.Int64

func observe(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		active.Add(1)
		defer func() { active.Add(-1); requests.Add(1); elapsed.Add(time.Since(start).Microseconds()) }()
		next.ServeHTTP(w, r)
	})
}
func (r *Router) business() {
	r.mux.HandleFunc("GET /metrics", func(w http.ResponseWriter, q *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		fmt.Fprintf(w, "goclip_requests_total %d\ngoclip_active %d\ngoclip_request_seconds_sum %f\ngoclip_uploads_active %d\ngoclip_model_calls_total %d\ngoclip_model_rejected_total %d\n", requests.Load(), active.Load(), float64(elapsed.Load())/1e6, len(uploads), services.ModelCalls.Load(), services.ModelRejected.Load())
	})
	for _, route := range []string{"GET /api/v1/comments/{video}", "POST /api/v1/comments/{video}", "POST /api/v1/follow", "GET /api/v1/me", "POST /api/v1/assistant"} {
		r.mux.HandleFunc(route, r.social)
	}
}
func (r *Router) social(w http.ResponseWriter, q *http.Request) {
	var in struct {
		Text, Creator string
		On            bool
	}
	var result any
	var err error
	var user string
	id := q.PathValue("video")
	if id == "" || q.Method == "POST" {
		c, e := r.requireClaims(q)
		if e != nil {
			writeError(w, 401, e)
			return
		}
		user = c.Subject
	}
	if q.Method == "POST" {
		q.Body = http.MaxBytesReader(w, q.Body, 4096)
		if readJSON(q, &in) != nil {
			writeError(w, 400, errors.New("请求格式错误"))
			return
		}
		in.Text = strings.TrimSpace(in.Text)
		if !strings.HasSuffix(q.URL.Path, "/follow") && (in.Text == "" || len([]rune(in.Text)) > 500) {
			writeError(w, 400, errors.New("请输入 1 至 500 字"))
			return
		}
	}
	s := r.app.Store
	switch q.URL.Path {
	case "/api/v1/me":
		d, e := s.Dashboard(user)
		if e != nil {
			writeError(w, 500, e)
			return
		}
		ids, e := s.Following(user)
		err = e
		result = map[string]any{"stats": d, "following": ids}
	case "/api/v1/follow":
		if in.Creator == "" || in.Creator == user {
			writeError(w, 400, errors.New("请选择其他创作者"))
			return
		}
		err = s.Follow(user, in.Creator, in.On)
		result = map[string]bool{"following": in.On}
	case "/api/v1/assistant":
		result, err = r.app.Recommendations.Assistant(q.Context(), user, in.Text)
	default:
		result, err = s.Thread(id, user, in.Text)
	}
	if err != nil {
		writeError(w, statusCode(err), err)
		return
	}
	writeJSON(w, 200, result)
}
