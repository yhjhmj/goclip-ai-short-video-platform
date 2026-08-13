package config

import "os"

type Config struct {
	Server   ServerConfig
	MySQL    MySQLConfig
	Redis    RedisConfig
	RabbitMQ RabbitMQConfig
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
	}
}

func envOrDefault(key, fallback string) string {
	value := os.Getenv(key)
	if value == "" {
		return fallback
	}
	return value
}
