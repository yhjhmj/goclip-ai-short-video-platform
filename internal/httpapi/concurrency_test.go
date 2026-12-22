package httpapi

import (
	"context"
	"fmt"
	"goclip/internal/app"
	"goclip/internal/config"
	"goclip/internal/domain"
	"io"
	"net/http"
	"net/http/httptest"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestConcurrentFeed(t *testing.T) {
	c, e := app.NewContainerWithConfig(config.Config{})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	c.Media.Put(context.Background(), "demo", strings.NewReader("abcdef"), 6, "video/mp4")
	h := NewRouter(c)
	w := httptest.NewRecorder()
	r := httptest.NewRequest("GET", "/api/v1/media/demo", nil)
	r.Header.Set("Range", "bytes=2-4")
	h.ServeHTTP(w, r)
	if w.Code != 206 || w.Body.String() != "cde" {
		t.Fatal(w.Code, w.Body.String())
	}
	for i := 0; i < 500; i++ {
		c.Store.SaveVideo(domain.Video{ID: fmt.Sprint(i), Status: domain.VideoPublished, LikeCount: int64(i)})
	}
	srv := httptest.NewServer(h)
	defer srv.Close()
	var wg sync.WaitGroup
	var times [1000]time.Duration
	start := time.Now()
	for i := 0; i < 50; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			for n := i; n < len(times); n += 50 {
				a := time.Now()
				resp, err := http.Get(srv.URL + "/api/v1/feed?user_id=" + fmt.Sprint(i))
				if err != nil {
					t.Error(err)
					return
				}
				size, err := io.Copy(io.Discard, resp.Body)
				resp.Body.Close()
				if err != nil || resp.StatusCode != 200 || size < 1000 {
					t.Error(resp.StatusCode, size, err)
					return
				}
				times[n] = time.Since(a)
			}
		}(i)
	}
	wg.Wait()
	elapsed := time.Since(start)
	sort.Slice(times[:], func(i, j int) bool { return times[i] < times[j] })
	t.Logf("500 videos 50 clients 1000 requests %.1f req/s P95 %s P99 %s", 1000/elapsed.Seconds(), times[949], times[989])
}
