package services

import (
	"context"
	"sync"

	"goclip/internal/domain"
)

type EventQueue interface {
	Publish(ctx context.Context, event domain.Event) error
	Consume(ctx context.Context, eventType domain.EventType) (domain.Event, error)
	Close() error
}

type MemoryEventQueue struct {
	mu        sync.RWMutex
	queues    map[domain.EventType]chan domain.Event
	published map[domain.EventType]int
}

func NewMemoryEventQueue() *MemoryEventQueue {
	return &MemoryEventQueue{
		queues:    make(map[domain.EventType]chan domain.Event),
		published: make(map[domain.EventType]int),
	}
}

func (q *MemoryEventQueue) Publish(ctx context.Context, event domain.Event) error {
	ch := q.queue(event.Type)
	q.mu.Lock()
	q.published[event.Type]++
	q.mu.Unlock()
	select {
	case ch <- event:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (q *MemoryEventQueue) Consume(ctx context.Context, eventType domain.EventType) (domain.Event, error) {
	ch := q.queue(eventType)
	select {
	case event := <-ch:
		return event, nil
	case <-ctx.Done():
		return domain.Event{}, ctx.Err()
	}
}

func (q *MemoryEventQueue) PublishedCount(eventType domain.EventType) int {
	q.mu.RLock()
	defer q.mu.RUnlock()
	return q.published[eventType]
}

func (q *MemoryEventQueue) Close() error {
	return nil
}

func (q *MemoryEventQueue) queue(eventType domain.EventType) chan domain.Event {
	q.mu.RLock()
	ch, ok := q.queues[eventType]
	q.mu.RUnlock()
	if ok {
		return ch
	}
	q.mu.Lock()
	defer q.mu.Unlock()
	if ch, ok = q.queues[eventType]; ok {
		return ch
	}
	ch = make(chan domain.Event, 100)
	q.queues[eventType] = ch
	return ch
}
