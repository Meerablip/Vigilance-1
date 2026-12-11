# Hugging Face Space (sdk: docker) image: FastAPI + ONNX Runtime backend serving the built React SPA
# on a single origin, port 7860. Model weights are NOT baked in: they are fetched from the HF model repo
# at first inference (HF_MODEL_REPO / HF_MODEL_REVISION) and verified against VIGIL_ONNX_SHA256.

# ---- Stage 1: build the SPA -------------------------------------------------------------------------
FROM node:20-alpine AS frontend-build
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Same-origin API: no VITE_API_URL, the client falls back to '/api'.
RUN npm run build

# ---- Stage 2: runtime --------------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Minimal OpenCV runtime libraries
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# HF Spaces runs the container as uid 1000
RUN useradd -m -u 1000 user

WORKDIR /app/backend
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ /app/backend/
# Read-only grounding for the Operator Console /model command (real metrics, never hand-typed)
COPY ml/reports/*.json /app/ml/reports/
COPY docs/MODEL_CARD.md /app/docs/MODEL_CARD.md
COPY --from=frontend-build /build/frontend/dist /app/frontend/dist
RUN chown -R user:user /app

USER user
ENV HOME=/home/user \
    HF_HOME=/home/user/.cache/huggingface \
    FRONTEND_DIST_DIR=/app/frontend/dist \
    VIGIL_PRELOAD_MODEL=1 \
    DISPATCH_RECEIVER_URL=http://127.0.0.1:7860/api/connected-systems/receiver

EXPOSE 7860
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
