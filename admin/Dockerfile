FROM python:3.11-slim
WORKDIR /console
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
COPY static static
RUN mkdir /factor && chown 10001 /factor && chmod 700 /factor
USER 10001
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000"]
