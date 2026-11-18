package proxy

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRouteRenderAndValidation(t *testing.T) {
	r := Route{ID: "env-1", Hosts: []string{"shop.example.test", "www.example.test"}, UpstreamPort: 32768, TLS: true}
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	out := r.Render()
	for _, want := range []string{"Host(`shop.example.test`) || Host(`www.example.test`)", "certResolver: d1", "redirectScheme", "http://127.0.0.1:32768"} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in\n%s", want, out)
		}
	}
	if hosts := HostsIn(out); len(hosts) != 4 {
		t.Errorf("hosts %v", hosts)
	}
	plain := Route{ID: "env-2", Hosts: []string{"a.test"}, UpstreamPort: 1}.Render()
	if strings.Contains(plain, "certResolver") {
		t.Error("a plain route asked for a certificate")
	}
	for _, bad := range []Route{
		{ID: "../etc", Hosts: []string{"a.test"}, UpstreamPort: 1},
		{ID: "x", Hosts: nil, UpstreamPort: 1},
		{ID: "x", Hosts: []string{"a`) || PathPrefix(`/"}, UpstreamPort: 1},
		{ID: "x", Hosts: []string{"a.test"}, UpstreamPort: 0},
	} {
		if bad.Validate() == nil {
			t.Errorf("accepted %+v", bad)
		}
	}
}

func TestAHostnameIsRoutedByOneRouteOnly(t *testing.T) {
	m := &Manager{DataDir: t.TempDir()}
	if err := m.Write(Route{ID: "old", Hosts: []string{"shop.example.test"}, UpstreamPort: 1}); err != nil {
		t.Fatal(err)
	}
	if err := m.Write(Route{ID: "other", Hosts: []string{"other.example.test"}, UpstreamPort: 2}); err != nil {
		t.Fatal(err)
	}
	if err := m.Write(Route{ID: "new", Hosts: []string{"shop.example.test"}, UpstreamPort: 3}); err != nil {
		t.Fatal(err)
	}
	entries, _ := os.ReadDir(filepath.Join(m.DataDir, "proxy", "dynamic"))
	names := []string{}
	for _, e := range entries {
		names = append(names, e.Name())
	}
	if strings.Join(names, ",") != "new.yml,other.yml" {
		t.Fatalf("routes left: %v", names)
	}
	if err := m.Delete("new"); err != nil || m.Delete("new") != nil {
		t.Fatal("delete is not idempotent")
	}
	if m.Delete("../x") == nil {
		t.Fatal("deleted outside the routes directory")
	}
}

func TestSettings(t *testing.T) {
	s := Settings{Image: "traefik:v3.3.6", ACMEDirectory: "https://acme.example/dir", ACMEEmail: "ops@example.test", CertDurationHours: 2160}
	if s.Validate() != nil {
		t.Fatal("valid settings refused")
	}
	h := s.Hash()
	s.ACMECAPEM = "x"
	if s.Hash() == h {
		t.Fatal("hash ignores the CA")
	}
	for _, bad := range []Settings{{Image: "", ACMEDirectory: "https://x", CertDurationHours: 1}, {Image: "t", ACMEDirectory: "http://x", CertDurationHours: 1}, {Image: "t", ACMEDirectory: "https://x", ACMEEmail: "a b", CertDurationHours: 1}, {Image: "t", ACMEDirectory: "https://x"}} {
		if bad.Validate() == nil {
			t.Errorf("accepted %+v", bad)
		}
	}
}

func TestWriteAtomicReplacesAnEmptyDirectoryLeftByDocker(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "ca.pem")
	if err := os.Mkdir(path, 0o750); err != nil {
		t.Fatal(err)
	}
	if err := writeAtomic(path, []byte("pem"), 0o644); err != nil {
		t.Fatalf("writeAtomic: %v", err)
	}
	if b, _ := os.ReadFile(path); string(b) != "pem" {
		t.Fatalf("got %q", b)
	}
	full := filepath.Join(dir, "full")
	if err := os.MkdirAll(filepath.Join(full, "x"), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := writeAtomic(full, []byte("pem"), 0o644); err == nil {
		t.Fatal("a non-empty directory must not be replaced")
	}
}
