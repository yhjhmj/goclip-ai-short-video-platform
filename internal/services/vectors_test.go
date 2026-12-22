package services

import (
	"context"
	"fmt"
	"goclip/internal/domain"
	"goclip/internal/store"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestVectorSearchAndFallback(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/embed":
			fmt.Fprint(w, `{"data":[{"index":0,"embedding":[1,0]}]}`)
		case strings.HasSuffix(r.URL.Path, "/points/search"):
			fmt.Fprint(w, `{"result":[{"score":0.99,"payload":{"video":"removed","part":0}},{"score":0.9,"payload":{"video":"a","part":1}}]}`)
		default:
			fmt.Fprint(w, `{"result":true}`)
		}
	}))
	defer server.Close()
	t.Setenv("GOCLIP_QDRANT_URL", server.URL)
	t.Setenv("GOCLIP_EMBED_URL", server.URL+"/embed")
	t.Setenv("GOCLIP_EMBED_MODEL", "mock")
	t.Setenv("GOCLIP_EMBED_KEY", "")
	t.Setenv("GOCLIP_QDRANT_KEY", "")
	ctx := context.Background()
	db := store.NewMemoryStore()
	svc := NewRecommendationService(db, nil)
	v := domain.Video{ID: "a", Title: "Redis", Status: domain.VideoPublished}
	if err := db.SaveVideo(v); err != nil {
		t.Fatal(err)
	}
	if err := db.SaveVideo(domain.Video{ID: "removed", Status: domain.VideoDeleted}); err != nil {
		t.Fatal(err)
	}
	worker := VideoPipelineWorker{}
	if err := worker.indexVideo(ctx, v); err != nil {
		t.Fatal(err)
	}
	items, err := svc.Search(ctx, "缓存")
	if err != nil || len(items) != 1 || items[0].ID != "a" {
		t.Fatal(items, err)
	}
	parts := sources(ctx, "a", "缓存", []Segment{{Text: "intro"}, {Text: "Redis", Start: 3}})
	if len(parts) != 1 || parts[0].Start != 3 {
		t.Fatal(parts)
	}
	server.Close()
	items, err = svc.Search(ctx, "redis")
	if err != nil || len(items) != 1 {
		t.Fatal(items, err)
	}
}
