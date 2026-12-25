FROM python:3.12-slim
WORKDIR /srv/tada
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system tada \
    && useradd --system --gid tada tada \
    && install -d -o tada -g tada /var/lib/tada /var/backups/tada \
    && touch /var/lib/tada/.volume /var/backups/tada/.volume \
    && chown tada:tada /var/lib/tada/.volume /var/backups/tada/.volume
COPY app ./app
ENV TADA_DB_PATH=/var/lib/tada/tada.sqlite3
USER tada
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
