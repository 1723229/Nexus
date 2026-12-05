# The web client: built once, then served by nginx, which also forwards /api and /sockets to the API
# so the browser talks to a single origin (the session cookie needs that). Build from the repository
# root: docker build -f deploy/images/web/Dockerfile .
FROM node:24-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/images/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/build /usr/share/nginx/html
EXPOSE 80
