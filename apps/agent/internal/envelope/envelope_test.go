package envelope

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"testing"
	"time"
)

func sign(t *testing.T, key ed25519.PrivateKey, job map[string]any) Envelope {
	t.Helper()
	raw, err := json.Marshal(job)
	if err != nil {
		t.Fatal(err)
	}
	return Envelope{Payload: base64.StdEncoding.EncodeToString(raw), Signature: base64.StdEncoding.EncodeToString(ed25519.Sign(key, raw))}
}

func setup(t *testing.T) (*Verifier, ed25519.PrivateKey) {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	v, err := NewVerifier(base64.StdEncoding.EncodeToString(pub), "server-1")
	if err != nil {
		t.Fatal(err)
	}
	return v, priv
}

func job(id string) map[string]any {
	return map[string]any{"id": id, "server_id": "server-1", "op": "docker.info", "params": map[string]any{}, "issued_at": time.Now().Unix(), "expires_at": time.Now().Add(time.Minute).Unix()}
}

func TestAcceptsASignedJobOnce(t *testing.T) {
	v, key := setup(t)
	env := sign(t, key, job("j1"))
	got, err := v.Verify(env)
	if err != nil || got.ID != "j1" || got.Op != "docker.info" {
		t.Fatalf("got %+v, %v", got, err)
	}
	if _, err := v.Verify(env); !errors.Is(err, ErrRejected) {
		t.Fatalf("a replayed envelope was accepted: %v", err)
	}
}

func TestRefusesForgedTamperedMisaddressedAndExpired(t *testing.T) {
	v, key := setup(t)
	_, other, _ := ed25519.GenerateKey(rand.Reader)
	forged := sign(t, other, job("j2"))
	tampered := sign(t, key, job("j3"))
	tampered.Payload = base64.StdEncoding.EncodeToString([]byte(`{"id":"j3","server_id":"server-1","op":"container.run"}`))
	misaddressed := job("j4")
	misaddressed["server_id"] = "server-2"
	expired := job("j5")
	expired["expires_at"] = time.Now().Add(-time.Second).Unix()
	cases := map[string]Envelope{
		"forged":       forged,
		"tampered":     tampered,
		"misaddressed": sign(t, key, misaddressed),
		"expired":      sign(t, key, expired),
		"garbage":      {Payload: "!!", Signature: "??"},
		"short sig":    {Payload: base64.StdEncoding.EncodeToString([]byte("{}")), Signature: base64.StdEncoding.EncodeToString([]byte("x"))},
	}
	for name, env := range cases {
		if _, err := v.Verify(env); !errors.Is(err, ErrRejected) {
			t.Errorf("%s: accepted (%v)", name, err)
		}
	}
}

func TestRefusesABadKey(t *testing.T) {
	if _, err := NewVerifier("not-base64", "s"); err == nil {
		t.Fatal("accepted a bad key")
	}
}
