package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"

	_ "github.com/go-sql-driver/mysql"

	"goclip/internal/domain"
)

type MySQLStore struct {
	db *sql.DB
}

func NewMySQLStore(db *sql.DB) *MySQLStore {
	return &MySQLStore{db: db}
}

func (s *MySQLStore) SaveUser(user domain.User) error {
	_, err := s.db.Exec(`
		INSERT INTO users (id, name, role, password_hash, created_at)
		VALUES (?, ?, ?, ?, ?)
		ON DUPLICATE KEY UPDATE name = VALUES(name), role = VALUES(role), password_hash = VALUES(password_hash)
	`, user.ID, user.Name, user.Role, user.PasswordHash, user.CreatedAt)
	return err
}

func (s *MySQLStore) GetUser(id string) (domain.User, error) {
	var user domain.User
	err := s.db.QueryRow(`
		SELECT id, name, created_at
		FROM users
		WHERE id = ?
	`, id).Scan(&user.ID, &user.Name, &user.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return domain.User{}, ErrNotFound
	}
	if err != nil {
		return domain.User{}, err
	}
	return user, nil
}

func (s *MySQLStore) GetUserByName(name string) (domain.User, error) {
	var user domain.User
	err := s.db.QueryRow(`
		SELECT id, name, role, password_hash, created_at
		FROM users
		WHERE name = ?
		LIMIT 1
	`, name).Scan(&user.ID, &user.Name, &user.Role, &user.PasswordHash, &user.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return domain.User{}, ErrNotFound
	}
	if err != nil {
		return domain.User{}, err
	}
	return user, nil
}

func (s *MySQLStore) SaveVideo(video domain.Video) error {
	if video.Status != domain.VideoUploaded {
		return saveVideo(s.db, video)
	}
	tx, err := s.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err = saveVideo(tx, video); err != nil {
		return err
	}
	if _, err = tx.Exec(`INSERT IGNORE INTO video_outbox(video_id) VALUES (?)`, video.ID); err != nil {
		return err
	}
	return tx.Commit()
}
func saveVideo(db interface {
	Exec(string, ...any) (sql.Result, error)
}, video domain.Video) error {
	tagsJSON, err := json.Marshal(video.Tags)
	if err != nil {
		return err
	}
	_, err = db.Exec(`
		INSERT INTO videos (
			id, author_id, title, description, object_key, media_url, cover_url, preview_url, duration_sec, status,
			tags, summary, risk_level, review_reason, like_count, comment_count,
			favorite_count, play_count, completion_rate, created_at, updated_at
		)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
		ON DUPLICATE KEY UPDATE
			author_id = VALUES(author_id),
			title = VALUES(title),
			description = VALUES(description),
			object_key = VALUES(object_key),
			media_url = VALUES(media_url),
			cover_url = VALUES(cover_url),
			preview_url = VALUES(preview_url),
			duration_sec = VALUES(duration_sec),
			status = VALUES(status),
			tags = VALUES(tags),
			summary = VALUES(summary),
			risk_level = VALUES(risk_level),
			review_reason = VALUES(review_reason),
			updated_at = VALUES(updated_at)
	`, video.ID, video.AuthorID, video.Title, video.Description, video.ObjectKey, video.MediaURL, video.CoverURL, video.PreviewURL,
		video.DurationSec, string(video.Status), tagsJSON, video.Summary, video.RiskLevel, video.ReviewReason,
		video.LikeCount, video.CommentCount, video.FavoriteCount, video.PlayCount, video.CompletionRate,
		video.CreatedAt, video.UpdatedAt)
	return err
}

func (s *MySQLStore) GetVideo(id string) (domain.Video, error) {
	video, err := scanVideo(s.db.QueryRow(`
		SELECT id, author_id, title, description, object_key, media_url, cover_url, preview_url, duration_sec, status,
			tags, summary, risk_level, review_reason, like_count, comment_count,
			favorite_count, play_count, completion_rate, created_at, updated_at
		FROM videos
		WHERE id = ?
	`, id))
	if errors.Is(err, sql.ErrNoRows) {
		return domain.Video{}, ErrNotFound
	}
	if err != nil {
		return domain.Video{}, err
	}
	return video, nil
}

