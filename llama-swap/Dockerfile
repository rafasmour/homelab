# llama-swap (https://github.com/mostlygeek/llama-swap) with the Docker CLI: it starts the engines as
# sibling containers through the host's Docker socket (see config.yaml). The official images bundle
# llama.cpp builds instead and have no Docker CLI.
ARG DOCKER_CLI_TAG=29.9.2-cli
FROM docker:${DOCKER_CLI_TAG}
ARG LLAMA_SWAP_VERSION=280
ARG LLAMA_SWAP_SHA256=6aa9d1b4bd0d650bf766aaf80ec8c1b8a96f334b7463ab71828ddd5207b7c9b8
RUN set -e; f=llama-swap_${LLAMA_SWAP_VERSION}_linux_amd64.tar.gz; \
    wget -q -O /tmp/$f https://github.com/mostlygeek/llama-swap/releases/download/v${LLAMA_SWAP_VERSION}/$f; \
    echo "$LLAMA_SWAP_SHA256  /tmp/$f" | sha256sum -c -; \
    tar -xzf /tmp/$f -C /usr/local/bin llama-swap; rm /tmp/$f; llama-swap --version
RUN apk add --no-cache python3
COPY gen-config.py /app/gen-config.py
# Start: write data/config.yaml from the template and the engines' /v1/models, keep it current in the background
# (event-driven: engine container starts + the llama.cpp router's model events), then run llama-swap on the generated file (--watch-config reloads it).
ENTRYPOINT ["sh", "-c", "python3 /app/gen-config.py --once && { python3 /app/gen-config.py --watch & } && exec llama-swap --config /data/config.yaml --listen 0.0.0.0:8080 --watch-config"]
