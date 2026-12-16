FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY bilgi ./bilgi
ENV BILGI_DATA_DIR=/data
VOLUME ["/data"]
EXPOSE 8080
CMD ["uvicorn","bilgi.main:app","--host","0.0.0.0","--port","8080","--proxy-headers","--forwarded-allow-ips","*"]
