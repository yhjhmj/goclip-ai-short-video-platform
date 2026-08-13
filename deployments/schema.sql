CREATE TABLE IF NOT EXISTS users (
  id VARCHAR(64) PRIMARY KEY,
  name VARCHAR(255) NOT NULL,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
  id VARCHAR(64) PRIMARY KEY,
  author_id VARCHAR(64) NOT NULL,
  title VARCHAR(255) NOT NULL,
  description TEXT,
  object_key VARCHAR(512) NOT NULL,
  cover_url VARCHAR(512),
  duration_sec INT NOT NULL DEFAULT 0,
  status VARCHAR(32) NOT NULL,
  tags JSON,
  summary TEXT,
  risk_level VARCHAR(32),
  review_reason TEXT,
  like_count BIGINT NOT NULL DEFAULT 0,
  comment_count BIGINT NOT NULL DEFAULT 0,
  favorite_count BIGINT NOT NULL DEFAULT 0,
  play_count BIGINT NOT NULL DEFAULT 0,
  completion_rate DOUBLE NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL,
  INDEX idx_videos_status_created_at (status, created_at),
  INDEX idx_videos_author_id (author_id)
);

CREATE TABLE IF NOT EXISTS interactions (
  id VARCHAR(64) PRIMARY KEY,
  user_id VARCHAR(64) NOT NULL,
  video_id VARCHAR(64) NOT NULL,
  type VARCHAR(32) NOT NULL,
  created_at DATETIME NOT NULL,
  INDEX idx_interactions_user_id (user_id),
  INDEX idx_interactions_video_id (video_id),
  CONSTRAINT fk_interactions_user_id FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_interactions_video_id FOREIGN KEY (video_id) REFERENCES videos(id)
);
