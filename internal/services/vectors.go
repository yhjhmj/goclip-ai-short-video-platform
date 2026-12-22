package services

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"goclip/internal/domain"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

func enabledVectors() bool {
	return os.Getenv("GOCLIP_QDRANT_URL") != "" && os.Getenv("GOCLIP_EMBED_URL") != "" && os.Getenv("GOCLIP_EMBED_MODEL") != ""
}
func vectorDB(ctx context.Context, method, path string, data, out any) error {
	b, err := json.Marshal(data)
	if err != nil {
		return err
	}
	base := strings.TrimRight(os.Getenv("GOCLIP_QDRANT_URL"), "/") + fmt.Sprintf("/collections/goclip_%x", sha256.Sum256([]byte(os.Getenv("GOCLIP_EMBED_MODEL"))))
	req, err := http.NewRequestWithContext(ctx, method, base+path, bytes.NewReader(b))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if k := os.Getenv("GOCLIP_QDRANT_KEY"); k != "" {
		req.Header.Set("api-key", k)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode == 409 && path == "" {
		return nil
	}
	if res.StatusCode != 200 {
		return fmt.Errorf("qdrant HTTP %d", res.StatusCode)
	}
	if out != nil {
		return json.NewDecoder(io.LimitReader(res.Body, 2<<20)).Decode(out)
	}
	return nil
}
func embed(ctx context.Context, text []string) ([][]float32, error) {
	b, _ := json.Marshal(map[string]any{"model": os.Getenv("GOCLIP_EMBED_MODEL"), "input": text})
	var reply struct {
		Data []struct {
			Index     int
			Embedding []float32
		}
	}
	if err := modelRequest(ctx, "EMBED", "application/json", bytes.NewReader(b), &reply); err != nil {
		return nil, err
	}
	vectors := make([][]float32, len(text))
	if len(reply.Data) != len(text) {
		return nil, fmt.Errorf("incomplete embedding batch")
	}
	for _, d := range reply.Data {
		if d.Index < 0 || d.Index >= len(text) || vectors[d.Index] != nil || len(d.Embedding) == 0 {
			return nil, fmt.Errorf("invalid embedding")
		}
		vectors[d.Index] = d.Embedding
	}
	return vectors, nil
}
func description(v domain.Video) string {
	return strings.Join([]string{v.Title, v.Description, v.Summary, strings.Join(v.Tags, " ")}, " ")
}
func (w *VideoPipelineWorker) indexVideo(ctx context.Context, v domain.Video) error {
	if !enabledVectors() || v.Status != domain.VideoPublished || v.RiskLevel == "HIGH" {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	texts := []string{description(v)}
	if w.Media != nil && v.PreviewURL != "" {
		if r, _, err := w.Media.Get(ctx, transcriptKey(v.ID)); err == nil {
			defer r.Close()
			var parts []Segment
			if err = json.NewDecoder(io.LimitReader(r, 8<<20)).Decode(&parts); err != nil {
				return err
			}
			for _, s := range parts {
				texts = append(texts, s.Text)
			}
		}
	}
	for base := 0; base < len(texts); base += 16 {
		batch := texts[base:min(base+16, len(texts))]
		for i, t := range batch {
			if runes := []rune(t); len(runes) > 1500 {
				batch[i] = string(runes[:1500])
			}
		}
		vec, err := embed(ctx, batch)
		if err != nil {
			return err
		}
		if base == 0 {
			if err = vectorDB(ctx, "PUT", "", map[string]any{"vectors": map[string]any{"size": len(vec[0]), "distance": "Cosine"}}, nil); err != nil {
				return err
			}
		}
		points := []any{}
		for i, x := range vec {
			n := base + i
			key := sha256.Sum256([]byte(fmt.Sprintf("%s:%d", v.ID, n)))
			points = append(points, map[string]any{"id": fmt.Sprintf("%x", key[:16]), "vector": x, "payload": map[string]any{"video": v.ID, "part": n - 1, "metadata": n == 0}})
		}
		if err = vectorDB(ctx, "PUT", "/points?wait=true", map[string]any{"points": points}, nil); err != nil {
			return err
		}
	}
	return nil
}

type semanticHit struct {
	Score   float64
	Payload struct {
		Video    string
		Part     int
		Metadata bool
	}
}

func nearest(ctx context.Context, text, id string, metadata bool) []semanticHit {
	if !enabledVectors() || strings.TrimSpace(text) == "" {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	vec, err := embed(ctx, []string{text})
	if err != nil {
		return nil
	}
	query := map[string]any{"vector": vec[0], "with_payload": true, "limit": 40, "score_threshold": 0.35}
	if id != "" {
		query["filter"] = map[string]any{"must": []any{map[string]any{"key": "video", "match": map[string]string{"value": id}}, map[string]any{"key": "metadata", "match": map[string]bool{"value": false}}}}
	} else if metadata {
		query["filter"] = map[string]any{"must": []any{map[string]any{"key": "metadata", "match": map[string]bool{"value": true}}}}
	}
	var out struct{ Result []semanticHit }
	if vectorDB(ctx, "POST", "/points/search", query, &out) != nil {
		return nil
	}
	return out.Result
}
func sources(ctx context.Context, id, q string, parts []Segment) []Segment {
	out := []Segment{}
	seen := map[Segment]bool{}
	for _, h := range nearest(ctx, q, id, false) {
		i := h.Payload.Part
		if h.Payload.Video == id && !h.Payload.Metadata && i >= 0 && i < len(parts) && !seen[parts[i]] {
			out = append(out, parts[i])
			seen[parts[i]] = true
			if len(out) == 2 {
				break
			}
		}
	}
	for _, s := range retrieve(q, parts) {
		if !seen[s] {
			out = append(out, s)
			if len(out) == 4 {
				break
			}
		}
	}
	return out
}
func (s *RecommendationService) Search(ctx context.Context, q string) ([]domain.Video, error) {
	videos, err := s.store.ListPublishedVideos()
	if err != nil {
		return nil, err
	}
	out := []domain.Video{}
	seen := map[string]bool{}
	add := func(v domain.Video) {
		if !seen[v.ID] && v.Status == domain.VideoPublished && v.RiskLevel != "HIGH" && len(out) < 20 {
			seen[v.ID] = true
			out = append(out, v)
		}
	}
	for _, h := range nearest(ctx, q, "", false) {
		if !seen[h.Payload.Video] {
			if v, e := s.store.GetVideo(h.Payload.Video); e == nil {
				add(v)
			}
		}
		if len(out) == 20 {
			break
		}
	}
	for _, v := range videos {
		if len(retrieve(q, []Segment{{Text: description(v)}})) > 0 {
			add(v)
		}
	}
	return out, nil
}
