FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home bot \
    && mkdir -p /app/data \
    && chown bot:bot /app/data
COPY --chown=bot:bot instatgbot ./instatgbot
USER bot
CMD ["python", "-m", "instatgbot"]
