FROM python:3.12-slim

RUN useradd -u 10001 -m -s /bin/bash appuser

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml /app/
COPY src /app/src
COPY scripts /app/scripts
COPY data/split_manifest.json /app/data/split_manifest.json

RUN pip install --no-cache-dir ".[agent,iris]"

# Build the local 384-dim model once, then enforce offline inference at runtime.
RUN mkdir -p /app/models/fastembed /app/models/huggingface && python -c "\
from fastembed import TextEmbedding; \
from fastembed.common.model_description import PoolingType, ModelSource; \
name='intfloat/multilingual-e5-small'; \
supported={m['model'] for m in TextEmbedding.list_supported_models()}; \
(None if name in supported else TextEmbedding.add_custom_model(model=name, pooling=PoolingType.MEAN, normalization=True, sources=ModelSource(hf=name), dim=384, model_file='onnx/model.onnx')); \
emb=TextEmbedding(model_name=name, cache_dir='/app/models/fastembed'); \
vec=list(emb.embed(['passage: synthetic surgical case']))[0]; \
assert len(vec)==384, len(vec); \
print('local E5 model cached, dim=', len(vec))"
RUN chown -R 10001:10001 /app/models

ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    FASTEMBED_CACHE_PATH=/app/models/fastembed \
    HF_HOME=/app/models/huggingface \
    JIPITI_SPLIT_MANIFEST=/app/data/split_manifest.json

USER 10001

EXPOSE 8050

HEALTHCHECK --interval=5s --timeout=5s --start-period=5s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8050/health', timeout=3).read()"

CMD ["uvicorn", "jipiti.api:app", "--host", "0.0.0.0", "--port", "8050"]
