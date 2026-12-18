# 第一阶段：构建前端静态资源
FROM node:22-alpine AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 第二阶段：运行 FastAPI 后端并托管前端
FROM python:3.12-slim

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

ENV ANIPLAY_HOST=0.0.0.0 \
    ANIPLAY_DATA_DIR=/data \
    ANIPLAY_FRONTEND_DIR=/app/frontend/dist

EXPOSE 8000

CMD ["python", "-m", "app.main"]
