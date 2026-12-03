FROM tailscale/tailscale:stable AS tailscale

FROM node:22-bookworm-slim AS gunbase-node
FROM oven/bun:1.4 AS gunbase-build
WORKDIR /build
COPY gunbase-notes/package.json gunbase-notes/bun.lock gunbase-notes/bunfig.toml ./
RUN bun install --frozen-lockfile --production
COPY gunbase-notes/client.mjs gunbase-notes/server.mjs gunbase-notes/stdio.mjs ./

FROM nousresearch/hermes-agent:v2026.9.24

COPY --from=tailscale /usr/local/bin/tailscale /usr/local/bin/tailscale
COPY --from=tailscale /usr/local/bin/tailscaled /usr/local/bin/tailscaled

# The Railway container cannot create a kernel TUN device, so tailscaled runs
# in userspace mode. Route SSH destinations on the tailnet through `tailscale
# nc`; no SSH listener or Railway TCP proxy is exposed.
# The phil-office alias uses the dedicated key stored on /opt/data.
RUN install -d /etc/ssh/ssh_config.d && printf '%s\n' \
    'Host phil-office Phil-Office' \
    '    HostName 100.85.87.1' \
    '    User philavery' \
    '    Port 22' \
    '    IdentityFile /opt/data/ssh/hermes-cloud' \
    '    IdentitiesOnly yes' \
    '    StrictHostKeyChecking accept-new' \
    '    ProxyCommand /usr/local/bin/tailscale --socket=/tmp/tailscaled.sock nc %h %p' \
    'Host 100.*' \
    '    IdentityFile /opt/data/ssh/hermes-cloud' \
    '    IdentitiesOnly yes' \
    '    ProxyCommand /usr/local/bin/tailscale --socket=/tmp/tailscaled.sock nc %h %p' \
    > /etc/ssh/ssh_config.d/99-tailscale.conf

COPY start.sh /opt/hermes/railway-start.sh
COPY hermes_range_sender.py /opt/hermes/hermes_range_sender.py
COPY hermes_collection_sender.py /opt/hermes/hermes_collection_sender.py
RUN chmod +x /opt/hermes/railway-start.sh /opt/hermes/hermes_range_sender.py /opt/hermes/hermes_collection_sender.py

COPY --from=gunbase-node /usr/local/bin/node /opt/gunbase-node/bin/node
COPY --from=gunbase-build /build /opt/gunbase-notes
RUN /opt/gunbase-node/bin/node --check /opt/gunbase-notes/stdio.mjs && \
    cd /opt/gunbase-notes && /opt/gunbase-node/bin/node --input-type=module -e 'await import("./server.mjs")'

CMD ["/opt/hermes/railway-start.sh"]
