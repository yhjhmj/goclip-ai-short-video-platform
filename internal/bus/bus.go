package bus

import (
	"sync"

	"goclip/internal/domain"
)

type Handler func(domain.Event)

type Bus struct {
	mu       sync.RWMutex
	handlers map[domain.EventType][]Handler
}

func New() *Bus {
	return &Bus{handlers: make(map[domain.EventType][]Handler)}
}

func (b *Bus) Subscribe(eventType domain.EventType, handler Handler) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.handlers[eventType] = append(b.handlers[eventType], handler)
}

func (b *Bus) Publish(event domain.Event) {
	b.mu.RLock()
	handlers := append([]Handler(nil), b.handlers[event.Type]...)
	b.mu.RUnlock()
	for _, handler := range handlers {
		go handler(event)
	}
}
