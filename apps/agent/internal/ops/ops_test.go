package ops

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/docker"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/probe"
	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/proxy"
)

type fakeDocker struct {
	created   []docker.CreateSpec
	removed   []string
	inspected map[string]docker.Inspected
}

func (f *fakeDocker) Info(context.Context) (docker.Info, error) {
	return docker.Info{ServerVersion: "27.5.1"}, nil
}
func (f *fakeDocker) Pull(context.Context, string, *docker.RegistryAuth, func(string)) error {
	return nil
}
func (f *fakeDocker) Create(_ context.Context, name string, spec docker.CreateSpec) (string, error) {
	f.created = append(f.created, spec)
	c := docker.Inspected{ID: "c-" + name}
	c.Config.Labels = spec.Labels
	c.State.Running = true
	c.NetworkSettings.Ports = map[string][]docker.PortBinding{"8080/tcp": {{HostIP: "127.0.0.1", HostPort: "32768"}}}
	f.inspected[name] = c
	f.inspected[c.ID] = c
	return c.ID, nil
}
func (f *fakeDocker) Start(context.Context, string) error     { return nil }
func (f *fakeDocker) Stop(context.Context, string, int) error { return nil }
func (f *fakeDocker) Remove(_ context.Context, id string) error {
	f.removed = append(f.removed, id)
	return nil
}
func (f *fakeDocker) Inspect(_ context.Context, id string) (docker.Inspected, error) {
	if c, ok := f.inspected[id]; ok {
		return c, nil
	}
	return docker.Inspected{}, &docker.APIError{Status: 404, Message: "no such container"}
}
func (f *fakeDocker) List(context.Context, string, bool) ([]docker.Summary, error) { return nil, nil }
func (f *fakeDocker) Logs(_ context.Context, _ string, _ bool, _ int64, _ string, on func(docker.LogLine)) error {
	on(docker.LogLine{Text: "fatal: no config"})
	return nil
}

type fakeProxy struct{ routes []proxy.Route }

func (p *fakeProxy) Ensure(context.Context, proxy.Settings) (map[string]any, error) {
	return map[string]any{"state": "running"}, nil
}
func (p *fakeProxy) Write(r proxy.Route) error { p.routes = append(p.routes, r); return nil }
func (p *fakeProxy) Delete(string) error       { return nil }

func runner() (*Runner, *fakeDocker, *fakeProxy) {
	d := &fakeDocker{inspected: map[string]docker.Inspected{}}
	p := &fakeProxy{}
	return &Runner{
		Docker: d, Proxy: p, AllowedRegistries: []string{"registry:5000"},
		ProbeTLS: func(context.Context, string) (probe.Cert, error) { return probe.Cert{Issuer: "CN=Test CA"}, nil },
		ProbeHTTP: func(context.Context, string, string, string) (probe.HTTPResult, error) {
			return probe.HTTPResult{Status: 200}, nil
		},
		HealthCheck: func(context.Context, string, func() (bool, error)) (probe.HTTPResult, error) {
			return probe.HTTPResult{}, errors.New("no healthy answer")
		},
	}, d, p
}

func params(v any) json.RawMessage {
	raw, _ := json.Marshal(v)
	return raw
}

func TestUnknownOperationsAreRefused(t *testing.T) {
	r, _, _ := runner()
	for _, op := range []string{"shell.exec", "exec", "container.exec", "file.write", ""} {
		if _, err := r.Run(context.Background(), op, params(map[string]any{"cmd": "id"})); err == nil {
			t.Errorf("%q ran", op)
		}
	}
}

func TestUnknownParametersAreRefused(t *testing.T) {
	r, d, _ := runner()
	run := map[string]any{"name": "d1-web-1", "image": "registry:5000/a/b:b1", "deployment_id": "d", "container_port": 8080, "privileged": true}
	if _, err := r.Run(context.Background(), "container.run", params(run)); err == nil || !strings.Contains(err.Error(), "unknown field") {
		t.Fatalf("privileged flag accepted: %v", err)
	}
	if len(d.created) != 0 {
		t.Fatal("a container was created")
	}
}

