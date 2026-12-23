# ComfyUI for the RX 7900 XT (gfx1100). ComfyUI has no official image.
# - PyTorch comes from AMD's multi-arch index with only the gfx1100 kernels (the pytorch.org ROCm build
#   pulls kernels for every GPU). ROCm 7.14 is the oldest version with ComfyUI's dynamic VRAM on AMD, and
#   comfy-kitchen's HIP backend (hardware int8/w4a8/w6a8 kernels) links libamdhip64.so.7.
FROM python:3.12-slim

ARG ROCM_INDEX=https://repo.amd.com/rocm/whl-multi-arch/
ARG TORCH_VERSION=2.13.0+rocm7.14.0
ARG TORCHVISION_VERSION=0.28.0+rocm7.14.0
ARG GFX=gfx1100

RUN apt-get update \
 && apt-get install -y --no-install-recommends git libgl1 libglib2.0-0 libgomp1 libatomic1 \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --index-url "$ROCM_INDEX" --extra-index-url https://pypi.org/simple \
      "torch[device-$GFX]==$TORCH_VERSION" "torchvision==$TORCHVISION_VERSION"

# Declared here, below the PyTorch layer, so a ComfyUI upgrade does not download PyTorch again.
ARG COMFYUI_VERSION=v0.49.0
RUN git clone --depth 1 --branch "$COMFYUI_VERSION" https://github.com/Comfy-Org/ComfyUI.git /app \
 && pip install --no-cache-dir -r /app/requirements.txt \
 && python -c "import torch; v=torch.__version__; assert 'rocm' in v, v; print(v, torch.version.hip)"

# Triton compiles the kernels comfy-kitchen has no HIP version of, and needs a C compiler at run time.
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8188
ENTRYPOINT ["python", "main.py", "--listen", "0.0.0.0", "--port", "8188", "--base-directory", "/data"]
