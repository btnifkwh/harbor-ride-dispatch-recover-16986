# Pinned runtime. Standard library only, so the build is offline
# after the base image pull: no package index, no wheelhouse.
FROM python:3.12.7-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY environment ./environment
RUN useradd --create-home operator && chown -R operator:operator /app
USER operator
CMD ["python3", "-m", "environment.app.cli"]

# Grader stage is separate so a solve container never carries tests.
FROM runtime AS grader
USER root
COPY tests ./tests
USER operator
CMD ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."]
