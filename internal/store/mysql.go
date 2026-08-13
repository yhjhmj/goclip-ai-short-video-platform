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
		INSERT INTO users (id, name, created_at)
		VALUES (?, ?, ?)
		ON DUPLICATE KEY UPDATE name = VALUES(name)
	`, user.ID, user.Name, user.CreatedAt)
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

func (s *MySQLStore) SaveVideo(video domain.Video) error {
	tagsJSON, err := json.Marshal(video.Tags)
	if err != nil {
		return err
	}
	_, err = s.db.Exec(`
		INSERT INTO videos (
			id, author_id, title, description, object_key, cover_url, duration_sec, status,
			tags, summary, risk_level, review_reason, like_count, comment_count,
			favorite_count, play_count, completion_rate, created_at, updated_at
		)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
		ON DUPLICATE KEY UPDATE
			author_id = VALUES(author_id),
			title = VALUES(title),
			description = VALUES(description),
			object_key = VALUES(object_key),
			cover_url = VALUES(cover_url),
			duration_sec = VALUES(duration_sec),
			status = VALUES(status),
			tags = VALUES(tags),
			summary = VALUES(summary),
			risk_level = VALUES(risk_level),
			review_reason = VALUES(review_reason),
			updated_at = VALUES(updated_at)
	`, video.ID, video.AuthorID, video.Title, video.Description, video.ObjectKey, video.CoverURL,
		video.DurationSec, string(video.Status), tagsJSON, video.Summary, video.RiskLevel, video.ReviewReason,
		video.LikeCount, video.CommentCount, video.FavoriteCount, video.PlayCount, video.CompletionRate,
		video.CreatedAt, video.UpdatedAt)
	return err
}

func (s *MySQLStore) GetVideo(id string) (domain.Video, error) {
	video, err := scanVideo(s.db.QueryRow(`
		SELECT id, author_id, title, description, object_key, cover_url, duration_sec, status,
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
	rows, err := s.db.Query(`
		SELECT id, author_id, title, description, object_key, cover_url, duration_sec, status,
			tags, summary, risk_level, review_reason, like_count, comment_count,
			favorite_count, play_count, completion_rate, created_at, updated_at
		FROM videos
		WHERE status = ?
		ORDER BY created_at DESC
	`, string(domain.VideoPublished))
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
		ORDER BY created_at DESC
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
		&video.CoverURL,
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
