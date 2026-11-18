// Package probe checks that something answers: a new container's health endpoint, a
// route through the proxy, and the certificate the proxy serves for a hostname.
package probe

import (
	"context"
	"crypto/tls"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"time"
)

// HTTPResult is one successful answer.
type HTTPResult struct {
	Status   int    `json:"status"`
	Attempts int    `json:"attempts"`
	Body     string `json:"body"`
}

// UntilHealthy GETs url every second until it answers below 400, ctx ends, or alive
// reports the container stopped.
func UntilHealthy(ctx context.Context, url string, alive func() (bool, error)) (HTTPResult, error) {
	client := &http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	var last string
	for attempt := 1; ; attempt++ {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
		resp, err := client.Do(req)
		if err == nil {
			body, _ := io.ReadAll(io.LimitReader(resp.Body, 2048))
			_ = resp.Body.Close()
			if resp.StatusCode < 400 {
				return HTTPResult{Status: resp.StatusCode, Attempts: attempt, Body: string(body)}, nil
			}
			last = fmt.Sprintf("HTTP %d", resp.StatusCode)
		} else {
			last = err.Error()
		}
		if alive != nil {
			ok, aerr := alive()
			if aerr == nil && !ok {
				return HTTPResult{}, fmt.Errorf("the container exited before it became healthy (last answer: %s)", last)
			}
		}
		select {
		case <-ctx.Done():
			return HTTPResult{}, fmt.Errorf("no healthy answer from %s in time (last: %s)", url, last)
		case <-time.After(time.Second):
		}
	}
}

// ThroughProxy requests scheme://host/path on this machine's proxy (127.0.0.1), with the
// right Host header and SNI, retrying until it answers below 400. Certificate validity is
// not checked here (the certificate may still be in issuance): TLSInfo reports it.
func ThroughProxy(ctx context.Context, scheme, host, path string) (HTTPResult, error) {
	port := "80"
	if scheme == "https" {
		port = "443"
	}
	dialer := &net.Dialer{Timeout: 5 * time.Second}
	tr := &http.Transport{
		DialContext: func(ctx context.Context, network, _ string) (net.Conn, error) {
			return dialer.DialContext(ctx, network, "127.0.0.1:"+port)
		},
		TLSClientConfig: &tls.Config{ServerName: host, InsecureSkipVerify: true, MinVersion: tls.VersionTLS12}, //nolint:gosec // reported separately by TLSInfo
	}
	client := &http.Client{Transport: tr, Timeout: 8 * time.Second}
	var last string
	for attempt := 1; ; attempt++ {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, scheme+"://"+host+path, nil)
		resp, err := client.Do(req)
		if err == nil {
			body, _ := io.ReadAll(io.LimitReader(resp.Body, 2048))
			_ = resp.Body.Close()
			if resp.StatusCode < 400 {
				return HTTPResult{Status: resp.StatusCode, Attempts: attempt, Body: string(body)}, nil
			}
			last = fmt.Sprintf("HTTP %d", resp.StatusCode)
		} else {
			last = err.Error()
		}
		select {
		case <-ctx.Done():
			return HTTPResult{}, fmt.Errorf("%s://%s%s did not answer through the proxy (last: %s)", scheme, host, path, last)
		case <-time.After(time.Second):
		}
	}
}

// Cert describes the certificate the proxy serves for a hostname.
type Cert struct {
	Subject   string `json:"subject"`
	Issuer    string `json:"issuer"`
	Serial    string `json:"serial"`
	NotBefore string `json:"not_before"`
	NotAfter  string `json:"not_after"`
	DNSNames  string `json:"dns_names"`
}

// TLSInfo handshakes with the local proxy for host and returns the leaf certificate.
func TLSInfo(ctx context.Context, host string) (Cert, error) {
	d := &tls.Dialer{
		NetDialer: &net.Dialer{Timeout: 5 * time.Second},
		Config:    &tls.Config{ServerName: host, InsecureSkipVerify: true, MinVersion: tls.VersionTLS12}, //nolint:gosec // reporting, not trusting
	}
	conn, err := d.DialContext(ctx, "tcp", "127.0.0.1:443")
	if err != nil {
		return Cert{}, err
	}
	defer conn.Close()
	state := conn.(*tls.Conn).ConnectionState()
	if len(state.PeerCertificates) == 0 {
		return Cert{}, fmt.Errorf("no certificate presented")
	}
	leaf := state.PeerCertificates[0]
	return Cert{
		Subject:   leaf.Subject.String(),
		Issuer:    leaf.Issuer.String(),
		Serial:    fmt.Sprintf("%x", leaf.SerialNumber),
		NotBefore: leaf.NotBefore.UTC().Format(time.RFC3339),
		NotAfter:  leaf.NotAfter.UTC().Format(time.RFC3339),
		DNSNames:  strings.Join(leaf.DNSNames, ","),
	}, nil
}
