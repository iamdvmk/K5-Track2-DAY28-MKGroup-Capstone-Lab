FROM python:3.12-slim
WORKDIR /app
COPY libs/common /tmp/common
COPY services/tools/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir /tmp/common -r /tmp/requirements.txt && useradd -u 10001 -m app
COPY services/tools /app
USER app
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
