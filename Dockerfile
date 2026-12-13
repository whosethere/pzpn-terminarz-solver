# Obraz do oceny przez jury: kontener bez sieci, 2 rdzenie, 1 GB, UID 10000, system plików tylko do odczytu.
#   docker build -t terminarz .
#   docker run --rm --network=none --cpus=2 --memory=1g --user 10000 --read-only --tmpfs /tmp \
#       -v "$PWD/dane":/dane terminarz --input /dane/data.json --output /dane/result.json
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TERMINARZ_WORKERS=2 \
    TERMINARZ_K23_OPPONENTS=0 \
    TERMINARZ_K23_BYE=0
# Dwa przełączniki napraw K23 z V5 są wyłączone: w pomiarze na 41 przypadkach z udowodnionym
# minimum (po 2 razy) K23_OPPONENTS pogarszał wynik (suma zmian 1059 wobec 1024 po wyłączeniu,
# ligi 20 drużyn 4/6 trafionych minimów wobec 6/6). Wyniki: results/v6b_kandydat/WYNIKI.md.

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# Wersje przypięte, żeby obraz był powtarzalny; bajtkod kompilujemy przy budowaniu,
# bo w kontenerze jury niczego poza /tmp i katalogiem wyniku nie da się zapisać.
RUN pip install "ortools==9.15.6755" . \
    && python -m compileall -q /usr/local/lib/python3.12/site-packages \
    && python -c "import terminarz.cli, terminarz.solver"

ENTRYPOINT ["python", "-m", "terminarz.cli"]
