package media

import (
	"bytes"
	"context"
	"errors"
	"io"
	"sync"
)

var ErrRange = errors.New("invalid range")
var ErrNotFound = errors.New("media not found")

type MemoryStorage struct {
	mu      sync.RWMutex
	objects map[string]memoryObject
}

type seekBody struct{ *bytes.Reader }

func (seekBody) Close() error { return nil }

type memoryObject struct {
	data        []byte
	contentType string
}

func NewMemoryStorage() *MemoryStorage {
	return &MemoryStorage{objects: make(map[string]memoryObject)}
}

func (s *MemoryStorage) Put(_ context.Context, key string, reader io.Reader, _ int64, contentType string) error {
	data, err := io.ReadAll(reader)
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.objects[key] = memoryObject{data: data, contentType: contentType}
	return nil
}

func (s *MemoryStorage) Get(_ context.Context, key string) (io.ReadCloser, string, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	object, ok := s.objects[key]
	if !ok {
		return nil, "", ErrNotFound
	}
	return seekBody{bytes.NewReader(object.data)}, object.contentType, nil
}

func (s *MemoryStorage) Delete(_ context.Context, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.objects, key)
	return nil
}

func (s *MemoryStorage) Close() error {
	return nil
}
