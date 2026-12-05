FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 taskflow
COPY --chown=10001:10001 taskflow ./taskflow
USER taskflow
CMD ["uvicorn", "taskflow.api:app", "--host", "0.0.0.0", "--port", "8000", "--forwarded-allow-ips", "*"]
