// Package agent is the agent's main loop: enroll once, then heartbeat, ship logs, and
// long-poll the gateway for signed operations.
package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/docker"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/envelope"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/gateway"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/logship"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/ops"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/probe"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/proxy"
)

// Config is /etc/deployone/agent.json, written by the control plane's installer.
type Config struct {
	GatewayURL        string   `json:"gateway_url"`
	EnrollmentToken   string   `json:"enrollment_token"`
	ServerID          string   `json:"server_id"`
	DataDir           string   `json:"data_dir"`
	AllowedRegistries []string `json:"allowed_registries"`
	DockerSocket      string   `json:"docker_socket"`
}

// LoadConfig reads and checks the configuration file.
func LoadConfig(path string) (Config, error) {
	var cfg Config
	raw, err := os.ReadFile(path)
	if err != nil {
		return cfg, err
	}
	if err := json.Unmarshal(raw, &cfg); err != nil {
		return cfg, fmt.Errorf("%s: %w", path, err)
	}
	if cfg.GatewayURL == "" || cfg.ServerID == "" {
		return cfg, fmt.Errorf("%s: gateway_url and server_id are required", path)
	}
	if !strings.HasPrefix(cfg.GatewayURL, "https://") && !strings.HasPrefix(cfg.GatewayURL, "http://") {
		return cfg, fmt.Errorf("%s: gateway_url must be http(s)", path)
	}
	if cfg.DataDir == "" {
		cfg.DataDir = "/var/lib/deployone"
	}
	if cfg.DockerSocket == "" {
		cfg.DockerSocket = "/var/run/docker.sock"
	}
	cfg.GatewayURL = strings.TrimRight(cfg.GatewayURL, "/")
	return cfg, nil
}

func credentialsPath(cfg Config) string { return filepath.Join(cfg.DataDir, "credentials.json") }

func loadCredentials(cfg Config) (*gateway.Credentials, error) {
	raw, err := os.ReadFile(credentialsPath(cfg))
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var c gateway.Credentials
	if err := json.Unmarshal(raw, &c); err != nil {
		return nil, err
	}
	return &c, nil
}

func saveCredentials(cfg Config, c gateway.Credentials) error {
	if err := os.MkdirAll(cfg.DataDir, 0o700); err != nil {
		return err
	}
	raw, _ := json.Marshal(c)
	tmp := credentialsPath(cfg) + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, credentialsPath(cfg))
}

