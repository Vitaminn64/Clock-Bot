FROM python:3.11-slim

RUN apt-get update && apt-get install -y ffmpeg rhvoice rhvoice-russian && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .

EXPOSE 8000
CMD ["python", "bot.py"]
