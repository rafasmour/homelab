# syntax=docker/dockerfile:1
# Strata (https://github.com/Niko1221/Strata) for the RX 7900 XT (gfx1100), serving Qwen4-35B-A3B
# (multi: GSQ-RCO IQ3_XXS, .env; single: UD-Q4_K_M, .env.single) through Strata's OpenAI-compatible server. llama-swap (../llama-swap) starts and
# stops it; there is no compose service. Build:
#
#   cd /home/tom/docker/homelab/strata
#   docker build -t strata:gfx1100 --build-arg STRATA_REF=$(sed -n 's/^STRATA_REF=//p' .env) .
#
# - ROCm comes from AMD's TheRock wheels (gfx110X-dgpu, 7.10.0a20251120, the version Strata's rx7900
#   package pins), not from the 31 GB rocm/dev-ubuntu base.
# - Engine: `strata` at -DSTRATA_GEOMETRY=q4_lite (the Qwen4-35B-A3B shape), native CPU code for the
#   Ryzen 7 1800X (AVX2), gfx1100 only. Benchmarks and the model-file recipe:
#   /home/tom/docker/projects/strata-exp/RESULTS.md.
# - Runtime settings come from .env (docker run --env-file): the entrypoint below writes the server's
#   config JSON from the STRATA_* variables and starts terminal/serve/server.py on ${PORT:-8080}.

FROM ubuntu:24.04
ARG STRATA_REPO=https://github.com/Niko1221/Strata.git
ARG STRATA_REF=3f72fa282604d2405e00a73c928c5076bc0c0df0
ARG ROCM_INDEX=https://rocm.nightlies.amd.com/v2/gfx110X-dgpu/
ARG ROCM_WHEEL=7.10.0a20251120
ARG ARCH=gfx1100
ARG JOBS=4
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential ca-certificates git python3 python3-venv python3-dev libnuma1 libgomp1 libatomic1 \
        zlib1g-dev curl procps \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --filter=blob:none "$STRATA_REPO" /src \
 && git -C /src checkout --detach "$STRATA_REF" \
 && git -C /src rev-parse --short=9 HEAD > /src/BUILD_ID \
 && rm -rf /src/.git

RUN python3 -m venv /venv \
 && pip install --no-cache-dir -r /src/terminal/requirements.txt -r /src/terminal/requirements-build.txt \
 && pip install --no-cache-dir --index-url "$ROCM_INDEX" "rocm[libraries,devel]==$ROCM_WHEEL" \
 && rocm-sdk init \
 && root=$(rocm-sdk path --root) \
 && sp=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])') \
 && lib=$(ls -d "$sp"/_rocm_sdk_libraries_* | head -1) \
 && ln -s "$root" /opt/rocm && ln -s "$lib" /opt/rocm-libs \
 && ls /opt/rocm/llvm/bin/clang++ /opt/rocm-libs/lib >/dev/null

ENV ROCM_PATH=/opt/rocm HIP_PATH=/opt/rocm HIP_PLATFORM=amd HIP_COMPILER=clang HIP_RUNTIME=rocclr \
    LD_LIBRARY_PATH=/opt/rocm/lib:/opt/rocm-libs/lib

WORKDIR /src
RUN set -e; root=$(readlink -f /opt/rocm); libs=$(readlink -f /opt/rocm-libs); \
    bitcode=$root/lib/llvm/amdgcn/bitcode; [ -d "$bitcode" ] || bitcode=$root/amdgcn/bitcode; \
    cmake -G Ninja -S engine -B /build/q4lite -DCMAKE_BUILD_TYPE=Release \
        -DSTRATA_ENABLE_HIP=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_BUILD_TESTS=OFF \
        -DSTRATA_GEOMETRY=q4_lite -DSTRATA_NATIVE_EXPERTS=ON -DSTRATA_Q6K_EXPERTS=ON -DSTRATA_PORTABLE=OFF \
        -DCMAKE_HIP_ARCHITECTURES=$ARCH \
        -DCMAKE_HIP_COMPILER=$root/llvm/bin/clang++ -DCMAKE_HIP_COMPILER_ROCM_ROOT=$root \
        "-DCMAKE_PREFIX_PATH=$root;$libs" \
        "-DCMAKE_HIP_FLAGS=-isystem $root/include --rocm-path=$root --rocm-device-lib-path=$bitcode"; \
    cmake --build /build/q4lite --target strata -j "$JOBS"; \
    mkdir -p /opt/strata; cp /build/q4lite/strata /opt/strata/strata; \
    python3 tools/packaging/stage_tuning.py --stage /opt/strata --archs "$ARCH" --rocm "$root" || true; \
    rm -rf /build; \
    /opt/strata/strata --geometry | head -1 | grep -qx q4_lite

