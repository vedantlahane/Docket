#!/usr/bin/env sh
# Generate a self-signed TLS certificate for IP-only HTTPS testing when no domain is attached.
set -eu
mkdir -p deploy/nginx/certs
openssl req -x509 -nodes -newkey rsa:2048 -days 90 \
  -keyout deploy/nginx/certs/privkey.pem \
  -out deploy/nginx/certs/fullchain.pem \
  -subj "/CN=docket.local"
chmod 600 deploy/nginx/certs/privkey.pem
echo "Generated self-signed TLS certs under deploy/nginx/certs/"