func TestContainerRunIsNarrow(t *testing.T) {
	r, d, _ := runner()
	ok := map[string]any{"name": "d1-web-1", "image": "registry:5000/a/b@sha256:" + strings.Repeat("a", 64), "deployment_id": "d", "container_port": 8080, "env": map[string]string{"A": "1"}}
	out, err := r.Run(context.Background(), "container.run", params(ok))
	if err != nil || out["host_port"] != 32768 {
		t.Fatalf("%v %v", out, err)
	}
	spec := d.created[0]
	if spec.HostConfig.Privileged || spec.HostConfig.NetworkMode != "" || len(spec.HostConfig.Binds) != 0 {
		t.Fatalf("unsafe spec %+v", spec.HostConfig)
	}
	if b := spec.HostConfig.PortBindings["8080/tcp"][0]; b.HostIP != "127.0.0.1" {
		t.Fatalf("published beyond loopback: %+v", b)
	}
	if spec.Labels[ManagedLabel] != "true" || spec.Labels[DeploymentLabel] != "d" {
		t.Fatalf("labels %v", spec.Labels)
	}
	bad := []map[string]any{
		{"name": "web", "image": "registry:5000/a/b:1", "deployment_id": "d", "container_port": 1},
		{"name": "d1-x", "image": "docker.io/evil/miner:latest", "deployment_id": "d", "container_port": 1},
		{"name": "d1-x", "image": "registry:5000/a/b:1", "deployment_id": "d", "container_port": 1, "labels": map[string]string{ManagedLabel: "false"}},
		{"name": "d1-x", "image": "registry:5000/a/b:1", "deployment_id": "d", "container_port": 1, "env": map[string]string{"BAD KEY": "x"}},
	}
	for _, p := range bad {
		if _, err := r.Run(context.Background(), "container.run", params(p)); err == nil {
			t.Errorf("accepted %v", p)
		}
	}
}

func TestOnlyManagedContainersAreTouched(t *testing.T) {
	r, d, _ := runner()
	foreign := docker.Inspected{}
	foreign.Config.Labels = map[string]string{}
	d.inspected["d1-db"] = foreign
	if _, err := r.Run(context.Background(), "container.remove", params(map[string]any{"name": "d1-db"})); err == nil {
		t.Fatal("removed a container DeployOne did not create")
	}
	if _, err := r.Run(context.Background(), "container.stop", params(map[string]any{"name": "postgres"})); err == nil {
		t.Fatal("stopped a container outside d1-*")
	}
	out, err := r.Run(context.Background(), "container.remove", params(map[string]any{"name": "d1-gone"}))
	if err != nil || out["state"] != "absent" {
		t.Fatalf("%v %v", out, err)
	}
}

func TestFailedHealthReturnsTheContainersLastLines(t *testing.T) {
	r, _, _ := runner()
	_, _ = r.Run(context.Background(), "container.run", params(map[string]any{"name": "d1-web-2", "image": "registry:5000/a/b:1", "deployment_id": "d", "container_port": 8080}))
	_, err := r.Run(context.Background(), "container.health", params(map[string]any{"name": "d1-web-2", "host_port": 32768, "path": "/healthz", "timeout_s": 1}))
	var f *Failure
	if !errors.As(err, &f) || len(f.Detail["logs"].([]string)) != 1 {
		t.Fatalf("%v", err)
	}
}

func TestRouteProbeAndInfo(t *testing.T) {
	r, _, p := runner()
	route := map[string]any{"route_id": "env-1", "hosts": []string{"shop.example.test"}, "upstream_port": 32768, "tls": true,
		"proxy": map[string]any{"image": "traefik:v3.3.6", "acme_directory": "https://acme/dir", "acme_email": "o@example.test", "acme_ca_pem": nil, "cert_duration_hours": 2160}}
	if _, err := r.Run(context.Background(), "proxy.route", params(route)); err != nil || len(p.routes) != 1 {
		t.Fatalf("%v", err)
	}
	if out, err := r.Run(context.Background(), "tls.probe", params(map[string]any{"host": "shop.example.test"})); err != nil || out["issuer"] != "CN=Test CA" {
		t.Fatalf("%v %v", out, err)
	}
	if _, err := r.Run(context.Background(), "proxy.probe", params(map[string]any{"host": "shop.example.test", "path": "/", "scheme": "ftp"})); err == nil {
		t.Fatal("accepted a non-http scheme")
	}
	if out, err := r.Run(context.Background(), "docker.info", params(map[string]any{})); err != nil || out["server_version"] != "27.5.1" {
		t.Fatalf("%v %v", out, err)
	}
	if _, err := r.Run(context.Background(), "proxy.unroute", params(map[string]any{"route_id": "env-1"})); err != nil {
		t.Fatal(err)
	}
}
