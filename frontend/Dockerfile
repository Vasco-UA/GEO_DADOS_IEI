# Frontend image: Nginx serves the static dashboard and proxies /api/ to FastAPI
FROM nginx:1.28-alpine

# Replace the default site with our server block (static files + reverse proxy).
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Static files of the dashboard.
COPY index.html /usr/share/nginx/html/index.html
COPY css/ /usr/share/nginx/html/css/
COPY js/ /usr/share/nginx/html/js/

EXPOSE 80

# BusyBox wget is included in the Alpine image.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q --spider http://127.0.0.1/nginx-health || exit 1
