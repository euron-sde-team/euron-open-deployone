// Package envelope verifies the signed operations the control plane sends.
//
// An envelope is {"payload": base64(JSON), "signature": base64(Ed25519(payload))}. The
// agent verifies the signature over the exact payload bytes with the public key it
// pinned at enrollment, then checks the operation is addressed to its own server, has
// not expired, and has not been seen before. Only then is the JSON parsed into a job.
package envelope

import (
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"sync"
	"time"
)

// Envelope is what the gateway returns for one operation.
type Envelope struct {
	Payload   string `json:"payload"`
	Signature string `json:"signature"`
}

// Job is one verified operation.
type Job struct {
	ID        string          `json:"id"`
	ServerID  string          `json:"server_id"`
	Op        string          `json:"op"`
	Params    json.RawMessage `json:"params"`
	IssuedAt  int64           `json:"issued_at"`
	ExpiresAt int64           `json:"expires_at"`
}

// ErrRejected wraps every reason an envelope is refused.
var ErrRejected = errors.New("operation rejected")

// Verifier checks envelopes against one pinned key and server.
type Verifier struct {
	key      ed25519.PublicKey
	serverID string
	now      func() time.Time
	mu       sync.Mutex
	seen     map[string]time.Time
}

// NewVerifier builds a verifier from the base64 public key pinned at enrollment.
func NewVerifier(publicKeyB64, serverID string) (*Verifier, error) {
	raw, err := base64.StdEncoding.DecodeString(publicKeyB64)
	if err != nil || len(raw) != ed25519.PublicKeySize {
		return nil, fmt.Errorf("invalid signing key")
	}
	return &Verifier{key: ed25519.PublicKey(raw), serverID: serverID, now: time.Now, seen: map[string]time.Time{}}, nil
}

// Verify returns the job inside env, or an error wrapping ErrRejected.
func (v *Verifier) Verify(env Envelope) (Job, error) {
	payload, err := base64.StdEncoding.DecodeString(env.Payload)
	if err != nil {
		return Job{}, fmt.Errorf("%w: payload is not base64", ErrRejected)
	}
	sig, err := base64.StdEncoding.DecodeString(env.Signature)
	if err != nil || len(sig) != ed25519.SignatureSize {
		return Job{}, fmt.Errorf("%w: malformed signature", ErrRejected)
	}
	if !ed25519.Verify(v.key, payload, sig) {
		return Job{}, fmt.Errorf("%w: signature does not verify", ErrRejected)
	}
	var job Job
	if err := json.Unmarshal(payload, &job); err != nil {
		return Job{}, fmt.Errorf("%w: payload is not a job", ErrRejected)
	}
	if job.ServerID != v.serverID {
		return Job{}, fmt.Errorf("%w: addressed to another server", ErrRejected)
	}
	now := v.now()
	if job.ExpiresAt <= now.Unix() {
		return Job{}, fmt.Errorf("%w: expired", ErrRejected)
	}
	v.mu.Lock()
	defer v.mu.Unlock()
	for id, at := range v.seen {
		if now.Sub(at) > 24*time.Hour {
			delete(v.seen, id)
		}
	}
	if _, dup := v.seen[job.ID]; dup {
		return Job{}, fmt.Errorf("%w: already run", ErrRejected)
	}
	v.seen[job.ID] = now
	return job, nil
}
