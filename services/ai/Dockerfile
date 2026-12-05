FROM python:3.13

WORKDIR /app

RUN apt-get update && apt-get install -y postgresql-client && rm -rf /var/lib/apt/lists/*

COPY services/ai/requirements.txt .
RUN --mount=type=cache,target=/root/.cache pip install -r requirements.txt

# DB-IP Lite country database (CC BY 4.0). A new month busts this layer; a failed download
# leaves no file, so lookups return an unknown country instead of failing the build.
ARG GEOIP_MONTH=
RUN month="${GEOIP_MONTH:-$(date -u +%Y-%m)}"; \
    previous="$(date -u -d "${month}-01 -1 month" +%Y-%m)"; \
    mkdir -p /app/geoip; \
    for m in "$month" "$previous"; do \
      if curl -fsSL --retry 2 -o /tmp/dbip.mmdb.gz \
           "https://download.db-ip.com/free/dbip-country-lite-${m}.mmdb.gz" \
         && gunzip -c /tmp/dbip.mmdb.gz > /app/geoip/dbip-country-lite.mmdb; then \
        echo "geoip: DB-IP Lite ${m}"; break; \
      fi; \
      rm -f /app/geoip/dbip-country-lite.mmdb; \
    done; \
    rm -f /tmp/dbip.mmdb.gz; \
    [ -s /app/geoip/dbip-country-lite.mmdb ] || echo "geoip: download failed, country lookups disabled"

COPY shared ./shared
COPY services/ai/. .
COPY frontend-typescript/src/content/site ./content/site
COPY docs/user-guide ./docs/user-guide
COPY docs/PRODUCT.md ./docs/PRODUCT.md
RUN chmod +x entrypoint.sh
RUN chmod +x shared/healthcheck.sh

CMD ["./entrypoint.sh"]
