package config

import "os"

type Config struct {
	Server   ServerConfig
	MySQL    MySQLConfig
	Redis    RedisConfig
	RabbitMQ RabbitMQConfig
	MinIO    MinIOConfig
	Auth     AuthConfig
}

type ServerConfig struct {
	Addr string
}

type MySQLConfig struct {
	DSN string
}

type RedisConfig struct {
	Addr string
}

type RabbitMQConfig struct {
	URL string
}

type MinIOConfig struct {
	Endpoint  string
	AccessKey string
	SecretKey string
	Bucket    string
	UseSSL    bool
}

type AuthConfig struct {
	JWTSecret string
}

func Load() Config {
	return Config{
		Server: ServerConfig{
			Addr: envOrDefault("GOCLIP_ADDR", ":8080"),
		},
		MySQL: MySQLConfig{
			DSN: os.Getenv("GOCLIP_MYSQL_DSN"),
		},
		Redis: RedisConfig{
			Addr: os.Getenv("GOCLIP_REDIS_ADDR"),
		},
		RabbitMQ: RabbitMQConfig{
			URL: os.Getenv("GOCLIP_RABBITMQ_URL"),
		},
		MinIO: MinIOConfig{
			Endpoint:  os.Getenv("GOCLIP_MINIO_ENDPOINT"),
			AccessKey: envOrDefault("GOCLIP_MINIO_ACCESS_KEY", "goclip"),
			SecretKey: envOrDefault("GOCLIP_MINIO_SECRET_KEY", "goclip123"),
			Bucket:    envOrDefault("GOCLIP_MINIO_BUCKET", "goclip-media"),
			UseSSL:    os.Getenv("GOCLIP_MINIO_USE_SSL") == "true",
		},
		Auth: AuthConfig{
			JWTSecret: envOrDefault("GOCLIP_JWT_SECRET", "goclip-dev-secret"),
		},
	}
}

func envOrDefault(key, fallback string) string {
	value := os.Getenv(key)
	if value == "" {
		return fallback
	}
	return value
}
