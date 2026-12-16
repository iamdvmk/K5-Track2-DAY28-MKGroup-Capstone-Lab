FROM python:3.12-slim
WORKDIR /app
COPY services/pipeline/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY libs/common /app/common
RUN pip install --no-cache-dir --no-deps /app/common
COPY services/pipeline/*.py /app/
COPY data/generator /app/generator
USER 65534
CMD ["uvicorn","api:app","--host","0.0.0.0","--port","8000"]
