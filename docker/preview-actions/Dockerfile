FROM node:24.22.1-bookworm AS node
FROM codespy-preview-browser:local
USER root
RUN unlink /etc/chromium/policies/managed/codespy.json
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY playwright-core /opt/preview/node_modules/playwright-core
COPY browser.cjs /opt/preview/browser.cjs
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/node", "/opt/preview/browser.cjs"]
