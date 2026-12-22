package app

import (
	"context"
	"database/sql"
	"log"
	"time"

	"goclip/internal/bus"
	"goclip/internal/config"
	"goclip/internal/domain"
	"goclip/internal/media"
	"goclip/internal/services"
	"goclip/internal/store"
)

type Container struct {
	Config          config.Config
	Store           store.Store
	DB              *sql.DB
	Bus             *bus.Bus
	Queue           services.EventQueue
	Engagement      services.EngagementCache
	Media           media.Storage
	Auth            *services.AuthService
	PipelineWorker  *services.VideoPipelineWorker
	cancelWorker    context.CancelFunc
	Users           *services.UserService
	Videos          *services.VideoService
	Interactions    *services.InteractionService
	Recommendations *services.RecommendationService
}

func NewContainer() (*Container, error) {
	return NewContainerWithConfig(config.Load())
}

func NewContainerWithConfig(cfg config.Config) (*Container, error) {
	dataStore, db, err := newStore(cfg)
	if err != nil {
		return nil, err
	}
	eventBus := bus.New()
	eventQueue, err := newEventQueue(cfg)
	if err != nil {
		if db != nil {
			_ = db.Close()
		}
		return nil, err
	}
	engagement, err := newEngagementCache(cfg)
	if err != nil {
		_ = eventQueue.Close()
		if db != nil {
			_ = db.Close()
		}
		return nil, err
	}
	mediaStorage, err := newMediaStorage(cfg)
	if err != nil {
		_ = engagement.Close()
		_ = eventQueue.Close()
		if db != nil {
			_ = db.Close()
		}
		return nil, err
	}
	container := &Container{
		Config:          cfg,
		Store:           dataStore,
		DB:              db,
		Bus:             eventBus,
		Queue:           eventQueue,
		Engagement:      engagement,
		Media:           mediaStorage,
		Auth:            services.NewAuthService(dataStore, cfg.Auth.JWTSecret),
		PipelineWorker:  services.NewVideoPipelineWorker(dataStore, eventQueue, services.RuleBasedModeration{}, services.LocalMetadataAgent{}),
		Users:           services.NewUserService(dataStore),
		Videos:          services.NewVideoService(dataStore, eventQueue, services.RuleBasedModeration{}, services.LocalMetadataAgent{}, mediaStorage),
		Interactions:    services.NewInteractionService(dataStore, eventBus, engagement),
		Recommendations: services.NewRecommendationService(dataStore, engagement),
	}
	container.PipelineWorker.Media = mediaStorage
	ctx, cancel := context.WithCancel(context.Background())
	container.cancelWorker = cancel
	if sqlStore, ok := dataStore.(*store.MySQLStore); ok {
		go container.dispatch(ctx, sqlStore)
	}
	if cfg.RabbitMQ.URL == "" {
		go container.runEmbeddedWorker(ctx)
	}
	return container, nil
}

func (c *Container) Close() error {
	if c.cancelWorker != nil {
		c.cancelWorker()
	}
	if c.Queue != nil {
		_ = c.Queue.Close()
	}
	if c.Engagement != nil {
		_ = c.Engagement.Close()
	}
	if c.Media != nil {
		_ = c.Media.Close()
	}
	if c.DB == nil {
		return nil
	}
	return c.DB.Close()
}

func (c *Container) runEmbeddedWorker(ctx context.Context) {
	for {
		if err := c.PipelineWorker.ProcessNext(ctx); err != nil {
			if ctx.Err() != nil {
				return
			}
			log.Println("embedded worker process error:", err)
		}
	}
}

func newStore(cfg config.Config) (store.Store, *sql.DB, error) {
	dsn := cfg.MySQL.DSN
	if dsn == "" {
		return store.NewMemoryStore(), nil, nil
	}
	db, err := sql.Open("mysql", dsn)
	if err != nil {
		return nil, nil, err
	}
	if err := store.ConfigureMySQL(db); err != nil {
		_ = db.Close()
		return nil, nil, err
	}
	return store.NewMySQLStore(db), db, nil
}

func newEventQueue(cfg config.Config) (services.EventQueue, error) {
	if cfg.RabbitMQ.URL == "" {
		return services.NewMemoryEventQueue(), nil
	}
	return services.NewRabbitMQEventQueue(cfg.RabbitMQ.URL)
}

func newEngagementCache(cfg config.Config) (services.EngagementCache, error) {
	if cfg.Redis.Addr == "" {
		return services.NewMemoryEngagementCache(), nil
	}
	return services.NewRedisEngagementCache(cfg.Redis.Addr)
}

func newMediaStorage(cfg config.Config) (media.Storage, error) {
	if cfg.MinIO.Endpoint == "" {
		return media.NewMemoryStorage(), nil
	}
	var lastErr error
	for attempt := 0; attempt < 15; attempt++ {
		storage, err := media.NewMinIOStorage(
			cfg.MinIO.Endpoint,
			cfg.MinIO.AccessKey,
			cfg.MinIO.SecretKey,
			cfg.MinIO.Bucket,
			cfg.MinIO.UseSSL,
		)
		if err == nil {
			return storage, nil
		}
		lastErr = err
		time.Sleep(2 * time.Second)
	}
	return nil, lastErr
}
func (c *Container) dispatch(ctx context.Context, s *store.MySQLStore) {
	for ctx.Err() == nil {
		err := s.Dispatch(ctx, func(id string) error {
			return c.Queue.Publish(ctx, domain.Event{Type: domain.EventVideoUploaded, Payload: domain.VideoUploadedPayload{VideoID: id}})
		})
		if err == nil {
			continue
		}
		if err != sql.ErrNoRows {
			log.Println("outbox:", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Second):
		}
	}
}
