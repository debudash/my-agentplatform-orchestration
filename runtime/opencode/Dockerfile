# Pinned OpenCode server (ADR 0002). Built from npm so it works on x64 and arm64.
FROM node:22-slim
ARG OPENCODE_VERSION=1.19.3
# ISS-061: the built-in `skill` tool lists the Skill's directory with ripgrep. Without `rg` on PATH OpenCode
# downloads it from GitHub at first use, which fails on the internal-only network, so every Skill load failed
# ("ripgrep execution failed"). Installing it here means nothing is fetched at run time.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g opencode-ai@${OPENCODE_VERSION}
ENV HOME=/home/node XDG_CONFIG_HOME=/home/node/.config XDG_DATA_HOME=/home/node/.local/share \
    XDG_CACHE_HOME=/home/node/.cache XDG_STATE_HOME=/home/node/.local/state \
    OPENCODE_DISABLE_CLAUDE_CODE=1 OPENCODE_DISABLE_EXTERNAL_SKILLS=1 OPENCODE_DISABLE_MODELS_FETCH=1 \
    OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_LSP_DOWNLOAD=1 \
    OPENCODE_CONFIG_CONTENT='{"share":"disabled","autoupdate":false}'
USER node
# Warm the config directory (OpenCode installs its plugin packages on first start) so runs need no network.
# A foreground `timeout` cannot hang the build the way a backgrounded server can.
RUN mkdir -p /home/node/work && cd /home/node/work     && (timeout 40s opencode serve --port 4096 --hostname 127.0.0.1 > /tmp/warm.log 2>&1 || true)     && ls /home/node/.config/opencode
USER root
RUN mkdir -p /workspace/steps && chown -R node:node /workspace
USER node
WORKDIR /workspace
EXPOSE 4096
HEALTHCHECK --interval=5s --timeout=3s --retries=30 CMD curl -sf http://127.0.0.1:4096/global/health || exit 1
CMD ["opencode", "serve", "--port", "4096", "--hostname", "0.0.0.0"]
