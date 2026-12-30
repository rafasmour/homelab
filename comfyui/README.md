# ComfyUI

## Description

[ComfyUI](https://github.com/Comfy-Org/ComfyUI) at `https://comfyui.${DOMAIN}` for local image and video
generation with MiniMax H3 on the RX 7900 XT (gfx1100, 20 GB). The image is built here because ComfyUI has no
official one: `python:3.12-slim`, AMD's ROCm 7.14 PyTorch wheels with only the gfx1100 kernels, and a pinned
ComfyUI release.

## Setup

1. Models live in `models/` (not in git). The container refuses to start if `MODELS_DIR` does not exist.
2. Copy `.env.example` to `.env`.
3. `./download-models.sh` (about 51 GB, resumable).
4. `mkdir -p data/user/default/workflows` (else Docker creates it as root and ComfyUI cannot save its settings), then `docker compose build comfyui`, and start llama-swap

## Models

| Use | File | Size |
| --- | --- | ---: |
| Image | `diffusion_models/minimax_h3_image_pruned_w4a8` | 12.5 GB |
| Video | `diffusion_models/minimax_h3_fl2va_pruned_w6a8` | 16.0 GB |
| Text encoder (both) | `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq` | 15.7 GB |
| Image VAE | `vae/minimax_h3_image_vae_fp16` | 1.2 GB |
| Video and audio VAE | `vae/minimax_h3_video_vae_int8_convrot`, `vae/minimax_h3_audio_vae_fp32` | 3.4 GB |
| 8-step video LoRA | `loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16` | 2.0 GB |

These are the largest official builds that fit in 20 GB; the `int8_convrot` and `fp8` builds are 21 GB. ComfyUI
advises against GGUF here: its own formats have hardware kernels for this card.

**Licence:** both MiniMax licences exclude the EU, UK, South Korea and US, and that covers any use there,
including tests. People in those places need separate permission from MiniMax
([form](https://platform.minimax.io/h3-license)).

## Workflows

`workflows/` is the UI's workflow folder (sidebar, Workflows). Each file has a note with its settings.

- `minimax_h3_image_test`: text to image, 2048x2048, 6 steps.
- `minimax_h3_tryon`: edits a picture, here putting the garment of one picture on the person of another; about 4 megapixels, 6 steps. The sample pictures
  `data/input/tryon_*.png` come from [Comfy-Org/workflow_templates](https://github.com/Comfy-Org/workflow_templates) (MIT). Validated, not rendered yet (2026-12-29).
- `minimax_h3_video_test`: text to video with sound, 864x480, 5 s, 8 steps with the turbo LoRA.

Measured on the RX 7900 XT, with the models still on the SATA SSD and the default memory settings: image 79 s the first time, 49 s after that; video 194 s.
`COMFYUI_ARGS` uses `--fast-disk`, which reads models from the disk instead of keeping them in RAM. Without it a repeated
image takes about 20 s, but the video took 245 s and the container held about 8 GB of RAM.

## Sharing the GPU

[llama-swap](../llama-swap/README.md) starts and stops this container (`comfyui_auto`), so ComfyUI and an LLM engine never hold
the card together. Do not start it with `docker compose up`.

- Opening the page stops the LLM engine and starts ComfyUI (about 20 s).
- A chat request takes the card back, but only after the running and queued renders finish (at most an hour). The request waits.
- After that an open tab reports a lost connection; reload it. ComfyUI also stops after 30 minutes without requests.
- Changes to `docker-compose.yml` or `.env` apply at its next start: `docker stop comfyui` when nothing is rendering.

## Authentication and important notes

The route has no login, by the owner's choice. ComfyUI can run arbitrary code through custom nodes, so keep port 443 off the
internet: only the LAN and WireGuard may reach it. Traefik adds llama-swap's API key for this address; ComfyUI itself is only on llama-swap's own network. The container runs as a
normal user without capabilities or the Docker socket.

Back up `.env`, `workflows/` and `data/` (`output`, `input`, `user`, `custom_nodes`). Models can be downloaded again.
