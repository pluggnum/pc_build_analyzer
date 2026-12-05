FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Сначала зависимости — слой кешируется, пока не меняется pyproject.toml
COPY pyproject.toml ./
RUN mkdir src && touch src/__init__.py \
    && pip install --no-cache-dir -e . \
    && rm -rf src

COPY src ./src

EXPOSE 8000
CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
