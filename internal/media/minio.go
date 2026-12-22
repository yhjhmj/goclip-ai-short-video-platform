package media

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type MinIOStorage struct {
	client    *http.Client
	baseURL   *url.URL
	accessKey string
	secretKey string
	bucket    string
}

func NewMinIOStorage(endpoint, accessKey, secretKey, bucket string, secure bool) (*MinIOStorage, error) {
	scheme := "http"
	if secure {
		scheme = "https"
	}
	baseURL, err := url.Parse(scheme + "://" + endpoint)
	if err != nil {
		return nil, err
	}
	storage := &MinIOStorage{
		client:    &http.Client{Timeout: 2 * time.Minute},
		baseURL:   baseURL,
		accessKey: accessKey,
		secretKey: secretKey,
		bucket:    bucket,
	}
	if err := storage.ensureBucket(context.Background()); err != nil {
		return nil, err
	}
	return storage, nil
}

func (s *MinIOStorage) Put(ctx context.Context, key string, reader io.Reader, size int64, contentType string) error {
	req, err := s.newRequest(ctx, http.MethodPut, key, reader)
	if err != nil {
		return err
	}
	req.ContentLength = size
	req.Header.Set("Content-Type", contentType)
	return s.do(req)
}

func (s *MinIOStorage) Get(ctx context.Context, key string) (io.ReadCloser, string, error) {
	return s.read(ctx, key, "", nil)
}
func (s *MinIOStorage) ServeRange(w http.ResponseWriter, r *http.Request, key string) error {
	body, typ, err := s.read(r.Context(), key, r.Header.Get("Range"), w)
	if err != nil {
		return err
	}
	defer body.Close()
	w.Header().Set("Content-Type", typ)
	w.Header().Set("Accept-Ranges", "bytes")
	if w.Header().Get("Content-Range") != "" {
		w.WriteHeader(206)
	}
	if r.Method != "HEAD" {
		_, _ = io.Copy(w, body)
	}
	return nil
}
func (s *MinIOStorage) read(ctx context.Context, key, span string, w http.ResponseWriter) (io.ReadCloser, string, error) {
	req, err := s.newRequest(ctx, http.MethodGet, key, nil)
	if err != nil {
		return nil, "", err
	}
	if span != "" {
		req.Header.Set("Range", span)
	}
	resp, err := s.client.Do(req)
	if err != nil {
		return nil, "", err
	}
	if w != nil {
		if resp.StatusCode == 416 {
			resp.Body.Close()
			w.Header().Set("Content-Range", resp.Header.Get("Content-Range"))
			return nil, "", ErrRange
		}
		if resp.StatusCode == 200 || resp.StatusCode == 206 {
			for _, h := range []string{"Content-Range", "Content-Length", "ETag"} {
				if x := resp.Header.Get(h); x != "" {
					w.Header().Set(h, x)
				}
			}
		}
	}
	if resp.StatusCode == http.StatusNotFound {
		_ = resp.Body.Close()
		return nil, "", ErrNotFound
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		defer resp.Body.Close()
		return nil, "", fmt.Errorf("minio get failed: %s", resp.Status)
	}
	contentType := resp.Header.Get("Content-Type")
	if contentType == "" {
		contentType = mimeByKey(key)
	}
	return resp.Body, contentType, nil
}

func (s *MinIOStorage) Delete(ctx context.Context, key string) error {
	req, err := s.newRequest(ctx, http.MethodDelete, key, nil)
	if err != nil {
		return err
	}
	return s.do(req)
}

func (s *MinIOStorage) Close() error { return nil }

func (s *MinIOStorage) ensureBucket(ctx context.Context) error {
	req, err := s.newRequest(ctx, http.MethodHead, "", nil)
	if err != nil {
		return err
	}
	resp, err := s.client.Do(req)
	if err != nil {
		return err
	}
	_ = resp.Body.Close()
	if resp.StatusCode == http.StatusOK {
		return nil
	}
	if resp.StatusCode != http.StatusNotFound {
		return fmt.Errorf("minio bucket check failed: %s", resp.Status)
	}
	req, err = s.newRequest(ctx, http.MethodPut, "", nil)
	if err != nil {
		return err
	}
	return s.do(req)
}

func (s *MinIOStorage) newRequest(ctx context.Context, method, key string, body io.Reader) (*http.Request, error) {
	target := *s.baseURL
	target.Path = "/" + strings.Trim(s.bucket+"/"+strings.TrimPrefix(key, "/"), "/")
	req, err := http.NewRequestWithContext(ctx, method, target.String(), body)
	if err != nil {
		return nil, err
	}
	now := time.Now().UTC()
	payloadHash := "UNSIGNED-PAYLOAD"
	req.Header.Set("Host", target.Host)
	req.Header.Set("x-amz-content-sha256", payloadHash)
	req.Header.Set("x-amz-date", now.Format("20060102T150405Z"))
	req.Header.Set("Authorization", s.authorization(method, target, now, payloadHash))
	return req, nil
}

func (s *MinIOStorage) do(req *http.Request) error {
	resp, err := s.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("minio request failed: %s", resp.Status)
	}
	return nil
}

func (s *MinIOStorage) authorization(method string, target url.URL, now time.Time, payloadHash string) string {
	region := "us-east-1"
	scope := now.Format("20060102") + "/" + region + "/s3/aws4_request"
	canonicalHeaders := "host:" + target.Host + "\n" +
		"x-amz-content-sha256:" + payloadHash + "\n" +
		"x-amz-date:" + now.Format("20060102T150405Z") + "\n"
	canonicalRequest := strings.Join([]string{
		method, target.EscapedPath(), "", canonicalHeaders,
		"host;x-amz-content-sha256;x-amz-date", payloadHash,
	}, "\n")
	stringToSign := strings.Join([]string{
		"AWS4-HMAC-SHA256", now.Format("20060102T150405Z"), scope, sha256Hex(canonicalRequest),
	}, "\n")
	signingKey := hmacSHA256(hmacSHA256(hmacSHA256(hmacSHA256([]byte("AWS4"+s.secretKey), now.Format("20060102")), region), "s3"), "aws4_request")
	signature := hex.EncodeToString(hmacSHA256(signingKey, stringToSign))
	return fmt.Sprintf("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature=%s", s.accessKey, scope, signature)
}

func sha256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func hmacSHA256(key []byte, value string) []byte {
	mac := hmac.New(sha256.New, key)
	_, _ = mac.Write([]byte(value))
	return mac.Sum(nil)
}

func mimeByKey(key string) string {
	switch {
	case strings.HasSuffix(strings.ToLower(key), ".png"):
		return "image/png"
	case strings.HasSuffix(strings.ToLower(key), ".jpg"), strings.HasSuffix(strings.ToLower(key), ".jpeg"):
		return "image/jpeg"
	case strings.HasSuffix(strings.ToLower(key), ".mp4"):
		return "video/mp4"
	default:
		return "application/octet-stream"
	}
}
