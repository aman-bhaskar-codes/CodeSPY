# The dev image (DE-4): one universal image for a session's dev container. Toolchains for Python, Node, Go, Java, Rust and C/C++,
# the usual command-line tools, and `mise` for per-project versions. It holds tools only: no source, no credentials, no
# entrypoint. It runs read-only without capabilities as user `dev` (uid 1000); the VS Code server is mounted at /opt/vscode-server
# at run time (DE-2). Build it with scripts/build_dev_image.py, which pins the base image by digest and passes the checksum-pinned
# toolchain downloads from pins.toml. Every download is verified against its published SHA-256 before it is unpacked.
ARG BASE_IMAGE=ubuntu:24.04
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git git-lfs build-essential pkg-config cmake clang gdb zsh tmux ripgrep fd-find jq sqlite3 \
      unzip zip xz-utils less nano vim openssh-client procps python3 python3-venv python3-pip pipx bash-completion \
 && rm -rf /var/lib/apt/lists/* \
 && ln -s "$(command -v fdfind)" /usr/local/bin/fd \
 && (userdel -r ubuntu 2>/dev/null || true) \
 && useradd --create-home --uid 1000 --shell /bin/bash dev \
 && git config --system init.defaultBranch main \
 && git config --system --add safe.directory '*' \
 && mkdir -p /workspace && chown dev:dev /workspace

# A download is unpacked only if its hash is the pinned one.
ARG NODE_URL
ARG NODE_SHA256
RUN curl -fsSL "$NODE_URL" -o /tmp/node.tar.xz \
 && echo "$NODE_SHA256  /tmp/node.tar.xz" | sha256sum -c - \
 && mkdir -p /opt/node && tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1 && rm /tmp/node.tar.xz \
 && PATH=/opt/node/bin:$PATH corepack enable

ARG GO_URL
ARG GO_SHA256
RUN curl -fsSL "$GO_URL" -o /tmp/go.tar.gz \
 && echo "$GO_SHA256  /tmp/go.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/go.tar.gz -C /usr/local && rm /tmp/go.tar.gz

ARG JDK_URL
ARG JDK_SHA256
RUN curl -fsSL "$JDK_URL" -o /tmp/jdk.tar.gz \
 && echo "$JDK_SHA256  /tmp/jdk.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/jdk && tar -xzf /tmp/jdk.tar.gz -C /opt/jdk --strip-components=1 && rm /tmp/jdk.tar.gz

ARG RUSTUP_URL
ARG RUSTUP_SHA256
ARG RUST_TOOLCHAIN=stable
ENV RUSTUP_HOME=/opt/rust/rustup CARGO_HOME=/opt/rust/cargo
RUN curl -fsSL "$RUSTUP_URL" -o /tmp/rustup-init \
 && echo "$RUSTUP_SHA256  /tmp/rustup-init" | sha256sum -c - \
 && chmod +x /tmp/rustup-init \
 && /tmp/rustup-init -y --no-modify-path --profile minimal --default-toolchain "$RUST_TOOLCHAIN" -c clippy -c rustfmt \
 && rm /tmp/rustup-init && chmod -R a+rX /opt/rust

ARG MISE_URL
ARG MISE_SHA256
RUN curl -fsSL "$MISE_URL" -o /tmp/mise.tar.gz \
 && echo "$MISE_SHA256  /tmp/mise.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/mise.tar.gz -C /tmp && install -m 0755 /tmp/mise/bin/mise /usr/local/bin/mise && rm -rf /tmp/mise /tmp/mise.tar.gz

ARG UV_URL
ARG UV_SHA256
RUN curl -fsSL "$UV_URL" -o /tmp/uv.tar.gz \
 && echo "$UV_SHA256  /tmp/uv.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/uv.tar.gz -C /tmp && install -m 0755 /tmp/uv-*/uv /tmp/uv-*/uvx /usr/local/bin/ && rm -rf /tmp/uv-* /tmp/uv.tar.gz

ENV PATH=/opt/node/bin:/usr/local/go/bin:/opt/jdk/bin:/opt/rust/cargo/bin:/home/dev/.local/bin:$PATH \
    JAVA_HOME=/opt/jdk GOTOOLCHAIN=local GOFLAGS=-mod=mod HOME=/home/dev PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
LABEL codespy.dev.image="universal-v1"
USER dev
WORKDIR /workspace
