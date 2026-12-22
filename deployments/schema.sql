CREATE TABLE IF NOT EXISTS users (
  id VARCHAR(64) PRIMARY KEY,
  name VARCHAR(255) NOT NULL UNIQUE,
  role VARCHAR(32) NOT NULL DEFAULT 'creator',
  password_hash VARCHAR(255) NOT NULL DEFAULT '',
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
  id VARCHAR(64) PRIMARY KEY,
  author_id VARCHAR(64) NOT NULL,
  title VARCHAR(255) NOT NULL,
  description TEXT,
  object_key VARCHAR(512) NOT NULL,
  media_url VARCHAR(512),
  cover_url VARCHAR(512),
  preview_url VARCHAR(512),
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
CREATE TABLE IF NOT EXISTS video_outbox (
 video_id VARCHAR(64) PRIMARY KEY,
 due_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX pending(due_at)
);
CREATE TABLE IF NOT EXISTS follows (
 viewer VARCHAR(64) NOT NULL, creator VARCHAR(64) NOT NULL, PRIMARY KEY(viewer,creator), INDEX fans(creator)
);
CREATE TABLE IF NOT EXISTS comments (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, video_id VARCHAR(64) NOT NULL, author VARCHAR(64) NOT NULL, body VARCHAR(500) NOT NULL, INDEX thread(video_id,id)
);
