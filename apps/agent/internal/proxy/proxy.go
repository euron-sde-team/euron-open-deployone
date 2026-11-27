// Package proxy runs the server's reverse proxy (Traefik) and writes its routes.
//
// Traefik runs in the host network namespace and reads routes from files in its own
// directory (file provider, watched). It never gets the Docker socket: the agent decides
// what it routes to. Certificates come from the ACME directory the control plane names,
// over the HTTP-01 challenge, and Traefik renews them on its own schedule.
package proxy

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/euron-sde-team/euron-open-deployone/apps/agent/internal/docker"
)

// ContainerName is the proxy container on every server.
const ContainerName = "d1-proxy"

const configLabel = "one.deployone.proxy-config"

var (
	routeID  = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,62}$`)
	hostname = regexp.MustCompile(`^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$`)
)

// Settings is what the control plane sends with proxy.ensure and proxy.route.
type Settings struct {
	Image             string `json:"image"`
	ACMEDirectory     string `json:"acme_directory"`
	ACMEEmail         string `json:"acme_email"`
	ACMECAPEM         string `json:"acme_ca_pem"`
	CertDurationHours int    `json:"cert_duration_hours"`
}

// Validate refuses settings the agent will not run.
func (s Settings) Validate() error {
	if s.Image == "" || strings.ContainsAny(s.Image, " \t\n") {
		return fmt.Errorf("invalid proxy image")
	}
	if !strings.HasPrefix(s.ACMEDirectory, "https://") {
		return fmt.Errorf("the ACME directory must be https")
	}
	if strings.ContainsAny(s.ACMEEmail, " \t\n\"'`") {
		return fmt.Errorf("invalid ACME email")
	}
	if s.CertDurationHours <= 0 {
		return fmt.Errorf("invalid certificate duration")
	}
	return nil
}

// Hash identifies one proxy configuration: a different hash recreates the proxy.
func (s Settings) Hash() string {
	h := sha256.Sum256([]byte(strings.Join([]string{s.Image, s.ACMEDirectory, s.ACMEEmail, s.ACMECAPEM, fmt.Sprint(s.CertDurationHours)}, "\x00")))
	return hex.EncodeToString(h[:16])
}

// Manager owns the proxy's directories under the agent's data dir.
type Manager struct {
	Docker  *docker.Client
	DataDir string
}

func (m *Manager) dir(parts ...string) string {
	return filepath.Join(append([]string{m.DataDir, "proxy"}, parts...)...)
}

