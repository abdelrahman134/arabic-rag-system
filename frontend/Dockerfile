# Frontend image: the built SPA served by nginx, which also terminates TLS and proxies
# /api to the backend (one origin: no CORS, SameSite=Strict cookies work).
# syntax=docker/dockerfile:1
FROM node:22.23.5-alpine AS build
WORKDIR /src
COPY package.json package-lock.json .npmrc ./
# Behind a TLS-inspecting proxy: docker build --secret id=ca,src=<ca-bundle.pem> (the CA is
# used for this step only and never stored in the image); HTTPS_PROXY is a standard
# build argument.
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; \
    npm ci --no-audit --no-fund
COPY tsconfig.json vite.config.ts index.html ./
COPY public ./public
COPY src ./src
RUN npx tsc -b && npx vite build

FROM nginx:1.30.6-alpine
COPY --from=build /src/dist /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
# envsubst fills these into the template at start (nginx image entrypoint)
ENV SERVER_NAME=_ \
    API_UPSTREAM=api:8000 \
    CLIENT_MAX_BODY_SIZE=210m \
    NGINX_ENVSUBST_FILTER="^(SERVER_NAME|API_UPSTREAM|CLIENT_MAX_BODY_SIZE)$"
EXPOSE 80 443
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD wget -qO /dev/null --no-check-certificate https://127.0.0.1/ || exit 1
