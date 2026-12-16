FROM python:3.13.17-slim-bookworm AS build
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY backend/requirements.txt backend/requirements-postgres.txt backend/requirements-compose.txt /requirements/
RUN python -m venv "$VIRTUAL_ENV" \
    && pip install --no-cache-dir -r /requirements/requirements-compose.txt

FROM python:3.13.17-slim-bookworm
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN adduser --system --group --no-create-home restoflow
WORKDIR /app/backend
COPY --from=build /opt/venv /opt/venv
COPY backend/manage.py ./
COPY backend/restoflow/ ./restoflow/
COPY backend/restaurant/ ./restaurant/
COPY seed_data/MENU_DATA.json seed_data/FLOOR_PLAN.json /app/seed_data/
USER restoflow
