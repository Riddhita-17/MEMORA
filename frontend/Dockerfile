# ==============================================================================
# MEMORA Production & Staging Frontend Dockerfile
# Multi-stage build (Node.js 20 builder -> Nginx Alpine runner)
# ==============================================================================

# Stage 1: Build the Vite Single-Page Application
FROM node:20-alpine AS builder

WORKDIR /app

# Cache package dependencies
COPY package.json package-lock.json* /app/
RUN npm install

# Build static bundle for production/staging with relative same-origin API routing
COPY . /app/
ENV VITE_API_URL=/api
RUN npm run build

# Stage 2: Lightweight Nginx runtime
FROM nginx:1.27-alpine-slim AS runner

# Remove default Nginx welcome page and configs
RUN rm -rf /etc/nginx/conf.d/* /usr/share/nginx/html/*

# Copy compiled frontend assets from builder
COPY --from=builder /app/dist /usr/share/nginx/html

# Install curl for container health check
RUN apk add --no-cache curl

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f http://127.0.0.1/ || exit 1

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
