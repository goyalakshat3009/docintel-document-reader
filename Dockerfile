FROM python:3.12-slim

# no .pyc files, print logs straight away, and keep downloaded models in /models
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/models

WORKDIR /code

# install packages first: this layer is reused until requirements.txt changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# download the embedding models while building, so the app starts fast
# and does not download ~130 MB again after every restart or redeploy
RUN python -c "from fastembed import SparseTextEmbedding, TextEmbedding; \
TextEmbedding('BAAI/bge-small-en-v1.5'); SparseTextEmbedding('Qdrant/bm25')"

COPY app ./app

RUN useradd --create-home appuser && mkdir -p /data && chown -R appuser /models /data /code

EXPOSE 8000

# Start as root only to fix the owner of mounted folders (a Render disk is owned by root),
# then run the app as the normal user. Hosts like Render pass the port in $PORT.
CMD ["sh", "-c", "chown -R appuser /data /models 2>/dev/null; exec setpriv --reuid=appuser --regid=appuser --init-groups uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
