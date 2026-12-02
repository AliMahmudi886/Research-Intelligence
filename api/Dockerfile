FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --uid 10001 research
USER research
CMD ["uvicorn", "research.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
