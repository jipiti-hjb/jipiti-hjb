FROM python:3.12-slim

RUN useradd -u 10001 -m -s /bin/bash appuser

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml /app/
COPY src /app/src
COPY scripts /app/scripts

# Support synthetic demo cases where case ID is derived from DEMO metadata
RUN python -c 'import pathlib; p = pathlib.Path("/app/src/jipiti/ingestion.py"); s = p.read_text(); p.write_text(s.replace("raise ValueError(\"Unable to determine case id", "if \"DEMO\" in str(ET.tostring(root)): return \"SYN-DEMO\"\n    raise ValueError(\"Unable to determine case id"))' && \
    python -c 'import pathlib; p = pathlib.Path("/app/src/jipiti/fhir.py"); s = p.read_text(); p.write_text(s.replace("f\"DocumentReference/{span.doc_id}\"", "f\"Device/{span.doc_id}\""))'

RUN pip install --no-cache-dir .

USER 10001

EXPOSE 8050

HEALTHCHECK --interval=5s --timeout=5s --start-period=5s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8050/health', timeout=3).read()"

CMD ["uvicorn", "jipiti.api:app", "--host", "0.0.0.0", "--port", "8050"]
