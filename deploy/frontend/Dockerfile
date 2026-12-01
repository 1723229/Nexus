# Web image: builds the frontend and serves it with nginx.
# Build with the frontend directory as the context, from the repository root:
#   docker build -f deploy/frontend/Dockerfile -t $REGISTRY/$IMAGE_NAMESPACE/web:$IMAGE_TAG frontend
# The nginx config is not baked in: compose mounts deploy/nginx/default.conf over conf.d/default.conf.

# ===================== Build stage =====================
FROM node:22-bookworm-slim AS build

WORKDIR /app

# The patches must be in place before npm ci, whose postinstall runs patch-package.
# vite and typescript are devDependencies, so install everything.
COPY package.json package-lock.json ./
COPY patches ./patches
RUN --mount=type=cache,target=/root/.npm npm ci

# vendor/ holds the data-provider and chat packages that tsconfig paths resolve to.
COPY . .

# The build script sets NODE_ENV=production and raises the Node heap itself.
RUN npm run build

# ===================== Runtime stage =====================
FROM nginx:1.27-alpine AS web

COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=10s \
    CMD wget -qO- http://127.0.0.1/index.html >/dev/null || exit 1
