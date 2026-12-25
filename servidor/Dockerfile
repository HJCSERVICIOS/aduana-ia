FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY comun ./comun
COPY app ./app
COPY secretaria ./secretaria
COPY public ./public
COPY legal ./legal
COPY ventas_web ./ventas_web
CMD ["python", "-m", "app.main"]
