# syntax=docker/dockerfile:1.7
# ─────────────────────────────────────────────────────────────────────────────
# The test suites' second ACME CA (20-minute certificates). Pebble's bundled HTTPS
# certificate names only "localhost" and "pebble", so this image re-signs it for the
# name "pebble-short" with Pebble's own published test CA, which the proxy already
# trusts (deploy/compose/acme/pebble-minica.pem). Test infrastructure only.
# ─────────────────────────────────────────────────────────────────────────────
FROM ghcr.io/letsencrypt/pebble:2.8.0 AS pebble

FROM alpine:3.21 AS certs
RUN apk add --no-cache openssl
COPY --from=pebble /test/certs /certs
RUN cd /certs && openssl req -new -newkey rsa:2048 -nodes -subj "/CN=pebble-short" \
      -keyout short.key -out short.csr \
 && printf "subjectAltName=DNS:pebble-short,DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n" > ext.cnf \
 && openssl x509 -req -in short.csr -CA pebble.minica.pem -CAkey pebble.minica.key.pem \
      -CAcreateserial -days 3650 -sha256 -extfile ext.cnf -out short.pem

FROM ghcr.io/letsencrypt/pebble:2.8.0
COPY --from=certs /certs/short.pem /test/certs/short/cert.pem
COPY --from=certs /certs/short.key /test/certs/short/key.pem
