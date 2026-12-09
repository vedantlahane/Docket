#!/bin/sh
set -eu

escape_js() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

API_URL_ESC=$(escape_js "${DOCKET_API_URL:-/api/v1}")
MOCK_MODE_ESC=$(escape_js "${DOCKET_MOCK_MODE:-false}")
SHOW_MOCK_MARKERS_ESC=$(escape_js "${DOCKET_SHOW_MOCK_MARKERS:-false}")

cat <<EOF > /usr/share/nginx/html/config.js
window.__DOCKET_CONFIG__ = {
  API_URL: "${API_URL_ESC}",
  MOCK_MODE: "${MOCK_MODE_ESC}",
  SHOW_MOCK_MARKERS: "${SHOW_MOCK_MARKERS_ESC}"
};
EOF
