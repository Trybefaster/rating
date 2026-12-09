FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CATALOG_FILE=/srv/data/catalog.json
WORKDIR /srv/app
COPY app/requirements.txt /srv/app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ /srv/app/
COPY data/ /srv/data/
RUN useradd -u 10001 -m lk && mkdir -p /data/media/pending /data/media/pub && chown -R lk /data
USER lk
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status==200 else 1)"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2"]