// Ensure makes sure the proxy runs with exactly these settings.
func (m *Manager) Ensure(ctx context.Context, s Settings) (map[string]any, error) {
	if err := s.Validate(); err != nil {
		return nil, err
	}
	for _, d := range []string{m.dir("dynamic"), m.dir("data")} {
		if err := os.MkdirAll(d, 0o700); err != nil {
			return nil, err
		}
	}
	hash := s.Hash()
	if c, err := m.Docker.Inspect(ctx, ContainerName); err == nil {
		if c.State.Running && c.Config.Labels[configLabel] == hash {
			return map[string]any{"image": s.Image, "state": "running"}, nil
		}
		if err := m.Docker.Remove(ctx, ContainerName); err != nil && !docker.IsNotFound(err) {
			return nil, err
		}
	} else if !docker.IsNotFound(err) {
		return nil, err
	}
	if err := m.Docker.Pull(ctx, s.Image, nil, nil); err != nil {
		// The proxy image comes from a public registry by tag. If that registry (or DNS) is
		// unreachable but this server already has the image, run that copy rather than fail
		// setup over an outage that does not concern it.
		if ok, ierr := m.Docker.ImageExists(ctx, s.Image); ierr != nil || !ok {
			return nil, err
		}
		log.Printf("proxy: pulling %s failed (%v); using the copy already on this server", s.Image, err)
	}
	env := []string{}
	binds := []string{m.dir("dynamic") + ":/etc/d1/dynamic:ro", m.dir("data") + ":/data"}
	if s.ACMECAPEM != "" {
		if err := writeAtomic(m.dir("ca.pem"), []byte(s.ACMECAPEM), 0o644); err != nil {
			return nil, err
		}
		binds = append(binds, m.dir("ca.pem")+":/etc/d1/ca.pem:ro")
		env = append(env, "LEGO_CA_CERTIFICATES=/etc/d1/ca.pem")
	}
	spec := docker.CreateSpec{
		Image: s.Image,
		Cmd: []string{
			"--entrypoints.web.address=:80",
			"--entrypoints.websecure.address=:443",
			"--entrypoints.ping.address=127.0.0.1:8082",
			"--ping=true",
			"--ping.entrypoint=ping",
			"--providers.file.directory=/etc/d1/dynamic",
			"--providers.file.watch=true",
			"--certificatesresolvers.d1.acme.email=" + s.ACMEEmail,
			"--certificatesresolvers.d1.acme.storage=/data/acme.json",
			"--certificatesresolvers.d1.acme.caserver=" + s.ACMEDirectory,
			"--certificatesresolvers.d1.acme.httpchallenge.entrypoint=web",
			fmt.Sprintf("--certificatesresolvers.d1.acme.certificatesduration=%d", s.CertDurationHours),
			"--global.checknewversion=false",
			"--global.sendanonymoususage=false",
			"--log.level=INFO",
		},
		Env:    env,
		Labels: map[string]string{configLabel: hash, "one.deployone.proxy": "true"},
		HostConfig: docker.HostConfig{
			NetworkMode:   "host",
			Binds:         binds,
			RestartPolicy: map[string]string{"Name": "always"},
			SecurityOpt:   []string{"no-new-privileges"},
			LogConfig:     map[string]any{"Type": "json-file", "Config": map[string]string{"max-size": "10m", "max-file": "3"}},
		},
	}
	id, err := m.Docker.Create(ctx, ContainerName, spec)
	if err != nil {
		return nil, err
	}
	if err := m.Docker.Start(ctx, id); err != nil {
		return nil, err
	}
	if err := waitPing(ctx); err != nil {
		return nil, err
	}
	return map[string]any{"image": s.Image, "state": "started"}, nil
}

func waitPing(ctx context.Context) error {
	client := &http.Client{Timeout: 2 * time.Second}
	deadline := time.Now().Add(45 * time.Second)
	for time.Now().Before(deadline) {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, "http://127.0.0.1:8082/ping", nil)
		if resp, err := client.Do(req); err == nil {
			_ = resp.Body.Close()
			if resp.StatusCode == http.StatusOK {
				return nil
			}
		}
		time.Sleep(500 * time.Millisecond)
	}
	return fmt.Errorf("the proxy did not answer its ping within 45s")
}

// Route is one environment's routing: its hostnames to one loopback port.
type Route struct {
	ID           string
	Hosts        []string
	UpstreamPort int
	TLS          bool
}

// Validate refuses anything that is not a plain route.
func (r Route) Validate() error {
	if !routeID.MatchString(r.ID) {
		return fmt.Errorf("invalid route id")
	}
	if len(r.Hosts) == 0 {
		return fmt.Errorf("a route needs a hostname")
	}
	for _, h := range r.Hosts {
		if !hostname.MatchString(h) || len(h) > 253 {
			return fmt.Errorf("invalid hostname %q", h)
		}
	}
	if r.UpstreamPort < 1 || r.UpstreamPort > 65535 {
		return fmt.Errorf("invalid upstream port")
	}
	return nil
}

