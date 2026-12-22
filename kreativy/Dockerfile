# Оценка креативов: внутренний сервис. Сборка из папки kreativy (см. docker-compose.yml в корне).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 KR_DATA=/data
WORKDIR /srv/kreativy
COPY requirements.txt /srv/kreativy/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py adtext.py /srv/kreativy/
COPY static/ /srv/kreativy/static/
COPY tools/ /srv/kreativy/tools/
RUN useradd -u 10002 -m kr && mkdir -p /data/media && chown -R kr /data
USER kr
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status==200 else 1)"
# Журнал запросов выключен: в адресе первого входа есть ключ доступа, в журналах ему не место.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1", "--no-access-log"]