func (s *MySQLStore) ListPublishedVideos() ([]domain.Video, error) {
	return s.candidates("ORDER BY created_at DESC LIMIT 500")
}
func (s *MySQLStore) Recall(tags []string) ([]domain.Video, error) {
	hot, err := s.candidates("ORDER BY like_count*3+favorite_count*4+play_count DESC LIMIT 100")
	if err != nil || len(tags) == 0 {
		return hot, err
	}
	raw, _ := json.Marshal(tags)
	related, err := s.candidates("AND JSON_OVERLAPS(tags, ?) ORDER BY created_at DESC LIMIT 100", string(raw))
	return append(hot, related...), err
}
func (s *MySQLStore) candidates(tail string, args ...any) ([]domain.Video, error) {
	rows, err := s.db.Query(`
		SELECT id, author_id, title, description, object_key, media_url, cover_url, preview_url, duration_sec, status,
			tags, summary, risk_level, review_reason, like_count, comment_count,
			favorite_count, play_count, completion_rate, created_at, updated_at
		FROM videos
		WHERE status = ?
		`+tail, append([]any{string(domain.VideoPublished)}, args...)...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	videos := make([]domain.Video, 0)
	for rows.Next() {
		video, err := scanVideo(rows)
		if err != nil {
			return nil, err
		}
		videos = append(videos, video)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return videos, nil
}

func (s *MySQLStore) SaveInteraction(interaction domain.Interaction) error {
	tx, err := s.db.BeginTx(context.Background(), nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()

	var videoID string
	err = tx.QueryRow(`SELECT id FROM videos WHERE id = ? FOR UPDATE`, interaction.VideoID).Scan(&videoID)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}

	if interaction.Type == domain.InteractionLike || interaction.Type == domain.InteractionFavorite {
		if err = repeated(tx, interaction); err != nil {
			return err
		}
	}
	_, err = tx.Exec(`
  INSERT INTO interactions (id, user_id, video_id, type, created_at)
		VALUES (?, ?, ?, ?, ?)
	`, interaction.ID, interaction.UserID, interaction.VideoID, string(interaction.Type), interaction.CreatedAt)
	if err != nil {
		return err
	}

	switch interaction.Type {
	case domain.InteractionView:
		_, err = tx.Exec(`UPDATE videos SET play_count = play_count + 1 WHERE id = ?`, interaction.VideoID)
	case domain.InteractionLike:
		_, err = tx.Exec(`UPDATE videos SET like_count = like_count + 1 WHERE id = ?`, interaction.VideoID)
	case domain.InteractionFavorite:
		_, err = tx.Exec(`UPDATE videos SET favorite_count = favorite_count + 1 WHERE id = ?`, interaction.VideoID)
	case domain.InteractionFinish:
		_, err = tx.Exec(`UPDATE videos SET completion_rate = (completion_rate + 1) / 2 WHERE id = ?`, interaction.VideoID)
	case domain.InteractionSkip:
		_, err = tx.Exec(`UPDATE videos SET completion_rate = completion_rate / 2 WHERE id = ?`, interaction.VideoID)
	default:
		return errors.New("invalid interaction type")
	}
	if err != nil {
		return err
	}
	return tx.Commit()
}

func (s *MySQLStore) ListInteractionsByUser(userID string) ([]domain.Interaction, error) {
	rows, err := s.db.Query(`
		SELECT id, user_id, video_id, type, created_at
		FROM interactions
		WHERE user_id = ?
		ORDER BY created_at DESC LIMIT 500
	`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	items := make([]domain.Interaction, 0)
	for rows.Next() {
		var interaction domain.Interaction
		var typ string
		if err := rows.Scan(&interaction.ID, &interaction.UserID, &interaction.VideoID, &typ, &interaction.CreatedAt); err != nil {
			return nil, err
		}
		interaction.Type = domain.InteractionType(typ)
		items = append(items, interaction)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return items, nil
}

type scanner interface {
	Scan(dest ...any) error
}

func scanVideo(row scanner) (domain.Video, error) {
	var video domain.Video
	var status string
	var tagsRaw []byte
	err := row.Scan(
		&video.ID,
		&video.AuthorID,
		&video.Title,
		&video.Description,
		&video.ObjectKey,
		&video.MediaURL,
		&video.CoverURL,
		&video.PreviewURL,
		&video.DurationSec,
		&status,
		&tagsRaw,
		&video.Summary,
		&video.RiskLevel,
		&video.ReviewReason,
		&video.LikeCount,
		&video.CommentCount,
		&video.FavoriteCount,
		&video.PlayCount,
		&video.CompletionRate,
		&video.CreatedAt,
		&video.UpdatedAt,
	)
	if err != nil {
		return domain.Video{}, err
	}
	video.Status = domain.VideoStatus(status)
	if len(tagsRaw) > 0 {
		if err := json.Unmarshal(tagsRaw, &video.Tags); err != nil {
			return domain.Video{}, err
		}
	}
	return video, nil
}

func ConfigureMySQL(db *sql.DB) error {
	db.SetConnMaxLifetime(3 * time.Minute)
	db.SetMaxOpenConns(10)
	db.SetMaxIdleConns(10)
	return db.Ping()
}

func (s *MySQLStore) WithVideoLock(ctx context.Context, id string, run func() error) error {
	c, err := s.db.Conn(ctx)
	if err != nil {
		return err
	}
	defer c.Close()
	var ok int
	if err = c.QueryRowContext(ctx, "SELECT GET_LOCK(?, 5)", id).Scan(&ok); err != nil {
		return err
	}
	if ok != 1 {
		return errors.New("video task busy")
	}
	defer c.ExecContext(context.Background(), "SELECT RELEASE_LOCK(?)", id)
	return run()
}

// Reserve pending tasks briefly. A crash before confirmation makes them eligible again.
func (s *MySQLStore) Dispatch(ctx context.Context, send func(string) error) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var id string
	err = tx.QueryRowContext(ctx, `SELECT video_id FROM video_outbox WHERE due_at<=NOW() ORDER BY due_at LIMIT 1 FOR UPDATE SKIP LOCKED`).Scan(&id)
	if err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE video_outbox SET due_at=NOW()+INTERVAL 30 SECOND WHERE video_id=?`, id); err != nil {
		return err
	}
	if err = tx.Commit(); err != nil {
		return err
	}
	if err = send(id); err != nil {
		return err
	}
	_, err = s.db.ExecContext(ctx, `DELETE FROM video_outbox WHERE video_id=?`, id)
	return err
}
