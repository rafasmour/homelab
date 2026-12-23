#!/bin/bash
# Downloads the MiniMax H3 files (Comfy-Org repackages) to models/; resumable. Runs hf in low-RAM mode.
set -e
D="$(cd "$(dirname "$0")" && pwd)/models"
mkdir -p $D/{diffusion_models,text_encoders,vae,loras,latent_upscale_models,embeddings,clip_vision,checkpoints}
export HF_XET_HIGH_PERFORMANCE=0 HF_HUB_DISABLE_TELEMETRY=1
hf download Comfy-Org/MiniMax-H3 --local-dir $D --max-workers 2 \
  diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors \
  vae/minimax_h3_video_vae_int8_convrot.safetensors vae/minimax_h3_audio_vae_fp32.safetensors loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors
hf download Comfy-Org/MiniMax-H3-Image --local-dir $D --max-workers 2 \
  diffusion_models/minimax_h3_image_pruned_w4a8.safetensors vae/minimax_h3_image_vae_fp16.safetensors
find $D -name '*.safetensors' -printf '%s %P\n'; echo DOWNLOAD_OK
