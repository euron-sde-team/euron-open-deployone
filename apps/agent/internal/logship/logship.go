// Package logship follows the logs of every running container the agent manages and
// ships them to the control plane in small batches, as they are written.
package logship

import (
	"context"
	"log"
	"sync"
	"time"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/docker"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/gateway"
)

const (
	managedLabel    = "one.deployone.managed"
	deploymentLabel = "one.deployone.deployment"
	maxLine         = 8000
	batchSize       = 500
)

// Shipper runs the followers and the sender.
type Shipper struct {
	Docker *docker.Client
	Send   func(ctx context.Context, entries []gateway.LogEntry) error

	mu        sync.Mutex
	following map[string]bool
	lastSeen  map[string]time.Time
	lines     chan gateway.LogEntry
}

// Run blocks until ctx ends.
func (s *Shipper) Run(ctx context.Context) {
	s.following = map[string]bool{}
	s.lastSeen = map[string]time.Time{}
	s.lines = make(chan gateway.LogEntry, 10_000)
	go s.sender(ctx)
	ticker := time.NewTicker(2 * time.Second)
	defer ticker.Stop()
	for {
		s.scan(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

func (s *Shipper) scan(ctx context.Context) {
	running, err := s.Docker.List(ctx, managedLabel+"=true", false)
	if err != nil {
		return
	}
	for _, c := range running {
		dep := c.Labels[deploymentLabel]
		if dep == "" || c.State != "running" {
			continue
		}
		s.mu.Lock()
		busy := s.following[c.ID]
		if !busy {
			s.following[c.ID] = true
		}
		since := s.lastSeen[c.ID]
		s.mu.Unlock()
		if !busy {
			go s.follow(ctx, c.ID, dep, since)
		}
	}
}

func (s *Shipper) follow(ctx context.Context, id, deployment string, since time.Time) {
	defer func() {
		s.mu.Lock()
		delete(s.following, id)
		s.mu.Unlock()
	}()
	var sinceUnix int64
	if !since.IsZero() {
		sinceUnix = since.Unix() + 1
	}
	err := s.Docker.Logs(ctx, id, true, sinceUnix, "", func(l docker.LogLine) {
		text := l.Text
		if len(text) > maxLine {
			text = text[:maxLine]
		}
		s.mu.Lock()
		s.lastSeen[id] = l.TS
		s.mu.Unlock()
		select {
		case s.lines <- gateway.LogEntry{DeploymentID: deployment, Stream: l.Stream, TS: l.TS.UnixMilli(), Text: text}:
		default: // the control plane is unreachable and the buffer is full: drop, never block the container
		}
	})
	if err != nil && ctx.Err() == nil {
		log.Printf("logs of %s: %v", id[:12], err)
	}
}

func (s *Shipper) sender(ctx context.Context) {
	batch := make([]gateway.LogEntry, 0, batchSize)
	flush := time.NewTicker(time.Second)
	defer flush.Stop()
	send := func() {
		if len(batch) == 0 {
			return
		}
		sctx, cancel := context.WithTimeout(ctx, 15*time.Second)
		if err := s.Send(sctx, batch); err != nil {
			log.Printf("shipping %d log lines: %v", len(batch), err)
		}
		cancel()
		batch = batch[:0]
	}
	for {
		select {
		case <-ctx.Done():
			return
		case e := <-s.lines:
			batch = append(batch, e)
			if len(batch) >= batchSize {
				send()
			}
		case <-flush.C:
			send()
		}
	}
}
