FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY services/sandbox-runner/requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
COPY services/sandbox-runner/app.py .
# Chạy root vì cần /var/run/docker.sock (rủi ro đã biết, ghi trong REPORT).
# Người gọi KHÔNG chọn được image/mount/mạng: chỉ gửi được "code".
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
