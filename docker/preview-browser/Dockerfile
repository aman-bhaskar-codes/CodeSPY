FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /etc/chromium/policies/managed \
    && printf '%s\n' '{"DefaultJavaScriptSetting":2}' \
        > /etc/chromium/policies/managed/codespy.json
USER 65532:65532
