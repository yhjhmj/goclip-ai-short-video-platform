package media

import (
	"context"
	"fmt"
	"goclip/internal/domain"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
)

func FFmpeg() string {
	if p := os.Getenv("GOCLIP_FFMPEG"); p != "" {
		return p
	}
	if p, err := exec.LookPath("ffmpeg"); err == nil {
		return p
	}
	matches, _ := filepath.Glob(".local-media/imageio_ffmpeg/binaries/ffmpeg*.exe")
	if len(matches) > 0 {
		return matches[0]
	}
	return "ffmpeg"
}

// Transcode keeps the original object and only updates URLs after all outputs exist.
func Transcode(ctx context.Context, storage Storage, v *domain.Video) error {
	dir, err := os.MkdirTemp("", "goclip-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	src, _, err := storage.Get(ctx, v.ObjectKey)
	if err != nil {
		return err
	}
	defer src.Close()
	in := filepath.Join(dir, "input")
	f, err := os.Create(in)
	if err != nil {
		return err
	}
	_, err = io.Copy(f, src)
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	cmd := exec.CommandContext(ctx, FFmpeg(), "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file", "-i", in, "-progress", "pipe:1", "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=1280:1280:force_original_aspect_ratio=decrease:force_divisible_by=2", "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", filepath.Join(dir, "play.mp4"), "-vf", "scale=480:-2", "-frames:v", "1", filepath.Join(dir, "cover.jpg"), "-vf", "thumbnail=60,scale=480:-2", "-frames:v", "1", filepath.Join(dir, "preview.jpg"))
	progress, err := cmd.Output()
	if err != nil {
		return fmt.Errorf("ffmpeg: %w", err)
	}
	var micros int64
	for _, line := range strings.Fields(string(progress)) {
		if t, ok := strings.CutPrefix(line, "out_time_us="); ok {
			n, _ := strconv.ParseInt(t, 10, 64)
			micros = max(micros, n)
		}
	}
	prefix := "videos/" + v.ID + "/"
	for name, mime := range map[string]string{"play.mp4": "video/mp4", "cover.jpg": "image/jpeg", "preview.jpg": "image/jpeg"} {
		file, err := os.Open(filepath.Join(dir, name))
		if err != nil {
			return err
		}
		stat, err := file.Stat()
		if err == nil {
			err = storage.Put(ctx, prefix+name, file, stat.Size(), mime)
		}
		file.Close()
		if err != nil {
			return err
		}
	}
	v.DurationSec = max(1, int((micros+500000)/1000000))
	url := "/api/v1/media/" + prefix
	v.MediaURL = url + "play.mp4"
	v.CoverURL = url + "cover.jpg"
	v.PreviewURL = url + "preview.jpg"
	return nil
}
