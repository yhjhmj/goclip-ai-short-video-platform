package services

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"goclip/internal/domain"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

func (w *VideoPipelineWorker) analyze(ctx context.Context, v domain.Video, m *domain.MetadataResult) error {
	url := os.Getenv("GOCLIP_VISION_URL")
	if url == "" {
		return nil
	}
	content := []any{map[string]string{"type": "text", "text": "根据图片和以下用户描述生成中文 JSON，字段 title、summary 为字符串，tags 为字符串数组。仅描述可见内容。用户描述：" + v.Title + " " + v.Description}}
	for _, path := range []string{v.CoverURL, v.PreviewURL} {
		r, _, err := w.Media.Get(ctx, strings.TrimPrefix(path, "/api/v1/media/"))
		if err != nil {
			return err
		}
		b, err := io.ReadAll(io.LimitReader(r, 2<<20))
		r.Close()
		if err != nil {
			return err
		}
		content = append(content, map[string]any{"type": "image_url", "image_url": map[string]string{"url": "data:image/jpeg;base64," + base64.StdEncoding.EncodeToString(b)}})
	}
	payload, err := json.Marshal(map[string]any{"model": os.Getenv("GOCLIP_VISION_MODEL"), "messages": []any{map[string]any{"role": "user", "content": content}}, "response_format": map[string]string{"type": "json_object"}})
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", url, bytes.NewReader(payload))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if key := os.Getenv("GOCLIP_VISION_KEY"); key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	resp, err := callModel(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return fmt.Errorf("vision HTTP %d", resp.StatusCode)
	}
	var result struct {
		Choices []struct{ Message struct{ Content string } }
	}
	var out struct {
		Title, Summary string
		Tags           []string
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&result) != nil || len(result.Choices) == 0 || json.Unmarshal([]byte(result.Choices[0].Message.Content), &out) != nil || strings.TrimSpace(out.Summary) == "" || len(out.Tags) == 0 || len(out.Tags) > 20 || len(out.Summary) > 16000 || strings.TrimSpace(out.Title) == "" || len([]rune(out.Title)) > 255 {
		return fmt.Errorf("invalid vision response")
	}
	if strings.TrimSpace(v.Title) == "" {
		m.SuggestedTitle = out.Title
	}
	m.Summary = out.Summary
	m.Tags = out.Tags
	return nil
}
