// Package ops is the complete list of what the agent will do, and the checks each
// operation passes before it touches Docker or the proxy.
//
// There is no generic "run this" operation, no shell, and no way to add one from the
// control plane: an operation name outside Allowed is refused, and so is any parameter
// that is not exactly what the operation expects (unknown fields included). The agent
// only touches containers it created (named d1-* and labelled one.deployone.managed), only
// runs images from the registries it was configured with, never privileged, never with
// host mounts or host networking (the proxy, which it creates itself, is the exception).
package ops

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/docker"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/probe"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/proxy"
)

// Allowed is every operation the agent runs. The control plane's
// deployone/agents/models.py OPS holds the same list (a unit test compares them).
var Allowed = []string{
	"docker.info",
	"image.pull",
	"container.run",
	"container.health",
	"container.stop",
	"container.remove",
	"proxy.ensure",
	"proxy.route",
	"proxy.unroute",
	"proxy.probe",
	"tls.probe",
}

const (
	// ManagedLabel marks every container the agent created.
	ManagedLabel = "one.deployone.managed"
	// DeploymentLabel carries the deployment a container belongs to.
	DeploymentLabel = "one.deployone.deployment"
)

var (
	containerName = regexp.MustCompile(`^d1-[a-z0-9][a-z0-9-]{0,62}$`)
	envKey        = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]{0,127}$`)
	labelKey      = regexp.MustCompile(`^one\.deployone\.[a-z0-9.-]{1,60}$`)
	imageRef      = regexp.MustCompile(`^[a-z0-9][a-z0-9._:/-]{0,300}(@sha256:[a-f0-9]{64})?$`)
	hostname      = regexp.MustCompile(`^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$`)
	urlPath       = regexp.MustCompile(`^/[^\s]*$`)
)

// Docker is the part of the Docker client the operations use (a fake in tests).
type Docker interface {
	Info(ctx context.Context) (docker.Info, error)
	Pull(ctx context.Context, image string, auth *docker.RegistryAuth, onLine func(string)) error
	Create(ctx context.Context, name string, spec docker.CreateSpec) (string, error)
	Start(ctx context.Context, id string) error
	Stop(ctx context.Context, id string, timeout int) error
	Remove(ctx context.Context, id string) error
	Inspect(ctx context.Context, id string) (docker.Inspected, error)
	List(ctx context.Context, label string, all bool) ([]docker.Summary, error)
	Logs(ctx context.Context, id string, follow bool, since int64, tail string, onLine func(docker.LogLine)) error
}

// Proxy is the part of the proxy manager the operations use.
type Proxy interface {
	Ensure(ctx context.Context, s proxy.Settings) (map[string]any, error)
	Write(r proxy.Route) error
	Delete(id string) error
}

// Runner executes verified operations.
type Runner struct {
	Docker            Docker
	Proxy             Proxy
	AllowedRegistries []string
	ProbeTLS          func(ctx context.Context, host string) (probe.Cert, error)
	ProbeHTTP         func(ctx context.Context, scheme, host, path string) (probe.HTTPResult, error)
	HealthCheck       func(ctx context.Context, url string, alive func() (bool, error)) (probe.HTTPResult, error)
}

// Result is what an operation reports back.
type Result map[string]any

// Failure is an operation that ran and failed; Detail may carry log lines.
type Failure struct {
	Message string
	Detail  Result
}

func (f *Failure) Error() string { return f.Message }

func strict(raw json.RawMessage, into any) error {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(into); err != nil {
		return fmt.Errorf("invalid parameters: %w", err)
	}
	return nil
}

func allowed(op string) bool {
	for _, a := range Allowed {
		if a == op {
			return true
		}
	}
	return false
}

// Run executes one operation.
func (r *Runner) Run(ctx context.Context, op string, params json.RawMessage) (Result, error) {
	if !allowed(op) {
		return nil, fmt.Errorf("operation %q is not one this agent runs", op)
	}
	switch op {
	case "docker.info":
		return r.info(ctx, params)
	case "image.pull":
		return r.pull(ctx, params)
	case "container.run":
		return r.run(ctx, params)
	case "container.health":
		return r.health(ctx, params)
	case "container.stop", "container.remove":
		return r.stopOrRemove(ctx, op, params)
	case "proxy.ensure":
		var p struct {
			Proxy proxy.Settings `json:"proxy"`
		}
		if err := strict(params, &p); err != nil {
			return nil, err
		}
		out, err := r.Proxy.Ensure(ctx, p.Proxy)
		return Result(out), err
	case "proxy.route":
		return r.route(ctx, params)
	case "proxy.unroute":
		var p struct {
			RouteID string `json:"route_id"`
		}
		if err := strict(params, &p); err != nil {
			return nil, err
		}
		return Result{"route_id": p.RouteID}, r.Proxy.Delete(p.RouteID)
	case "proxy.probe":
		var p struct {
			Host   string `json:"host"`
			Path   string `json:"path"`
			Scheme string `json:"scheme"`
		}
		if err := strict(params, &p); err != nil {
			return nil, err
		}
		if !hostname.MatchString(p.Host) || !urlPath.MatchString(p.Path) || (p.Scheme != "http" && p.Scheme != "https") {
			return nil, fmt.Errorf("invalid probe")
		}
		cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
		defer cancel()
		res, err := r.ProbeHTTP(cctx, p.Scheme, p.Host, p.Path)
		if err != nil {
			return nil, err
		}
		return Result{"status": res.Status, "attempts": res.Attempts, "body": res.Body}, nil
	case "tls.probe":
		var p struct {
			Host string `json:"host"`
		}
		if err := strict(params, &p); err != nil {
			return nil, err
		}
		if !hostname.MatchString(p.Host) {
			return nil, fmt.Errorf("invalid hostname")
		}
		cert, err := r.ProbeTLS(ctx, p.Host)
		if err != nil {
			return nil, err
		}
		return Result{"subject": cert.Subject, "issuer": cert.Issuer, "serial": cert.Serial, "not_before": cert.NotBefore, "not_after": cert.NotAfter, "dns_names": cert.DNSNames}, nil
	}
	return nil, fmt.Errorf("operation %q is not implemented", op)
}

func (r *Runner) info(ctx context.Context, params json.RawMessage) (Result, error) {
	var p struct{}
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	info, err := r.Docker.Info(ctx)
	if err != nil {
		return nil, err
	}
	managed, _ := r.Docker.List(ctx, ManagedLabel+"=true", false)
	return Result{
		"server_version":     info.ServerVersion,
		"containers":         info.Containers,
		"containers_running": info.ContainersRunning,
		"managed_running":    len(managed),
		"images":             info.Images,
		"cpus":               info.NCPU,
		"memory_bytes":       info.MemTotal,
		"storage_driver":     info.Driver,
		"os":                 info.OperatingSystem,
		"arch":               info.Architecture,
	}, nil
}

func (r *Runner) imageAllowed(image string) error {
	if !imageRef.MatchString(image) {
		return fmt.Errorf("invalid image reference")
	}
	for _, reg := range r.AllowedRegistries {
		if strings.HasPrefix(image, strings.TrimSuffix(reg, "/")+"/") {
			return nil
		}
	}
	return fmt.Errorf("image %s is not from a registry this agent pulls from", image)
}

func (r *Runner) pull(ctx context.Context, params json.RawMessage) (Result, error) {
	var p struct {
		Image string `json:"image"`
		Auth  *struct {
			Server   string `json:"server"`
			Username string `json:"username"`
			Password string `json:"password"`
		} `json:"auth"`
	}
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	if err := r.imageAllowed(p.Image); err != nil {
		return nil, err
	}
	var auth *docker.RegistryAuth
	if p.Auth != nil {
		auth = &docker.RegistryAuth{Username: p.Auth.Username, Password: p.Auth.Password, ServerAddress: p.Auth.Server}
	}
	var lines []string
	err := r.Docker.Pull(ctx, p.Image, auth, func(l string) {
		if len(lines) < 50 {
			lines = append(lines, l)
		}
	})
	if err != nil {
		return nil, err
	}
	return Result{"image": p.Image, "lines": lines}, nil
}

type runParams struct {
	Name          string            `json:"name"`
	Image         string            `json:"image"`
	DeploymentID  string            `json:"deployment_id"`
	ContainerPort int               `json:"container_port"`
	Env           map[string]string `json:"env"`
	Labels        map[string]string `json:"labels"`
	MemoryMB      *int              `json:"memory_mb"`
}

// ValidateRun is exported for tests: the checks container.run applies.
func (r *Runner) ValidateRun(p runParams) error {
	if !containerName.MatchString(p.Name) {
		return fmt.Errorf("container names must match d1-*")
	}
	if err := r.imageAllowed(p.Image); err != nil {
		return err
	}
	if p.ContainerPort < 1 || p.ContainerPort > 65535 {
		return fmt.Errorf("invalid container port")
	}
	if p.DeploymentID == "" || len(p.DeploymentID) > 64 {
		return fmt.Errorf("invalid deployment id")
	}
	for k := range p.Env {
		if !envKey.MatchString(k) {
			return fmt.Errorf("invalid environment variable name %q", k)
		}
	}
	for k := range p.Labels {
		if !labelKey.MatchString(k) || k == ManagedLabel || k == DeploymentLabel {
			return fmt.Errorf("label %q is not allowed", k)
		}
	}
	return nil
}

func (r *Runner) run(ctx context.Context, params json.RawMessage) (Result, error) {
	var p runParams
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	if err := r.ValidateRun(p); err != nil {
		return nil, err
	}
	if existing, err := r.Docker.Inspect(ctx, p.Name); err == nil {
		if existing.Config.Labels[ManagedLabel] != "true" {
			return nil, fmt.Errorf("a container named %s exists and was not created by DeployOne", p.Name)
		}
		_ = r.Docker.Remove(ctx, p.Name)
	}
	env := make([]string, 0, len(p.Env))
	for k, v := range p.Env {
		env = append(env, k+"="+v)
	}
	labels := map[string]string{ManagedLabel: "true", DeploymentLabel: p.DeploymentID}
	for k, v := range p.Labels {
		labels[k] = v
	}
	port := strconv.Itoa(p.ContainerPort) + "/tcp"
	hc := docker.HostConfig{
		PortBindings:  map[string][]docker.PortBinding{port: {{HostIP: "127.0.0.1", HostPort: ""}}},
		RestartPolicy: map[string]string{"Name": "unless-stopped"},
		SecurityOpt:   []string{"no-new-privileges"},
		LogConfig:     map[string]any{"Type": "json-file", "Config": map[string]string{"max-size": "10m", "max-file": "3"}},
		Privileged:    false,
	}
	if p.MemoryMB != nil {
		hc.Memory = int64(*p.MemoryMB) << 20
	}
	id, err := r.Docker.Create(ctx, p.Name, docker.CreateSpec{
		Image:        p.Image,
		Env:          env,
		Labels:       labels,
		ExposedPorts: map[string]struct{}{port: {}},
		HostConfig:   hc,
	})
	if err != nil {
		return nil, err
	}
	if err := r.Docker.Start(ctx, id); err != nil {
		_ = r.Docker.Remove(ctx, id)
		return nil, err
	}
	var hostPort string
	for i := 0; i < 20 && hostPort == ""; i++ {
		c, err := r.Docker.Inspect(ctx, id)
		if err != nil {
			return nil, err
		}
		if b := c.NetworkSettings.Ports[port]; len(b) > 0 {
			hostPort = b[0].HostPort
		}
		if hostPort == "" {
			time.Sleep(100 * time.Millisecond)
		}
	}
	n, err := strconv.Atoi(hostPort)
	if err != nil {
		return nil, fmt.Errorf("the container did not get a published port")
	}
	return Result{"container_id": id, "host_port": n}, nil
}

func (r *Runner) managed(ctx context.Context, name string) (docker.Inspected, error) {
	if !containerName.MatchString(name) {
		return docker.Inspected{}, fmt.Errorf("container names must match d1-*")
	}
	c, err := r.Docker.Inspect(ctx, name)
	if err != nil {
		return c, err
	}
	if c.Config.Labels[ManagedLabel] != "true" {
		return c, fmt.Errorf("%s was not created by DeployOne", name)
	}
	return c, nil
}

func (r *Runner) tail(ctx context.Context, name string) []string {
	var lines []string
	cctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	_ = r.Docker.Logs(cctx, name, false, 0, "40", func(l docker.LogLine) { lines = append(lines, l.Text) })
	return lines
}

func (r *Runner) health(ctx context.Context, params json.RawMessage) (Result, error) {
	var p struct {
		Name     string `json:"name"`
		HostPort int    `json:"host_port"`
		Path     string `json:"path"`
		TimeoutS int    `json:"timeout_s"`
	}
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	if _, err := r.managed(ctx, p.Name); err != nil {
		return nil, err
	}
	if !urlPath.MatchString(p.Path) || p.HostPort < 1 || p.HostPort > 65535 || p.TimeoutS < 1 || p.TimeoutS > 1800 {
		return nil, fmt.Errorf("invalid health check")
	}
	cctx, cancel := context.WithTimeout(ctx, time.Duration(p.TimeoutS)*time.Second)
	defer cancel()
	alive := func() (bool, error) {
		c, err := r.Docker.Inspect(ctx, p.Name)
		return c.State.Running, err
	}
	res, err := r.HealthCheck(cctx, fmt.Sprintf("http://127.0.0.1:%d%s", p.HostPort, p.Path), alive)
	if err != nil {
		return nil, &Failure{Message: err.Error(), Detail: Result{"logs": r.tail(ctx, p.Name)}}
	}
	return Result{"status": res.Status, "attempts": res.Attempts}, nil
}

func (r *Runner) stopOrRemove(ctx context.Context, op string, params json.RawMessage) (Result, error) {
	var p struct {
		Name string `json:"name"`
	}
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	if _, err := r.managed(ctx, p.Name); err != nil {
		if docker.IsNotFound(err) {
			return Result{"name": p.Name, "state": "absent"}, nil
		}
		return nil, err
	}
	if op == "container.stop" {
		if err := r.Docker.Stop(ctx, p.Name, 10); err != nil && !docker.IsNotFound(err) {
			return nil, err
		}
		return Result{"name": p.Name, "state": "stopped"}, nil
	}
	if err := r.Docker.Remove(ctx, p.Name); err != nil && !docker.IsNotFound(err) {
		return nil, err
	}
	return Result{"name": p.Name, "state": "removed"}, nil
}

func (r *Runner) route(ctx context.Context, params json.RawMessage) (Result, error) {
	var p struct {
		RouteID      string         `json:"route_id"`
		Hosts        []string       `json:"hosts"`
		UpstreamPort int            `json:"upstream_port"`
		TLS          bool           `json:"tls"`
		Proxy        proxy.Settings `json:"proxy"`
	}
	if err := strict(params, &p); err != nil {
		return nil, err
	}
	route := proxy.Route{ID: p.RouteID, Hosts: p.Hosts, UpstreamPort: p.UpstreamPort, TLS: p.TLS}
	if err := route.Validate(); err != nil {
		return nil, err
	}
	if _, err := r.Proxy.Ensure(ctx, p.Proxy); err != nil {
		return nil, err
	}
	if err := r.Proxy.Write(route); err != nil {
		return nil, err
	}
	return Result{"route_id": p.RouteID, "hosts": p.Hosts, "upstream_port": p.UpstreamPort}, nil
}
