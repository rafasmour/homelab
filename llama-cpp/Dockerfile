# syntax=docker/dockerfile:1

# ROCm/HIP build for RDNA3 (gfx1100: RX 7900 XT/XTX/GRE). Two stages:
#   builder: the ROCm 10.1.0 "-full" image (AMD TheRock packaging: the whole
#            user space under /opt/rocm -> /opt/rocm/core-10.1, compilers,
#            HIP, rocBLAS, hipBLAS, hipBLASLt and kernels for every GPU arch,
#            about 31 GB). Fetches LLAMA_REF, compiles every llama.cpp tool
#            through ccache (BuildKit cache mount), then collects the ROCm
#            runtime the binaries need into /rocm-runtime.
#   final:   ubuntu:24.04 (same release as the ROCm image: glibc 2.39,
#            libstdc++ of GCC 14) plus /rocm-runtime (only the ROCm libraries
#            the binaries load and the kernels for AMDGPU_TARGETS) and all of
#            build/bin; about 5.5 GB, 4.8 GB of it the statically linked tools.
# Build arguments: ROCM_IMAGE, LLAMA_REPO, LLAMA_REF, MAX_JOBS, AMDGPU_TARGETS,
# FA_QUANTS (each explained where it is declared).
# The previous Dockerfile (runtime on the whole ROCm image, about 37 GB) is
# kept as Dockerfile.bak-20261207-before-slim, the way back if needed.
# The collector expects the TheRock layout (ROCm 10.x); the 7.2 line
# (rocm/dev-ubuntu-24.04:7.2.4-complete) needs the previous Dockerfile.
# The digest pins the exact 10.1.0-full image (a tag can be re-pushed). To move
# to a newer push: docker pull rocm/dev-ubuntu-24.04:10.1.0-full, then
#   docker image inspect rocm/dev-ubuntu-24.04:10.1.0-full --format '{{index .RepoDigests 0}}'
ARG ROCM_IMAGE=rocm/dev-ubuntu-24.04:10.1.0-full@sha256:5ed1362ea542a928651e4c710b44024ebe98870f74159cb70f0265aec8ef0abe

FROM ${ROCM_IMAGE} AS builder

ARG DEBIAN_FRONTEND=noninteractive
ARG LLAMA_REF=main
ARG LLAMA_REPO=https://github.com/ggml-org/llama.cpp
# Parallel compile jobs. 8, not every thread (16): the host has about 15 GB of
# RAM and the production router keeps several GB of it; one HIP compile job
# (flash-attention template instances) takes up to about 1 GB, and 16 jobs ran
# the host into swap. Empty (as Compose passes an unset MAX_JOBS) also means 8.
ARG MAX_JOBS=8
# gfx1100 = Navi 31, gfx1101 = Navi 32, gfx1102 = Navi 33.
ARG AMDGPU_TARGETS=gfx1100
# K-V cache type pairs compiled for flash attention (GGML_CUDA_FA_QUANTS also
# covers HIP). Upstream default plus q8_0-q4_0 (K q8_0, V q4_0); a pair that is
# not compiled cannot run on the GPU. "all" compiles every pair (much slower build).
ARG FA_QUANTS="q4_0-q4_0;q8_0-q8_0;f16-f16;bf16-bf16;q8_0-q4_0"

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        ccache \
        cmake \
        git \
        libcurl4-openssl-dev \
        libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# LLAMA_REPO/LLAMA_REF select the source tree (e.g. a fork). An empty LLAMA_REF, or "main" on a
# repository without a main branch (upstream uses master), builds the
# repository's default branch. Only the files of that one commit are fetched
# (depth 1); the commit history alone (no trees or files, about 15 MB) is
# fetched afterwards, because llama.cpp's build number is "git rev-list --count
# HEAD" and would otherwise be 1. A full commit id, branch or tag is fetched
# directly; an abbreviated commit id is resolved from that history first.
RUN <<'EOF' bash
set -euo pipefail
git init -q /llama.cpp
cd /llama.cpp
git remote add origin "${LLAMA_REPO}"
ref="${LLAMA_REF}"
if [ -z "$ref" ] || { [ "$ref" = "main" ] && ! git ls-remote --exit-code --heads origin main >/dev/null; }; then
    ref="$(git ls-remote --symref origin HEAD | sed -n 's@^ref: refs/heads/\([^[:space:]]*\)[[:space:]]*HEAD$@\1@p')"
