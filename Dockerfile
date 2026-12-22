FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STATE_DB=/data/state.db
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY frontend/index.html frontend/index.html
COPY frontend/assets/ frontend/assets/
COPY main.py .
CMD ["python", "main.py"]
