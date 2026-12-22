package store

import (
	"database/sql"
	"errors"
	"goclip/internal/domain"
)

var ErrRepeated = errors.New("already recorded")

type Comment struct {
	ID     int64  `json:"id"`
	Author string `json:"author"`
	Body   string `json:"body"`
}
type Insight struct{ Videos, Views, Likes, Favorites, Comments, Followers int64 }
type Social interface {
	Follow(string, string, bool) error
	Following(string) ([]string, error)
	Thread(string, string, string) ([]Comment, error)
	Dashboard(string) (Insight, error)
}

func (s *MemoryStore) Follow(u, a string, on bool) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.users[a]; !ok {
		return ErrNotFound
	}
	if s.edges == nil {
		s.edges = map[[2]string]bool{}
	}
	k := [2]string{u, a}
	if on {
		s.edges[k] = true
	} else {
		delete(s.edges, k)
	}
	return nil
}
func (s *MemoryStore) Following(u string) ([]string, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	out := []string{}
	for k := range s.edges {
		if k[0] == u {
			out = append(out, k[1])
		}
	}
	return out, nil
}
func (s *MemoryStore) Thread(id, u, text string) ([]Comment, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	v := s.videos[id]
	if v.Status != domain.VideoPublished {
		return nil, ErrNotFound
	}
	if s.threads == nil {
		s.threads = map[string][]Comment{}
	}
	items := s.threads[id]
	if text != "" {
		v.CommentCount++
		s.videos[id] = v
		items = append(items, Comment{int64(len(items) + 1), s.users[u].Name, text})
		s.threads[id] = items
	}
	out := []Comment{}
	for i := len(items) - 1; i >= 0 && len(out) < 50; i-- {
		out = append(out, items[i])
	}
	return out, nil
}
func (s *MemoryStore) Dashboard(u string) (Insight, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	var d Insight
	for _, v := range s.videos {
		if v.AuthorID == u && v.Status == domain.VideoPublished {
			d.Videos++
			d.Views += int64(v.PlayCount)
			d.Likes += int64(v.LikeCount)
			d.Comments += int64(v.CommentCount)
			d.Favorites += int64(v.FavoriteCount)
		}
	}
	for k := range s.edges {
		if k[1] == u {
			d.Followers++
		}
	}
	return d, nil
}
func (s *MySQLStore) Follow(u, a string, on bool) error {
	if on {
		if _, err := s.GetUser(a); err != nil {
			return err
		}
		_, err := s.db.Exec(`INSERT INTO follows VALUES (?,?) ON DUPLICATE KEY UPDATE viewer=VALUES(viewer)`, u, a)
		return err
	}
	_, err := s.db.Exec(`DELETE FROM follows WHERE viewer=? AND creator=?`, u, a)
	return err
}
func (s *MySQLStore) Following(u string) ([]string, error) {
	rows, err := s.db.Query(`SELECT creator FROM follows WHERE viewer=?`, u)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []string{}
	for rows.Next() {
		var id string
		if err = rows.Scan(&id); err != nil {
			return nil, err
		}
		out = append(out, id)
	}
	return out, rows.Err()
}
func (s *MySQLStore) Thread(id, u, text string) ([]Comment, error) {
	if text != "" {
		tx, err := s.db.Begin()
		if err != nil {
			return nil, err
		}
		defer tx.Rollback()
		r, err := tx.Exec(`UPDATE videos SET comment_count=comment_count+1 WHERE id=? AND status='PUBLISHED'`, id)
		if err != nil {
			return nil, err
		}
		if n, _ := r.RowsAffected(); n != 1 {
			return nil, ErrNotFound
		}
		if _, err = tx.Exec(`INSERT INTO comments(video_id,author,body) VALUES (?,?,?)`, id, u, text); err != nil {
			return nil, err
		}
		if err = tx.Commit(); err != nil {
			return nil, err
		}
	}
	rows, err := s.db.Query(`SELECT c.id,u.name,c.body FROM comments c JOIN users u ON u.id=c.author JOIN videos v ON v.id=c.video_id WHERE c.video_id=? AND v.status='PUBLISHED' ORDER BY c.id DESC LIMIT 50`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Comment{}
	for rows.Next() {
		var c Comment
		if err = rows.Scan(&c.ID, &c.Author, &c.Body); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}
func (s *MySQLStore) Dashboard(u string) (Insight, error) {
	var d Insight
	err := s.db.QueryRow(`SELECT COUNT(*),COALESCE(SUM(play_count),0),COALESCE(SUM(like_count),0),COALESCE(SUM(favorite_count),0),COALESCE(SUM(comment_count),0),(SELECT COUNT(*) FROM follows WHERE creator=?) FROM videos WHERE author_id=? AND status='PUBLISHED'`, u, u).Scan(&d.Videos, &d.Views, &d.Likes, &d.Favorites, &d.Comments, &d.Followers)
	return d, err
}
func repeated(tx *sql.Tx, i domain.Interaction) error {
	var found int
	err := tx.QueryRow(`SELECT 1 FROM interactions WHERE user_id=? AND video_id=? AND type=? LIMIT 1`, i.UserID, i.VideoID, string(i.Type)).Scan(&found)
	if err == sql.ErrNoRows {
		return nil
	}
	if err == nil {
		return ErrRepeated
	}
	return err
}
