FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --no-create-home afisha
USER afisha

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--insecure", "--noreload"]
