package services

import (
	"goclip/internal/bus"
	"goclip/internal/domain"
	"goclip/internal/store"
	"sync"
	"testing"
)

func TestHotVideoConcurrency(t *testing.T) {
	s := store.NewMemoryStore()
	s.SaveUser(domain.User{ID: "a"})
	s.SaveUser(domain.User{ID: "b"})
	s.SaveVideo(domain.Video{ID: "v", AuthorID: "a", Status: domain.VideoPublished})
	svc := NewInteractionService(s, bus.New(), NewMemoryEngagementCache())
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for _, kind := range []domain.InteractionType{domain.InteractionLike, domain.InteractionFavorite} {
				if _, e := svc.Create("b", "v", kind); e != nil {
					t.Error(e)
				}
			}
			s.Follow("b", "a", true)
			s.Thread("v", "b", "hello")
		}()
	}
	wg.Wait()
	d, _ := s.Dashboard("a")
	if d.Likes != 1 || d.Favorites != 1 || d.Followers != 1 || d.Comments != 100 {
		t.Fatal(d)
	}
}
