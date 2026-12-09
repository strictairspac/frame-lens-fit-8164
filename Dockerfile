FROM python:3.11-slim@sha256:2f749ef90f54fd4b3c77cde78eec23ab5b8199d9ac84e4ced6ae523ef223ef7b
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 CATALOG_DB=/srv/data/catalog.sqlite3
COPY --chown=10001:10001 . /srv
RUN mkdir -p /srv/data && chown 10001:10001 /srv/data && python3 -c "import sys; assert sys.version_info[:3] == (3, 11, 2)"
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=2s --timeout=2s --start-period=2s --retries=10 CMD ["python3","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=1).close()"]
CMD ["python3", "-m", "app", "serve", "--host", "0.0.0.0", "--seed"]
