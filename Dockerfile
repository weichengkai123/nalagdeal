FROM python:3.12-slim

WORKDIR /app
COPY app.py news.py market.py research.py ./
COPY frontend ./frontend

ENV PORT=7860
EXPOSE 7860
CMD ["python", "app.py"]
