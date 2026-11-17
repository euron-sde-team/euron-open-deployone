# Local ACME (certificates)

The local stack issues real certificates over ACME from **Pebble**, Let's Encrypt's own
ACME test server, so the code path (Traefik's ACME client, the HTTP-01 challenge, renewal)
is the one production uses against Let's Encrypt. Only `ACME_DIRECTORY_URL` differs.

- `pebble-config.json`: the stack's CA (90-day certificates, like Let's Encrypt).
- `pebble-short-config.json`: a second CA for the test suites, issuing 20-minute
  certificates so Traefik's automatic renewal is observable within a test.
- `pebble-minica.pem`: the public CA certificate of Pebble's own HTTPS endpoint (a test
  certificate published in the Pebble repository, no private key). The proxy trusts it to
  reach the ACME directory (`ACME_CA_BUNDLE_FILE`).

`pebble-challtestsrv` is the DNS Pebble's validator uses: every name resolves to the demo
server, and tests add records for their own server.
