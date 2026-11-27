package docker

import (
	"bytes"
	"context"
	"encoding/binary"
	"net"
	"net/http"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func frame(stream byte, text string) []byte {
	h := make([]byte, 8)
	h[0] = stream
	binary.BigEndian.PutUint32(h[4:], uint32(len(text))) //nolint:gosec // test frames are tiny
	return append(h, text...)
}

func TestDemuxSplitsStreamsAndLines(t *testing.T) {
	var buf bytes.Buffer
	buf.Write(frame(1, "2026-11-18T05:00:00.000000000Z hello\n2026-11-18T05:00:01.000000000Z wor"))
	buf.Write(frame(2, "2026-11-18T05:00:02.000000000Z oops\n"))
	buf.Write(frame(1, "ld\n"))
	var got []LogLine
	if err := Demux(&buf, func(l LogLine) { got = append(got, l) }); err != nil {
		t.Fatal(err)
	}
	if len(got) != 3 || got[0].Text != "hello" || got[1].Stream != "stderr" || got[1].Text != "oops" || got[2].Text != "world" {
		t.Fatalf("%+v", got)
	}
	if got[0].TS.Second() != 0 || got[1].TS.Second() != 2 {
		t.Fatalf("timestamps %+v", got)
	}
}

func TestDemuxRefusesHugeFrames(t *testing.T) {
	h := make([]byte, 8)
	h[0] = 1
	binary.BigEndian.PutUint32(h[4:], 64<<20)
	if err := Demux(bytes.NewReader(h), func(LogLine) {}); err == nil {
		t.Fatal("accepted a 64 MB frame")
	}
}

func TestImageExists(t *testing.T) {
	sock := filepath.Join(t.TempDir(), "d.sock")
	ln, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{ReadHeaderTimeout: time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case strings.HasSuffix(r.URL.Path, "/images/traefik:v3.3.6/json"):
			_, _ = w.Write([]byte(`{"Id":"sha256:abc"}`))
		case strings.Contains(r.URL.Path, "/images/"):
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"message":"No such image"}`))
		default:
			w.WriteHeader(http.StatusInternalServerError)
		}
	})}
	go func() { _ = srv.Serve(ln) }()
	defer func() { _ = srv.Close() }()
	c := New(sock)
	ctx := context.Background()
	if ok, err := c.ImageExists(ctx, "traefik:v3.3.6"); err != nil || !ok {
		t.Fatalf("present image: ok=%v err=%v", ok, err)
	}
	if ok, err := c.ImageExists(ctx, "missing:1"); err != nil || ok {
		t.Fatalf("missing image: ok=%v err=%v", ok, err)
	}
}