// Run is the agent process.
func Run(ctx context.Context, cfg Config, version string) error {
	dock := docker.New(cfg.DockerSocket)
	gw := gateway.New(cfg.GatewayURL, version)
	creds, err := loadCredentials(cfg)
	if err != nil {
		return err
	}
	if creds == nil || creds.ServerID != cfg.ServerID {
		if cfg.EnrollmentToken == "" {
			return fmt.Errorf("not enrolled and no enrollment token in the configuration")
		}
		host, _ := os.Hostname()
		dv := ""
		if info, err := dock.Info(ctx); err == nil {
			dv = info.ServerVersion
		}
		var enrolled gateway.Credentials
		for attempt := 1; ; attempt++ {
			enrolled, err = gw.Enroll(ctx, gateway.EnrollRequest{
				EnrollmentToken: cfg.EnrollmentToken, Hostname: host, Version: version,
				OS: runtime.GOOS, Arch: runtime.GOARCH, DockerVersion: dv,
			})
			if err == nil {
				break
			}
			if strings.Contains(err.Error(), "refused") || attempt >= 30 {
				return err
			}
			log.Printf("enrollment attempt %d: %v", attempt, err)
			time.Sleep(2 * time.Second)
		}
		if enrolled.ServerID != cfg.ServerID {
			return fmt.Errorf("enrolled for server %s, configured for %s", enrolled.ServerID, cfg.ServerID)
		}
		if err := saveCredentials(cfg, enrolled); err != nil {
			return err
		}
		creds = &enrolled
		log.Printf("enrolled as agent %s for server %s", creds.AgentID, creds.ServerID)
	}
	gw.AgentID, gw.Secret = creds.AgentID, creds.AgentSecret
	verifier, err := envelope.NewVerifier(creds.SigningKey, creds.ServerID)
	if err != nil {
		return err
	}
	runner := &ops.Runner{
		Docker:            dock,
		Proxy:             &proxy.Manager{Docker: dock, DataDir: cfg.DataDir},
		AllowedRegistries: cfg.AllowedRegistries,
		ProbeTLS:          probe.TLSInfo,
		ProbeHTTP:         probe.ThroughProxy,
		HealthCheck:       probe.UntilHealthy,
	}
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	fatal := make(chan error, 2)
	go heartbeat(ctx, gw, dock, version, creds.HeartbeatS, fatal)
	go (&logship.Shipper{Docker: dock, Send: gw.Logs}).Run(ctx)
	sem := make(chan struct{}, 4)
	wait := creds.PollWaitS
	if wait <= 0 {
		wait = 25
	}
	backoff := time.Second
	for {
		select {
		case <-ctx.Done():
			return nil
		case err := <-fatal:
			return err
		default:
		}
		env, ok, err := gw.Next(ctx, wait)
		if errors.Is(err, gateway.ErrUnauthorized) {
			return err
		}
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			log.Printf("polling the gateway: %v", err)
			time.Sleep(backoff)
			backoff = min(backoff*2, 30*time.Second)
			continue
		}
		backoff = time.Second
		if !ok {
			continue
		}
		job, err := verifier.Verify(env)
		if err != nil {
			// A forged, replayed or misaddressed envelope is never acknowledged as a job:
			// there is no job id we could trust to report against.
			log.Printf("refused an operation: %v", err)
			continue
		}
		sem <- struct{}{}
		go func(job envelope.Job) {
			defer func() { <-sem }()
			execute(ctx, gw, runner, job)
		}(job)
	}
}

func execute(ctx context.Context, gw *gateway.Client, runner *ops.Runner, job envelope.Job) {
	deadline := time.Unix(job.ExpiresAt, 0)
	jctx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	started := time.Now()
	result, err := runner.Run(jctx, job.Op, job.Params)
	msg := ""
	if err != nil {
		msg = err.Error()
		var f *ops.Failure
		if errors.As(err, &f) && f.Detail != nil {
			result = f.Detail
		}
	}
	if result == nil {
		result = ops.Result{}
	}
	log.Printf("%s %s in %s ok=%t %s", job.Op, job.ID[:8], time.Since(started).Round(time.Millisecond), err == nil, msg)
	rctx, rcancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer rcancel()
	for attempt := 0; attempt < 5; attempt++ {
		if rerr := gw.Result(rctx, job.ID, err == nil, result, msg); rerr == nil {
			return
		} else if attempt == 4 {
			log.Printf("reporting %s: %v", job.ID, rerr)
		}
		time.Sleep(time.Second)
	}
}

func heartbeat(ctx context.Context, gw *gateway.Client, dock *docker.Client, version string, everyS int, fatal chan<- error) {
	if everyS <= 0 {
		everyS = 15
	}
	host, _ := os.Hostname()
	for {
		body := map[string]any{"version": version, "hostname": host}
		if info, err := dock.Info(ctx); err == nil {
			body["docker"] = map[string]any{
				"server_version": info.ServerVersion, "containers_running": info.ContainersRunning,
				"images": info.Images, "cpus": info.NCPU, "memory_bytes": info.MemTotal, "storage_driver": info.Driver,
			}
			if managed, err := dock.List(ctx, ops.ManagedLabel+"=true", false); err == nil {
				body["containers"] = len(managed)
			}
		} else {
			body["docker"] = map[string]any{"error": err.Error()}
		}
		if err := gw.Heartbeat(ctx, body); errors.Is(err, gateway.ErrUnauthorized) {
			fatal <- err
			return
		} else if err != nil && ctx.Err() == nil {
			log.Printf("heartbeat: %v", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Duration(everyS) * time.Second):
		}
	}
}
