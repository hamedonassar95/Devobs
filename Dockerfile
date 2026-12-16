FROM scratch AS site-content
COPY index.html /index.html
COPY assets/free-devobs/index.html assets/free-devobs/snapshot.json assets/free-devobs/integration-acceptance.json /assets/free-devobs/
COPY assets/public-ci/index.html assets/public-ci/api.mjs assets/public-ci/app.mjs /assets/public-ci/
COPY ["scripts/ai_intelligence/dashboard_assets/dashboard.js", "scripts/ai_intelligence/dashboard_assets/dashboard.css", "scripts/ai_intelligence/dashboard_assets/static_demo.mjs", "scripts/ai_intelligence/dashboard_assets/runbook_notes.mjs", "scripts/ai_intelligence/dashboard_assets/google_docs_export.mjs", "scripts/ai_intelligence/dashboard_assets/google_calendar_followup.mjs", "scripts/ai_intelligence/dashboard_assets/google_sheets_export.mjs", "scripts/ai_intelligence/dashboard_assets/google_slides_export.mjs", "scripts/ai_intelligence/dashboard_assets/google_chat_export.mjs", "scripts/ai_intelligence/dashboard_assets/google_tasks_followup.mjs", "scripts/ai_intelligence/dashboard_assets/google_gmail_summary.mjs", "/assets/free-devobs/"]

FROM nginx/nginx-unprivileged:1.31.11-alpine3.24-slim@sha256:9a8911e851d2d43483d4972312b9b46da6f05afb5ac5d28e77ddcf0710d829dc AS runtime

# Alpine v3.24 main exposes BusyBox security revision r34 in the CI runner's refreshed index.
# Pin the exact revision so the rebuilt image cannot silently retain vulnerable r31 packages.
# https://gitlab.alpinelinux.org/alpine/apk-tools/-/blob/master/doc/apk-world.5.scd
USER 0
RUN set -eux; \
    echo "Alpine release:"; cat /etc/alpine-release; \
    echo "APK version:"; apk --version; \
    echo "Configured repositories:"; cat /etc/apk/repositories; \
    echo "Package policy before forced refresh:"; apk policy busybox busybox-binsh ssl_client; \
    apk --no-cache --force-refresh \
      --repository https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
      update; \
    echo "Package policy after explicit repository refresh:"; \
    apk --repository https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
      policy busybox busybox-binsh ssl_client; \
    apk --no-cache \
      --repository https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
      add busybox=1.37.0-r34 busybox-binsh=1.37.0-r34 ssl_client=1.37.0-r34; \
    echo "Installed package versions:"; \
    for package in busybox busybox-binsh ssl_client; do \
      apk list --installed "${package}=1.37.0-r34" \
        | grep -Fq "${package}-1.37.0-r34"; \
    done

# Browser ES modules require the JavaScript MIME type.
# https://nginx.org/en/docs/http/ngx_http_core_module.html#types
RUN sed -i 's@application/javascript[[:space:]]*js;@application/javascript js mjs;@' /etc/nginx/mime.types

COPY --from=site-content --chown=101:101 /index.html /usr/share/nginx/html/index.html
COPY --from=site-content --chown=101:101 /assets/ /usr/share/nginx/html/assets/

USER 101:101
EXPOSE 8080

HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=3 \
  CMD ["wget", "-Y", "off", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]
