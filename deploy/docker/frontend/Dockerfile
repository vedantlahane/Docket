# syntax=docker/dockerfile:1

FROM node:22-alpine AS builder
WORKDIR /app

RUN corepack enable

COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY frontend/ ./
RUN pnpm build

FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/dist /usr/share/nginx/html
COPY deploy/docker/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY deploy/docker/frontend/40-docket-config.sh /docker-entrypoint.d/40-docket-config.sh
RUN chmod +x /docker-entrypoint.d/40-docket-config.sh

ENV DOCKET_API_URL="/api/v1" \
    DOCKET_MOCK_MODE="false" \
    DOCKET_SHOW_MOCK_MARKERS="false"

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
