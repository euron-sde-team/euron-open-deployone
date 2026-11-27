// Package docker is a minimal Docker Engine API client over the local unix socket, using
// only the standard library, so the agent stays a single static binary with no
// dependencies.
package docker

import (
	"bufio"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// Client talks to dockerd on a unix socket.
type Client struct {
	http *http.Client
	base string
}

// APIError is a non-2xx answer from the Engine.
type APIError struct {
	Status  int
	Message string
}

func (e *APIError) Error() string { return fmt.Sprintf("docker: %d %s", e.Status, e.Message) }

// IsNotFound reports whether err is a 404 from the Engine.
func IsNotFound(err error) bool {
	var api *APIError
	return errors.As(err, &api) && api.Status == http.StatusNotFound
}

// New returns a client for the socket at path (usually /var/run/docker.sock).
func New(socket string) *Client {
	tr := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			var d net.Dialer
			return d.DialContext(ctx, "unix", socket)
		},
		MaxIdleConns:    8,
		IdleConnTimeout: 30 * time.Second,
	}
	return &Client{http: &http.Client{Transport: tr}, base: "http://docker/v1.43"}
}

func (c *Client) do(ctx context.Context, method, path string, query url.Values, body any, headers map[string]string) (*http.Response, error) {
	var rd io.Reader
	if body != nil {
		buf, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		rd = bytes.NewReader(buf)
	}
	u := c.base + path
	if len(query) > 0 {
		u += "?" + query.Encode()
	}
	req, err := http.NewRequestWithContext(ctx, method, u, rd)
	if err != nil {
		return nil, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode >= 300 && resp.StatusCode != http.StatusNotModified {
		defer resp.Body.Close()
		var msg struct {
			Message string `json:"message"`
		}
		raw, _ := io.ReadAll(io.LimitReader(resp.Body, 64<<10))
		if json.Unmarshal(raw, &msg) != nil || msg.Message == "" {
			msg.Message = strings.TrimSpace(string(raw))
		}
		return nil, &APIError{Status: resp.StatusCode, Message: msg.Message}
	}
	return resp, nil
}

func (c *Client) json(ctx context.Context, method, path string, query url.Values, body, out any) error {
	resp, err := c.do(ctx, method, path, query, body, nil)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if out == nil {
		_, _ = io.Copy(io.Discard, resp.Body)
		return nil
	}
	return json.NewDecoder(resp.Body).Decode(out)
}

// Info is the subset of GET /info the agent reports.
type Info struct {
	ServerVersion     string `json:"ServerVersion"`
	Containers        int    `json:"Containers"`
	ContainersRunning int    `json:"ContainersRunning"`
	Images            int    `json:"Images"`
	NCPU              int    `json:"NCPU"`
	MemTotal          int64  `json:"MemTotal"`
	Driver            string `json:"Driver"`
	OperatingSystem   string `json:"OperatingSystem"`
	Architecture      string `json:"Architecture"`
}

// Info returns daemon facts.
func (c *Client) Info(ctx context.Context) (Info, error) {
	var info Info
	err := c.json(ctx, http.MethodGet, "/info", nil, nil, &info)
	return info, err
}

// RegistryAuth is sent base64-encoded in X-Registry-Auth.
type RegistryAuth struct {
	Username      string `json:"username"`
	Password      string `json:"password"`
	ServerAddress string `json:"serveraddress"`
}

// Pull pulls image (name:tag or name@digest), streaming progress to onLine.
func (c *Client) Pull(ctx context.Context, image string, auth *RegistryAuth, onLine func(string)) error {
	q := url.Values{"fromImage": {image}}
	headers := map[string]string{}
	if auth != nil {
		raw, _ := json.Marshal(auth) //nolint:gosec // the Docker API takes registry credentials as JSON in X-Registry-Auth, sent to the local socket only
		headers["X-Registry-Auth"] = base64.URLEncoding.EncodeToString(raw)
	}
	resp, err := c.do(ctx, http.MethodPost, "/images/create", q, nil, headers)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	dec := json.NewDecoder(resp.Body)
	for {
		var msg struct {
			Status string `json:"status"`
			ID     string `json:"id"`
			Error  string `json:"error"`
		}
		if err := dec.Decode(&msg); err != nil {
			if errors.Is(err, io.EOF) {
				return nil
			}
			return err
		}
		if msg.Error != "" {
			return fmt.Errorf("pull %s: %s", image, msg.Error)
		}
		if onLine != nil && msg.Status != "" && !strings.HasPrefix(msg.Status, "Downloading") && !strings.HasPrefix(msg.Status, "Extracting") {
			onLine(strings.TrimSpace(msg.ID + " " + msg.Status))
		}
	}
}

// PortBinding is one published port.
type PortBinding struct {
	HostIP   string `json:"HostIp"`
	HostPort string `json:"HostPort"`
}

// HostConfig is the subset of container host settings the agent sets.
type HostConfig struct {
	NetworkMode   string                   `json:"NetworkMode,omitempty"`
	PortBindings  map[string][]PortBinding `json:"PortBindings,omitempty"`
	Binds         []string                 `json:"Binds,omitempty"`
	RestartPolicy map[string]string        `json:"RestartPolicy,omitempty"`
	Memory        int64                    `json:"Memory,omitempty"`
	SecurityOpt   []string                 `json:"SecurityOpt,omitempty"`
	LogConfig     map[string]any           `json:"LogConfig,omitempty"`
	Privileged    bool                     `json:"Privileged"`
}

// CreateSpec is the body of POST /containers/create.
type CreateSpec struct {
	Image        string              `json:"Image"`
	Cmd          []string            `json:"Cmd,omitempty"`
	Env          []string            `json:"Env,omitempty"`
	Labels       map[string]string   `json:"Labels,omitempty"`
	ExposedPorts map[string]struct{} `json:"ExposedPorts,omitempty"`
	HostConfig   HostConfig          `json:"HostConfig"`
}

// Create creates a container and returns its id.
func (c *Client) Create(ctx context.Context, name string, spec CreateSpec) (string, error) {
	var out struct {
		ID string `json:"Id"`
	}
	err := c.json(ctx, http.MethodPost, "/containers/create", url.Values{"name": {name}}, spec, &out)
	return out.ID, err
}

// Start starts a container.
func (c *Client) Start(ctx context.Context, id string) error {
	return c.json(ctx, http.MethodPost, "/containers/"+url.PathEscape(id)+"/start", nil, nil, nil)
}

// Stop stops a container (already stopped is fine).
func (c *Client) Stop(ctx context.Context, id string, timeout int) error {
	return c.json(ctx, http.MethodPost, "/containers/"+url.PathEscape(id)+"/stop", url.Values{"t": {strconv.Itoa(timeout)}}, nil, nil)
}

// Remove force-removes a container.
func (c *Client) Remove(ctx context.Context, id string) error {
	return c.json(ctx, http.MethodDelete, "/containers/"+url.PathEscape(id), url.Values{"force": {"1"}}, nil, nil)
}

// Inspected is the subset of GET /containers/{id}/json the agent reads.
type Inspected struct {
	ID    string `json:"Id"`
	Name  string `json:"Name"`
	State struct {
		Running   bool   `json:"Running"`
		Status    string `json:"Status"`
		ExitCode  int    `json:"ExitCode"`
		StartedAt string `json:"StartedAt"`
	} `json:"State"`
	Config struct {
		Image  string            `json:"Image"`
		Labels map[string]string `json:"Labels"`
	} `json:"Config"`
	NetworkSettings struct {
		Ports map[string][]PortBinding `json:"Ports"`
	} `json:"NetworkSettings"`
}

// Inspect returns a container's state.
func (c *Client) Inspect(ctx context.Context, id string) (Inspected, error) {
	var out Inspected
	err := c.json(ctx, http.MethodGet, "/containers/"+url.PathEscape(id)+"/json", nil, nil, &out)
	return out, err
}

// ImageExists reports whether image (a name:tag or an id) is already on this host.
func (c *Client) ImageExists(ctx context.Context, image string) (bool, error) {
	var out struct {
		ID string `json:"Id"`
	}
	err := c.json(ctx, http.MethodGet, "/images/"+url.PathEscape(image)+"/json", nil, nil, &out)
	if IsNotFound(err) {
		return false, nil
	}
	return err == nil, err
}

// Summary is one row of GET /containers/json.
type Summary struct {
	ID     string            `json:"Id"`
	Names  []string          `json:"Names"`
	State  string            `json:"State"`
	Labels map[string]string `json:"Labels"`
}

// List lists containers carrying label (key=value).
func (c *Client) List(ctx context.Context, label string, all bool) ([]Summary, error) {
	filters, _ := json.Marshal(map[string][]string{"label": {label}})
	q := url.Values{"filters": {string(filters)}}
	if all {
		q.Set("all", "1")
	}
	var out []Summary
	err := c.json(ctx, http.MethodGet, "/containers/json", q, nil, &out)
	return out, err
}

// LogLine is one demultiplexed log line.
type LogLine struct {
	Stream string
	TS     time.Time
	Text   string
}

// Logs streams a container's logs (follow, with timestamps) to onLine until ctx ends or
// the container stops. since is a Unix timestamp (0: from the start).
func (c *Client) Logs(ctx context.Context, id string, follow bool, since int64, tail string, onLine func(LogLine)) error {
	q := url.Values{"stdout": {"1"}, "stderr": {"1"}, "timestamps": {"1"}}
	if follow {
		q.Set("follow", "1")
	}
	if since > 0 {
		q.Set("since", strconv.FormatInt(since, 10))
	}
	if tail != "" {
		q.Set("tail", tail)
	}
	resp, err := c.do(ctx, http.MethodGet, "/containers/"+url.PathEscape(id)+"/logs", q, nil, nil)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return Demux(resp.Body, onLine)
}

// Demux splits Docker's multiplexed log stream (8-byte frame headers) into lines.
func Demux(r io.Reader, onLine func(LogLine)) error {
	br := bufio.NewReaderSize(r, 64<<10)
	header := make([]byte, 8)
	pending := map[byte]string{}
	for {
		if _, err := io.ReadFull(br, header); err != nil {
			for stream, rest := range pending {
				if rest != "" {
					emit(stream, rest, onLine)
				}
			}
			if errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) {
				return nil
			}
			return err
		}
		size := binary.BigEndian.Uint32(header[4:])
		if size > 16<<20 {
			return fmt.Errorf("log frame of %d bytes", size)
		}
		frame := make([]byte, size)
		if _, err := io.ReadFull(br, frame); err != nil {
			return nil
		}
		stream := header[0]
		text := pending[stream] + string(frame)
		parts := strings.Split(text, "\n")
		pending[stream] = parts[len(parts)-1]
		for _, line := range parts[:len(parts)-1] {
			emit(stream, line, onLine)
		}
	}
}

func emit(stream byte, line string, onLine func(LogLine)) {
	name := "stdout"
	if stream == 2 {
		name = "stderr"
	}
	ts := time.Now().UTC()
	if sp := strings.IndexByte(line, ' '); sp > 0 {
		if parsed, err := time.Parse(time.RFC3339Nano, line[:sp]); err == nil {
			ts, line = parsed, line[sp+1:]
		}
	}
	onLine(LogLine{Stream: name, TS: ts, Text: strings.TrimRight(line, "\r")})
}
