# Blofin AI Assistant: one image, two entrypoints (app + ingestion job)
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf TRANSFORMERS_VERBOSITY=error HF_HUB_DISABLE_PROGRESS_BARS=1
WORKDIR /app

# CPU-only PyTorch keeps the image ~1.5 GB smaller than the default CUDA build
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the embedding + re-ranking models into the image: no model downloads at runtime
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('BAAI/bge-small-en-v1.5'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"
ENV HF_HUB_OFFLINE=1

COPY app ./app
COPY rag ./rag
COPY iam/__init__.py iam/engine.py iam/access_policy.yaml ./iam/
COPY security ./security
COPY deploy ./deploy

RUN useradd --uid 10001 --no-create-home blofin && mkdir -p data logs && chown -R blofin data logs
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["python", "-m", "deploy.app_entrypoint"]