# Picture reader for Qwen4 (docs/QWEN4_35B.md section 10): Strata's own Qwen-VL tower on the CPU, resident in RAM.
RUN cmake -S terminal/tools/vision -B /build/vision -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_PORTABLE=OFF \
 && cmake --build /build/vision --target strata-vision -j "$JOBS" \
 && cp "$(find /build/vision -type f -name strata-vision -perm -u+x | head -1)" /opt/strata/strata-vision \
 && rm -rf /build

# Entrypoint: STRATA_* variables -> /tmp/strata.json -> serve.server.
#   STRATA_MODEL_NAME   name the server answers to          STRATA_ALIASES     extra names, comma-separated
#   STRATA_TOKENIZER    tokenizer dir (from the pack)       STRATA_ARGS        engine arguments, shell syntax
#   STRATA_ENGINE_ENV   engine env, "K=V K=V"               STRATA_PARALLEL    slots (1 = one request at a time)
#   STRATA_API_KEY      required key (also turns off the host-name check)
#   STRATA_VISION_MMPROJ  mmproj GGUF: turns on pictures (CPU reader)   STRATA_VISION_MODEL  trunk GGUF for the reader
#   STRATA_VISION_THREADS (8)   STRATA_VISION_MAX_TOKENS  image-token cap per picture (1024)
COPY <<'EOF' /opt/strata/entrypoint.py
import json, os, shlex, sys
e = os.environ.get
cfg = {
    "exe": "/opt/strata/strata",
    "backend": "hip",
    "cwd": "/src/terminal",
    "model_name": e("STRATA_MODEL_NAME", "strata"),
    "tokenizer": e("STRATA_TOKENIZER", ""),
    "log": e("STRATA_LOG", "/tmp/strata-engine.log"),
    "args": shlex.split(e("STRATA_ARGS", "")),
    "env": dict(kv.split("=", 1) for kv in shlex.split(e("STRATA_ENGINE_ENV", ""))),
}
if e("STRATA_ALIASES"):
    cfg["aliases"] = [a.strip() for a in e("STRATA_ALIASES").split(",") if a.strip()]
if int(e("STRATA_PARALLEL", "1")) > 1:
    cfg["parallel"] = int(e("STRATA_PARALLEL"))
if e("STRATA_API_KEY"):
    cfg["api_key"] = e("STRATA_API_KEY")
if e("STRATA_VISION_MMPROJ"):
    cfg["vision"] = {"exe": "/opt/strata/strata-vision", "mmproj": e("STRATA_VISION_MMPROJ"),
                     "model": e("STRATA_VISION_MODEL", ""), "gpu": False,
                     "threads": int(e("STRATA_VISION_THREADS", "8")),
                     "max_tokens": int(e("STRATA_VISION_MAX_TOKENS", "1024"))}
with open("/tmp/strata.json", "w") as f:
    json.dump(cfg, f, indent=1)
os.chdir("/src/terminal")
os.execv(sys.executable, [sys.executable, "-m", "serve.server", "--engine", "strata", "--config", "/tmp/strata.json",
                          "--host", "0.0.0.0", "--port", e("PORT", "8080")])
EOF

ENV PATH=/opt/strata:/venv/bin:$PATH
EXPOSE 8080
ENTRYPOINT ["python3", "/opt/strata/entrypoint.py"]
