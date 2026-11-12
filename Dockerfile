FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY config/ config/
COPY data/sample/ data/sample/
COPY data/profiles/profiles.csv data/profiles/profiles.csv
ENV DATA_DIR=data/sample
ENV PYTHONPATH=/app
EXPOSE 8501

CMD ["streamlit", "run", "app/ui.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