fi
if git fetch -q --depth 1 origin "$ref"; then
    git checkout -q FETCH_HEAD
    git fetch -q --filter=tree:0 --unshallow origin "$ref"
else
    echo "\"$ref\" is not a branch, tag or full commit id on ${LLAMA_REPO}; resolving it as an abbreviated commit id"
    git fetch -q --filter=tree:0 origin '+refs/heads/*:refs/remotes/origin/*'
    git checkout -q "$(git rev-parse --verify "$ref^{commit}")"
fi
git log -1 --format='llama.cpp source: %H %cd'
EOF

WORKDIR /llama.cpp

# ccache keeps compiled objects in a BuildKit cache mount, so a rebuild of a
# nearby commit only compiles the files that changed (the HIP kernel files
# included: ccache supports clang's -x hip). The cache lives in the builder
# cache, not in an image; "docker builder prune" empties it. The statistics of
# this build are printed at the end of the step (docker build --progress=plain).
ENV CCACHE_DIR=/root/.cache/ccache \
    CCACHE_MAXSIZE=10G

# Upstream removed rocWMMA flash attention (#26046) and uses its own RDNA3
# WMMA kernels, so neither rocwmma-dev nor GGML_HIP_ROCWMMA_FATTN is needed
# (forks with an older base, e.g. K2-Horizon, would need both back).
RUN --mount=type=cache,id=llama-cpp-rocm-ccache,target=/root/.cache/ccache,sharing=locked \
    ccache --zero-stats >/dev/null \
    && HIPCXX="$(hipconfig -l)/clang" HIP_PATH="$(hipconfig -R)" \
    cmake -S . -B build \
        -DGGML_HIP=ON \
        -DGGML_CUDA_FA_QUANTS="${FA_QUANTS}" \
        -DGGML_HIP_GRAPHS=ON \
        -DGGML_NATIVE=ON \
        -DAMDGPU_TARGETS="${AMDGPU_TARGETS}" \
        -DGGML_CURL=ON \
        -DLLAMA_OPENSSL=ON \
        -DBUILD_SHARED_LIBS=OFF \
        -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
        -DLLAMA_BUILD_TESTS=OFF \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_COMPILER_LAUNCHER=ccache \
        -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
        -DCMAKE_HIP_COMPILER_LAUNCHER=ccache \
    && cmake --build build --config Release -j "${MAX_JOBS:-8}" \
    && ccache --show-stats --verbose

