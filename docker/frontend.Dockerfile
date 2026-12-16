FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.30-alpine
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/target.html /usr/share/nginx/html/index.html
COPY --from=build /app/dist/assets/ /usr/share/nginx/html/assets/
COPY --from=build /app/dist/OFL-Inter.txt /usr/share/nginx/html/OFL-Inter.txt
