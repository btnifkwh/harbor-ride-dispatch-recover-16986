FROM python:3.12.7-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace/environment
WORKDIR /workspace

COPY requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock

COPY environment/app ./environment/app
COPY environment/db/init ./environment/db/init
COPY environment/fixtures ./environment/fixtures
COPY instruction.md ./instruction.md

CMD ["python3", "-m", "app", "replay"]