# ROCm runtime of the final stage, collected into /rocm-runtime under the same
# paths, so the RUNPATH/$ORIGIN lookups of the binaries and ROCm libraries
# still resolve:
#  - every shared library under /opt that ldd resolves for build/bin: HIP, HSA,
#    comgr (and the LLVM/clang libraries it links), rocBLAS, hipBLAS,
#    hipBLASLt (rocRoller, origami), rocSOLVER, roctx, rocprofiler-register,
#    kpack and TheRock's bundled libdrm, libnuma, libelf, zlib, zstd, ...;
#  - their device code for AMDGPU_TARGETS only: TheRock moves it out of the
#    libraries into <rocm>/.kpack/<family>_lib_<arch>.kpack archives, named in
#    each library's .rocm_kpack_ref section;
#  - the rocBLAS (Tensile) and hipBLASLt kernel libraries for AMDGPU_TARGETS
#    only, plus any arch-independent files next to them;
#  - libdrm's amdgpu.ids (GPU marketing names) if a library names one by path;
#    TheRock's libdrm has the table built in (inline_amdgpu_ids), so none is.
# Everything else the ROCm libraries can dlopen is optional and unused here:
# HSA's profiler, WSL and hot-swap plugins (aqlprofile, rocdxg, rocjitsu) and
# HIP's OpenGL interop.
RUN <<'EOF' bash
set -euo pipefail
dst=/rocm-runtime
archs="$(printf '%s' "$AMDGPU_TARGETS" | tr ',;' '  ')"
put() { mkdir -p "$dst$(dirname "$1")"; cp -a "$1" "$dst$1"; }
ldd_out="$(for f in build/bin/*; do ldd "$f" || true; done)"
if grep -q 'not found' <<<"$ldd_out"; then grep 'not found' <<<"$ldd_out"; exit 1; fi
libs="$(awk '$3 ~ /^\/opt\// {print $3}' <<<"$ldd_out" | sort -u)"
[ -n "$libs" ] || { echo "no ROCm libraries found by ldd"; exit 1; }
for l in $libs; do
    p="$(realpath "$(dirname "$l")")/$(basename "$l")"
    mkdir -p "$dst$(dirname "$p")"
    cp -L "$p" "$dst$p"
    root="${p%/lib/*}"
    for k in $(strings -n 8 "$p" | grep -oE '\.kpack/[A-Za-z0-9_]+_@GFXARCH@\.kpack' | sort -u); do
        for a in $archs; do
            f="$root/${k/@GFXARCH@/$a}"
            [ -f "$f" ] || { echo "missing $f (named by $p)"; exit 1; }
            put "$f"
        done
    done
    for ids in $(strings -n 8 "$p" | grep -E '^/.*/amdgpu\.ids$' || true); do
        [ -f "$ids" ] && put "$ids"
    done
    d="$(dirname "$p")"
    for t in rocblas/library hipblaslt/library; do
        [ -d "$d/$t" ] && [ ! -d "$dst$d/$t" ] || continue
        mkdir -p "$dst$d/$t"
        find "$d/$t" -mindepth 1 -maxdepth 1 -type f ! -name '*gfx*' -exec cp -a {} "$dst$d/$t/" \;
        for a in $archs; do
            n="$(find "$d/$t" -mindepth 1 -maxdepth 1 \( -name "*_${a}.*" -o -name "*_${a}_*" -o -name "*-${a}.*" -o -name "$a" \) | wc -l)"
            [ "$n" -gt 0 ] || { echo "no $a kernels in $d/$t"; exit 1; }
            find "$d/$t" -mindepth 1 -maxdepth 1 \( -name "*_${a}.*" -o -name "*_${a}_*" -o -name "*-${a}.*" -o -name "$a" \) -exec cp -a {} "$dst$d/$t/" \;
        done
    done
done
echo "ROCm runtime for $archs:"
(cd "$dst" && du -sh opt/*/*/* opt/*/*/lib/* 2>/dev/null | sort -h | tail -25)
du -sh "$dst"
EOF

FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive

# libc6, libstdc++6 and libgcc-s1 are listed so they are brought up to the
# archive's current versions, never older than the builder's. curl stays for
# manual checks inside the container (docker exec llama-server curl ...).
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        libc6 \
        libcurl4t64 \
        libgcc-s1 \
        libgomp1 \
        libssl3t64 \
        libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /rocm-runtime/ /

# 1. Create a non-root user. UID/GID 999, as in every earlier image: the
# router's downloads in models/cache belong to it.
RUN groupadd -r -g 999 llama && useradd -r -u 999 -g llama -m -d /home/llama llama

# Every llama.cpp tool (llama-cli, llama-bench, llama-quantize, ...) is installed;
# llama-server stays the entrypoint.
COPY --from=builder /llama.cpp/build/bin/ /usr/local/bin/

# Fail the build if a tool cannot find a shared library in this runtime.
RUN missing="$(for f in /usr/local/bin/*; do ldd "$f" 2>&1 | grep 'not found' | sed "s|^|$f:|"; done)"; \
    if [ -n "$missing" ]; then echo "$missing"; exit 1; fi

# Kernel arguments in device memory cut per-launch latency, which bounds
# small-MoE token generation; hipBLASLt speeds up large prompt matmuls.
# LLAMA_SCHED_PER_SIZE (llama.cpp-RDNA3 fork): batches of up to 8 tokens keep
# one allocated graph per size, so speculative verify batches of varying
# length reuse their graphs (needed for spec-draft-p-min to pay off).
ENV HIP_FORCE_DEV_KERNARG=1 \
    ROCBLAS_USE_HIPBLASLT=1 \
    LLAMA_SCHED_PER_SIZE=1

# 2. Set ownership of the directory where models will be mounted (if needed)
# Ensure the user has permissions to read the /models volume
RUN mkdir -p /models && chown llama:llama /models

# 3. Switch to the non-root user
USER llama

EXPOSE 8080

ENTRYPOINT ["/usr/local/bin/llama-server"]

CMD ["--host", "0.0.0.0", "--port", "8080"]
