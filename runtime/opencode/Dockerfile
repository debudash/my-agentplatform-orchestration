# Pinned OpenCode server (ADR 0002). Built from npm so it works on x64 and arm64.
# Base pinned by digest (node:22-slim, Debian 12, multi-arch index). To bump: `docker pull node:22-slim`, then
# `docker image inspect node:22-slim --format '{{index .RepoDigests 0}}'` and paste the digest here; set the ripgrep
# pin below to what `apt-cache policy ripgrep` shows in the new base; run `make test` (test_s10_opencode_skills).
FROM node:22-slim@sha256:c3de60bf2f9dd0ac6370e6117950ff62d6e339527e7472301c9c78a017978392
ARG OPENCODE_VERSION=1.19.3
# ISS-061: the built-in `skill` tool lists the Skill's directory with ripgrep. Without `rg` on PATH OpenCode
# downloads it from GitHub at first use, which fails on the internal-only network, so every Skill load failed
# ("ripgrep execution failed"). Installing it here means nothing is fetched at run time.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git ripgrep=13.0.0-4+b2 \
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
# /sandbox-workspace: opencode-sandbox's own workspace volume (S11); owned by node so a fresh volume is writable.
RUN mkdir -p /workspace/steps /sandbox-workspace && chown -R node:node /workspace /sandbox-workspace
USER node
WORKDIR /workspace
EXPOSE 4096
HEALTHCHECK --interval=5s --timeout=3s --retries=30 CMD curl -sf http://127.0.0.1:4096/global/health || exit 1
CMD ["opencode", "serve", "--port", "4096", "--hostname", "0.0.0.0"]
