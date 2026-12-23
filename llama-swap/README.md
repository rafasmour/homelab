# llama-swap

One OpenAI-compatible address, `https://ai.<DOMAIN>/v1` (or `http://llama-swap:8080/v1` on the `webgateway` network), for the
language models on the RX 7900 XT. All run on [Radiance](../radiance/README.md), one at a time. It also runs
[ComfyUI](../comfyui/README.md) at `https://comfyui.<DOMAIN>`, in the same one-at-a-time group:

| Name | Also answers to | Container |
|---|---|---|
| `qwen-4-35b-a3b-multi` (preloaded) | | `radiance-qwen4-multi` |
| `qwen-4-35b-a3b-single` | | `radiance-qwen4-single` |
| `muse-glimmer-1.5-30b-multi` | `muse-glimmer-1.5-30b` | `radiance-glimmer-multi` |
| `muse-glimmer-1.5-30b-single` | | `radiance-glimmer-single` |
| `comfyui_auto` (web page, not in `/v1/models`) | | `comfyui` |

A request names a model; llama-swap stops the engine that holds the GPU and starts the other, which takes about a minute.
An engine stops after 5 idle minutes. Alternating between `-multi` and `-single` swaps engines each time.

## Files and setup

- `config.yaml`: the whole configuration. It is a single-file mount: edit it in place (no `sed -i`), llama-swap reloads it.
- `stop-comfyui.sh`: stops ComfyUI once its render queue is empty; llama-swap itself does not see a render as activity.
- `Dockerfile`: `docker:cli` + the llama-swap release binary (checksum-pinned).

```sh
cp .env.example .env          # LLAMA_API_KEY = the value Hermes and Open WebUI use
docker compose up -d --build
```

## Security and limits

- The container mounts `/var/run/docker.sock`: root-equivalent control of the host's Docker.
- Every path except `/health` needs `LLAMA_API_KEY`, the `/ui` dashboard included; the engines check it again.
- `https://comfyui.<DOMAIN>` needs no login: Traefik adds the key and limits it to `/comfyui/`. Keep it on the LAN and VPN.
- A chat sent during a render waits for it (a video takes about 3 minutes, plus the engine's start); a client with a short timeout gives up.
