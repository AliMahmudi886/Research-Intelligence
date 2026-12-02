ARG RESEARCH_PYTHON_IMAGE=python:3.12-slim
FROM ${RESEARCH_PYTHON_IMAGE}
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --uid 10001 research \
    && install -d -o 10001 -g "$(id -g research)" /var/lib/research /var/spool/research
USER research
CMD ["uvicorn", "research.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
