FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bidengine ./bidengine
COPY data ./data
ENV PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
EXPOSE 8080
CMD ["sh", "-c", "uvicorn bidengine.api:app --host 0.0.0.0 --port 8080 --workers ${WORKERS:-2} --no-access-log"]
