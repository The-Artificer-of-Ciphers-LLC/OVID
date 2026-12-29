FROM python:3.12-slim-trixie

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 1001 --create-home ovid

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chown -R ovid:ovid /app

USER ovid

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
