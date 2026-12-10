import os
from pathlib import Path
from secrets import token_urlsafe


env_file = Path(__file__).resolve().parents[1] / ".env"
keys = ("POSTGRES_PASSWORD", "DB_OWNER_PASSWORD", "DB_APP_PASSWORD", "DJANGO_SECRET_KEY")
try:
    fd = os.open(env_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    print(".env уже существует.")
else:
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        for key in keys:
            file.write(f"{key}={token_urlsafe(36)}\n")
        file.write("HTTP_PORT=8000\n")
    print("Создан .env.")