// Render produces the Traefik dynamic configuration for one route.
func (r Route) Render() string {
	rules := make([]string, len(r.Hosts))
	for i, h := range r.Hosts {
		rules[i] = "Host(`" + h + "`)"
	}
	rule := strings.Join(rules, " || ")
	var b strings.Builder
	b.WriteString("# Written by the DeployOne agent. Do not edit: the next release replaces it.\n")
	b.WriteString("http:\n  routers:\n")
	if r.TLS {
		fmt.Fprintf(&b, "    %s:\n      rule: %q\n      entryPoints: [websecure]\n      service: %s\n      tls:\n        certResolver: d1\n", r.ID, rule, r.ID)
		fmt.Fprintf(&b, "    %s-http:\n      rule: %q\n      entryPoints: [web]\n      service: %s\n      middlewares: [%s-https]\n", r.ID, rule, r.ID, r.ID)
		fmt.Fprintf(&b, "  middlewares:\n    %s-https:\n      redirectScheme:\n        scheme: https\n        permanent: true\n", r.ID)
	} else {
		fmt.Fprintf(&b, "    %s-http:\n      rule: %q\n      entryPoints: [web]\n      service: %s\n", r.ID, rule, r.ID)
	}
	fmt.Fprintf(&b, "  services:\n    %s:\n      loadBalancer:\n        passHostHeader: true\n        servers:\n          - url: \"http://127.0.0.1:%d\"\n", r.ID, r.UpstreamPort)
	return b.String()
}

var hostRule = regexp.MustCompile("Host\\(`([^`]+)`\\)")

// HostsIn lists the hostnames a rendered route file routes.
func HostsIn(content string) []string {
	var out []string
	for _, m := range hostRule.FindAllStringSubmatch(content, -1) {
		out = append(out, m[1])
	}
	return out
}

// Write writes the route atomically (Traefik never reads a half-written file). A hostname
// is routed by exactly one route: any other route file that claims one of these hosts
// (left behind by an earlier installation, or an environment that moved) is removed, so
// the proxy never has two routers for one host.
func (m *Manager) Write(r Route) error {
	if err := r.Validate(); err != nil {
		return err
	}
	if err := os.MkdirAll(m.dir("dynamic"), 0o700); err != nil {
		return err
	}
	if err := writeAtomic(m.dir("dynamic", r.ID+".yml"), []byte(r.Render()), 0o644); err != nil {
		return err
	}
	return m.dropConflicts(r)
}

func (m *Manager) dropConflicts(r Route) error {
	entries, err := os.ReadDir(m.dir("dynamic"))
	if err != nil {
		return err
	}
	mine := map[string]bool{}
	for _, h := range r.Hosts {
		mine[h] = true
	}
	for _, e := range entries {
		if e.IsDir() || e.Name() == r.ID+".yml" || !strings.HasSuffix(e.Name(), ".yml") {
			continue
		}
		raw, err := os.ReadFile(m.dir("dynamic", e.Name()))
		if err != nil {
			continue
		}
		for _, h := range HostsIn(string(raw)) {
			if mine[h] {
				if err := os.Remove(m.dir("dynamic", e.Name())); err != nil && !os.IsNotExist(err) {
					return err
				}
				break
			}
		}
	}
	return nil
}

// Delete removes a route.
func (m *Manager) Delete(id string) error {
	if !routeID.MatchString(id) {
		return fmt.Errorf("invalid route id")
	}
	err := os.Remove(m.dir("dynamic", id+".yml"))
	if os.IsNotExist(err) {
		return nil
	}
	return err
}

// writeAtomic replaces path with data through a rename. Docker recreates a missing
// bind-mount source as an empty directory when a container restarts (for example the
// proxy after the server rebooted with its state wiped), which would make every later
// rename fail; such an empty directory is removed first. A non-empty one is an error.
func writeAtomic(path string, data []byte, mode os.FileMode) error {
	if fi, err := os.Lstat(path); err == nil && fi.IsDir() {
		if err := os.Remove(path); err != nil {
			return fmt.Errorf("%s is a directory: %w", path, err)
		}
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, mode); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
