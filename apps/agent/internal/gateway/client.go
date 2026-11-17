// Package gateway is the agent's client for the control plane's agent gateway. Every
// connection is outbound; the agent never listens on a port.
package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/envelope"
)

// ErrUnauthorized means the credential was revoked (the server was registered again).
var ErrUnauthorized = errors.New("the control plane no longer accepts this agent's credential")

// Client calls the gateway.
type Client struct {
	Base    string
	AgentID string
	Secret  string
	HTTP    *http.Client
	Version string
}

// New returns a client with sane timeouts for long-polling.
func New(base, version string) *Client {
	return &Client{Base: base, Version: version, HTTP: &http.Client{Timeout: 75 * time.Second}}
}

func (c *Client) call(ctx context.Context, method, path string, body, out any) (int, error) {
	var rd io.Reader
	if body != nil {
		raw, err := json.Marshal(body)
		if err != nil {
			return 0, err
		}
		rd = bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.Base+path, rd)
	if err != nil {
		return 0, err
	}
	req.Header.Set("User-Agent", "deployone-agent/"+c.Version)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if c.Secret != "" {
		req.Header.Set("Authorization", "Bearer "+c.Secret)
		req.Header.Set("X-DeployOne-Agent", c.AgentID)
	}
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusUnauthorized {
		return resp.StatusCode, ErrUnauthorized
	}
	if resp.StatusCode >= 300 {
		msg, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		return resp.StatusCode, fmt.Errorf("gateway %s %s: %d %s", method, path, resp.StatusCode, bytes.TrimSpace(msg))
	}
	if out != nil && resp.StatusCode != http.StatusNoContent {
		return resp.StatusCode, json.NewDecoder(resp.Body).Decode(out)
	}
	return resp.StatusCode, nil
}

// EnrollRequest is what the agent tells the control plane about itself.
type EnrollRequest struct {
	EnrollmentToken string `json:"enrollment_token"`
	Hostname        string `json:"hostname"`
	Version         string `json:"version"`
	OS              string `json:"os"`
	Arch            string `json:"arch"`
	DockerVersion   string `json:"docker_version"`
}

// Credentials are issued at enrollment and stored 0600.
type Credentials struct {
	AgentID     string `json:"agent_id"`
	AgentSecret string `json:"agent_secret"`
	ServerID    string `json:"server_id"`
	SigningKey  string `json:"signing_key"`
	HeartbeatS  int    `json:"heartbeat_s"`
	PollWaitS   int    `json:"poll_wait_s"`
}

// Enroll trades the one-time token for credentials.
func (c *Client) Enroll(ctx context.Context, req EnrollRequest) (Credentials, error) {
	var out Credentials
	status, err := c.call(ctx, http.MethodPost, "/agent/v1/enroll", req, &out)
	if errors.Is(err, ErrUnauthorized) || status == http.StatusUnauthorized {
		return out, fmt.Errorf("the enrollment token was refused (used, expired or revoked): register the server again")
	}
	return out, err
}

// Heartbeat reports liveness and Docker facts.
func (c *Client) Heartbeat(ctx context.Context, body map[string]any) error {
	_, err := c.call(ctx, http.MethodPost, "/agent/v1/heartbeat", body, nil)
	return err
}

// Next long-polls for one operation; ok is false when there was none.
func (c *Client) Next(ctx context.Context, waitS int) (envelope.Envelope, bool, error) {
	var env envelope.Envelope
	status, err := c.call(ctx, http.MethodGet, fmt.Sprintf("/agent/v1/jobs/next?wait=%d", waitS), nil, &env)
	if err != nil {
		return env, false, err
	}
	return env, status == http.StatusOK, nil
}

// Result reports an operation's outcome.
func (c *Client) Result(ctx context.Context, jobID string, ok bool, result map[string]any, errMsg string) error {
	body := map[string]any{"ok": ok, "result": result}
	if errMsg != "" {
		body["error"] = errMsg
	}
	_, err := c.call(ctx, http.MethodPost, "/agent/v1/jobs/"+jobID+"/result", body, nil)
	return err
}

// LogEntry is one runtime log line.
type LogEntry struct {
	DeploymentID string `json:"deployment_id"`
	Stream       string `json:"stream"`
	TS           int64  `json:"ts"`
	Text         string `json:"text"`
}

// Logs ships a batch of runtime log lines.
func (c *Client) Logs(ctx context.Context, entries []LogEntry) error {
	_, err := c.call(ctx, http.MethodPost, "/agent/v1/logs", map[string]any{"entries": entries}, nil)
	return err
}
