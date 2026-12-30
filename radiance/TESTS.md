# What has been tried on this card

For anyone (people or agents) about to change or benchmark the local models. Last update 2026-12-29. Add new results here, failures too.

**Host:** RX 7900 XT 20 GB (gfx1100, RDNA3), Ryzen 7 1800X, 15 GB RAM, PCIe 3.0, Resizable BAR off, card capped at 231 W and 2,300 MHz on purpose (600 W power supply, see `/usr/local/sbin/gpu-tune.sh`).
**Engine:** production runs Radiance 2.14.0 since 2026-12-29; the tables below were measured on 2.12.1 unless noted, and 2.14.0 is equally fast (next section). Speeds are tokens per second; "reads" = prompt processing, "writes" = generation.

## Current presets and what is still unproven

| Preset | Checked | Not checked |
|---|---|---|
| `qwen4-multi` | on 2.14.0: 7 of 7 answers (13K recall and picture included), 15 of 15 tool and code tasks; on 2.12.1: 3 of 3 hidden codes in five 185K chats | gain of `checkpoint-draft-window` |
| `qwen4-single` | on 2.14.0: 7 of 7 answers, 15 of 15 tasks | a chat filled to 344K, gain of `checkpoint-draft-window` |
| `glimmer-multi` | live settings: 7 of 7 answers, 15 of 15 tasks (`reasoning_effort: low`), a 24K chat across a restart | longer chats |
| `glimmer-single` | live settings: 7 of 7 answers, 15 of 15 tasks (`reasoning_effort: low`), a 16K chat across a restart | longer chats |

No preset has had an hours-long run. To validate a file without the GPU: `radiance --config FILE --check`.

## How to measure

- **Two tests, never mix their writing speeds.** *Chat test*: four ordinary chat prompts plus 2K and 13K prompts (`bench_radiance.py`). *Engine test*:
  Radiance's own `diagnose` (`kt.py diag`), more predictable text, so higher numbers.
- Prefer ms per step and tokens per step (engine test): they repeat within a few percent. Tokens per second in single runs moves about 10 %.
- The GPU must be free: `projects/radiance-exp/unload.sh`, then run through `gpublock.sh` (in `projects/llama.cpp-RDNA3/build-bins/night-20261222/`).
- `RAD_VER=<version>` chooses the engine version for `bench_radiance.py` and `kt.py`. `bench_radiance.py check` needs `strata-exp/bench` and `quality.py` next to
  `gpublock.sh`. `prodtest.py` sends a sum, a tool call and a picture through llama-swap to all four presets.
- Glimmer thinks at `xhigh` by default. A 1,500-token reply limit gave empty answers that looked like failures; use 8,000 or a lower `reasoning_effort`.

## 2.12.1 against 2.14.0 (2026-12-29)

Production presets, engine test, medians of 2 (Qwen4) or 3 (Glimmer) loads each. Tokens per step depend on the text a run happens to write.

| Preset | ms/step, 1 chat | ms/step, 3 chats | Reads 4K | Writes, 3 chats |
|---|---:|---:|---:|---:|
| `qwen4-multi` | 17.43 -> 17.20 | 24.3 -> 24.5 | 5,320 -> 5,355 | 327 -> 304 |
| `glimmer-multi` | 43.25 -> 43.00 | 49.6 -> 50.5 | 1,000 -> 1,000 | 192 -> 204 |

- **Accuracy:** identical to the last digit (`kt.py kld`: Qwen4 i4r 0.01962, Glimmer i8 0.00516).
- **`vision-tower-placement: disk`** (new): Glimmer peak RAM 9.8 -> 7.8 GB, a picture 5.5 -> 8.5 s. Qwen4 needs 0.85 GB less, a picture takes about 3 s.
- **`qwen4-single` never worked with 393K context**, on either version: 0.35 GiB of VRAM too little. 344K loads and passes.
- **Qwen4 can refuse to start when the host has little free RAM** ("cannot be held in host memory", seen with 5.6 GB available). The disk setting asks for less.
- Score runs (`kld`) with guessing off must also drop `draft-depth`, or 2.14.0 refuses to start.

**Where one decode step goes** (unprofiled, `RADIANCE_AQL_STAMP`, 2.14.0):

| | Step | Largest kernel | GPU idle between launches |
|---|---:|---|---:|
| Glimmer | 39.2 ms | `iqr_tile_kernel` 33.3 ms (85 %) | 3.4 ms |
| Qwen4 | 16.9 ms | `r3dh_gemm_i8v_kernel` 2.2 ms (13 %) | 3.6 ms |

**Fork or not (2026-12-29): no fork.** Kernels can be replaced from outside with an add-on library, so tuning them needs no fork. An add-on for
this card was built and tested: `projects/radiance-exp/r7900` (its README says how to build, test and switch it on). It is **not in production**.

| Stock -> add-on, 2 loads each | ms/step, 1 chat | ms/step, 3 chats | First token, 4K prompt |
|---|---:|---:|---:|
| `glimmer-multi` | 43.1 -> 40.9 (-5 %) | 50.7 -> 49.5 (-2 %) | 4.04 -> 3.73 s (-8 %) |
| `qwen4-multi` | 17.0 -> 17.0 (0 %) | 24.4 -> 24.3 (0 %) | 0.75 -> 0.74 s (-2 %) |

- **Accuracy:** prompt reading is bit-identical to stock. Steps of 2 to 5 tokens use a new kernel. Score against sums done in f64 (160 short
  texts, lower is better): stock 0.0048, add-on 0.0048; all tokens forced through the new kernel 0.0059, through stock's one-token kernel 0.0272.
- **Answers:** 7 of 7 direct checks and 15 of 15 tasks with Glimmer.
- **Risk:** Radiance refuses to start with an add-on built for another plugin version (tested: 2.12.1 is version 52, 2.14.0 is 54).
- **No gain:** compiling stock kernels for gfx1100 only, moving constants out of the loop, other block shapes, the new kernel at 8 tokens (7-23 % slower).
- **What limits this card instead:** the 231 W power cap is reached under load. **Leave it:** `/usr/local/sbin/gpu-tune.sh` sets 231 W and 2,300 MHz on
  purpose, because load spikes tripped the 600 W power supply on 2026-10-27. Resizable BAR is off, which leaves the GPU idle
  3.4-3.6 ms per step (21 % of a Qwen4 step). Neither was changed or measured with another setting.

## Settings search on 2.14.0 (2026-12-29)

**Qwen4: live since 2026-12-29:** `prefix-resume: nearest` on both, `busy-prefill-chunk: 1024` and `prefill-interleave: "auto:0.25"` on multi; 7 of 7 answers, 15 of 15 tasks, context unchanged.
**Glimmer: live since 2026-12-29.** Saved chats are in `radiance/cache/` (mounted as `/cache` in `../llama-swap/config.yaml`). Through llama-swap: sum, tool call and picture passed on both
presets, follow-ups 0.14-0.17 s, a chat survived an unload. Tools and logs: `projects/radiance-exp/tune2140/`. Old -> new.

| Glimmer | multi | single |
|---|---|---|
| Follow-up, first token (24K / 15K chat) | 1.8-2.2 -> 0.13-0.44 s | 1.7-1.95 -> 0.12-0.38 s |
| Longest pause of running chats, 4K / 30K prompt arriving | 2.04 -> 0.31 / 2.31 -> 0.35 s | one chat |
| First token of that new prompt, 4K / 30K | 5.33 -> 5.48 / 47.7 -> 43.3 s | one chat |
| ms per token, 320-token replies, 1 chat / 3 chats | 13.44 -> 11.85 / 6.14 -> 5.90 | 12.1 -> 12.0 |
| First token after stop and start, chat saved | 0.25 s (reads all again without: 24.8 s) | 0.20 s (16.0 s) |
| Engine load, new value with a saved chat to load | 15.9 -> 18.0 s | 13.2 -> 17.1 s |

- **Settings:** both `prefix-resume: nearest`, `reply-snapshot: on`, `prefix-cache-mib: 1024`, `prefix-cache-save: /cache/<preset>.kv` (needs a writable `/cache` mount for uid 65532);
  multi also `busy-prefill-chunk: 256`, `prefill-interleave: "auto:0.25"`, `draft-depth-stop: 0.35`. Both passed 7 of 7 answers and 15 of 15 tasks, context unchanged.
- **Costs:** a file with chat content on disk (0.5-2.1 GB seen), stopping takes up to 9 s, a resumed turn is not bit-identical to a fresh one, running chats write less while a prompt is read.
- **Qwen4 multi, 30K prompt arriving:** now 0.40 s pause, new chat's first token 9.96 s; `busy-prefill-chunk: 1024` + `auto:0.25`: 0.25 and 8.17 s (best); 512 + `auto:0.25`: 0.16 and 9.89 s.
  4K prompt: 0.40 and 1.08 s; 1024: 0.24 and 1.03 s; 512: 0.15 and 1.30-1.36 s. `prefix-resume: nearest`: follow-ups 0.20-0.22 -> 0.12-0.24 s. Writing speed the same with all of them.
- **Qwen4 chat saving costs context:** with `host-headroom-mib: 4096` and 7.4 GB available, multi drops from 531,888 to 354,492 shared tokens. At 8.4 GB it fits.
- **RAM for Qwen4 multi with the 4 GB reserve:** 7.4 GB available gives 531,888 tokens, 6.4 GB and less 357,720. The owner wants to keep the 4 GB reserve.
- **No gain:** Qwen4 `draft-depth-stop` 0.25, 0.40, 0.70 and minimum depth 3; Glimmer stop 0.20.

## Qwen4-35B-A3B, chat test (13K prompt)

| Setup | Quant | Chat memory | Guesses | Context | Reads | Writes, 1 chat | Writes, 3 chats |
|---|---|---|---|---|---:|---:|---:|
| Strata 0.2.34 (production until 2026-12-23) | IQ3_XXS | q4_0 | 3 | 3 x 196K | 1,790 | 112 | 148 |
| Strata 0.2.40 | IQ3_XXS | q4_0 | 3 | 3 x 196K | 2,592 | 134 | 180 |
| Carnelian 2026.12.8, default: **lost 7 of 8 long-prompt replies** | IQ3_XXS | q4_0 | 3 | 3 x 196K | about 3,550 | 156 | 175 |
| Carnelian, `STRATA_NH_IQD=0` (reliable) | IQ3_XXS | q4_0 | 3 | 3 x 196K | 2,994 | 153 | 168 |
| Radiance | IQ3R-S | i8 | 3 fixed | 3 x 32K | 5,460 | 132-137 | 257-264 |
| Radiance | IQ3R-S | i8 | 3 adaptive | 3 x 32K | 5,463 | 143-148 | 269-272 |
| Radiance | IQ3R-S | i8 | 7 adaptive | 3 x 32K | 5,450 | 142 | 214 |
| Radiance, `RADIANCE_AQL_HOST_CHAIN=1`: **never use** | IQ3R-S | i8 | 3 fixed | 3 x 32K | 5,230 | 8 | 19 |
| Strata 0.2.34 | UD-Q4_K_M | int8 | 3 | 1 x 98K | 1,795-3,775 | 84-92 | - |
| Strata 0.2.40 (one run) | UD-Q4_K_M | int8 | 3 | 1 x 98K | 557 | 70 | - |
| Radiance (batch 1024; 2048 did not fit) | IQ4R-S | i8 | 3 adaptive | 1 x 32K | 4,783 | 143 | - |

## Qwen4 on Radiance, engine test

| Quant | Chat memory | Guesses | Context | ms/step | Reads | Writes, 1 chat | Writes, 3 chats |
|---|---|---|---|---:|---:|---:|---:|
| IQ3R-S | i8 | 3 adaptive | 3 x 32K | 16.87 | 4,775 | 161 | 321 |
| IQ3R-S | i8 | 7 adaptive | 3 x 32K | 18.36 | 4,865 | 181 | 258 |
| IQ3R-S | i8 | 3 adaptive | 249K shared | 16.60 | 5,389 | 142 | 295 |
| IQ3R-S | i6r | 3 adaptive | 310K shared | 16.70 | 5,335 | 147 | 309 |
| IQ3R-S | i4r (batch 2048) | 3 adaptive | 535K shared | 16.76 | 5,445 | 148 | 299 |
| IQ4R-S | i8 | 7 adaptive | 1 x 65K | 18.27 | 4,519 | 152 | - |
| IQ4R-S | i6r | 7 adaptive | 1 x 98K | 18.31 | 4,713 | 146 | - |
| IQ4R-S | i4r | 7 adaptive | 1 x 131K | 19.21 | 4,608 | 153 | - |

The first two rows use six text types and short prompts, the others two text types and prompts of about 60K, so compare within each group.

**Chats filled to full length** (3 of 3 hidden codes found in all 5 chats of each):

| Quant | Chat memory | Context | Filled to | Reads | Writes | First token |
|---|---|---|---|---:|---:|---:|
| IQ3R-S | i6r | 3 x 122K | 122K | 5,260 | 122-130 | 23 s |
| IQ3R-S | i4r | 3 x 177K | 185K | 5,220 | 128-139 | 35 s |
| IQ4R-S | i6r | 1 x 98K | 98K | 4,718 | 131-136 | 21 s |

The same chat again from the cache: first token 0.6-0.9 s. With three such prompts at once the first chat wrote at only 32-34 while the others were read.

## Muse Glimmer 1.5 30B

IQ4R-S with i8 chat memory; the context is shared by all chats.

| Setup | Guesses | Context | Reads | Writes, chat test | Writes, engine test | Writes, 3 chats | RAM (peak) |
|---|---|---:|---:|---:|---:|---:|---:|
| llama.cpp fork, UD-Q4_K_XL, q8_0 | 3 | about 250K | 854 | 71 | - | - | - |
| All on card | 7 adaptive | 204K | 980 | 69 | 105 | 120 | 1.9 (5.0) GB |
| All on card | 15 adaptive | 202K | 1,002 | - | 123 | - | - |
| All on card | 15 coupled | 202K | 882-1,013 | - | 144 | 154-169 (2 chats, engine test) | 1.9 (5.0) GB |
| Embedding in RAM | 7 fixed | 580K | 976 | 62 | - | 124 | 5.1 (7.5) GB |
| Embedding in RAM | 7 adaptive | 580K | 974 | 64 | - | 131 | 5.1 (7.5) GB |
| Embedding in RAM | 7 coupled | 580K | 973 | 70 | - | 127 | 5.1 (7.5) GB |
| Embedding in RAM | 15 adaptive | 576K | 974 | 60 | - | 126 | 5.1 (7.5) GB |
| Embedding in RAM | 15 coupled | 576K | 973 | 71 | - | 121 | 5.1 (7.5) GB |
| Embedding and vision in RAM | 7 adaptive | 841K | 972 | 71 | - | 131 | 6.6 (9.2) GB |

Filled to 58K (all on card, 15 coupled): reads 894, writes 73-96, first token 65 s, 1.0 s from the cache. Step time grows 13 % from 4K to 64K.

## Accuracy of the chat memory formats

Difference from bf16 over about 110,000 positions (`kt.py kld`). The format does not change the speed.

| Model | Format | Mean KL | Same top token |
|---|---|---:|---:|
| Qwen4 IQ3R-S | i8 | 0.0113 | 96.1 % |
| | i6r | 0.0119 | 96.0 % |
| | i4r | 0.0196 | 94.9 % |
| Glimmer | i8 | 0.0052 | 98.1 % |

## Tried without gain, or refused

- **`rad-tune` (kernels tuned for this card):** Qwen4 162 -> 164, Glimmer 105 -> 107, step time within the spread; can change outputs. Not used.
  Glimmer's main kernel cannot be tuned (no reference for its weight format).
- **`draft-depth-load`, `draft-short-from`:** no effect with these drafters. **5 guesses:** refused by the Qwen4 plugin (tested: 3 and 7 work).
- **i6r and i4r for Glimmer:** refused. **Batch 4096 for Qwen4:** no faster than 2048 and costs about 0.5 GB of context.
- **Radiance 2.6.0:** no gfx1100 kernels for Qwen4.
- **`checkpoint-draft-window` for Glimmer:** no effect, by its documentation (needs a model with linear state).
- **Settings from a 2 x R9700 post on Reddit:** already covered here or only for two RDNA4 cards.

## Not tried yet

- **Resizable BAR:** the board is a Gigabyte B450M DS3H on BIOS F2 (August 2018) with a Ryzen 7 1800X; the option needs BIOS F60 or later. A Qwen4 step has about 876 launches with a median gap of
  3.6 us (Glimmer 947, 3.7 us). The engine's author measured 1.2-2.1 us on an R9700 with a large BAR. If this card got the same, a Qwen4 step would take 14.2-14.8 instead of 16.9 ms
  (14-19 % faster) and a Glimmer step 36.8-37.5 instead of 39.2 ms (5-7 %). Estimated, not measured. `RADIANCE_AQL_HOST_CHAIN=1` is no way around it (much slower).
- **`prefill-interleave`:** default `auto:0.25`. Higher = smoother replies during long prompts, slower reading of those prompts. A fixed 4 would be
  fewer steps than the default gives Glimmer.
- A Radiance file with a bf16 n-gram table (the current file packs a 19 GiB one, about 8-bit), and Greek quality against the old Strata setup, which had a
  multilingual fix merged in.

## Sources

Raw data: `/home/tom/docker/projects/radiance-exp/{logs,diag,kld,configs}`. Earlier tests of 8 and 22 December (Strata, llama.cpp, PolyStrata, RustingStrata):
`/home/tom/docker/projects/strata-exp/RESULTS.md`.
The settings of the retired engines are in `/home/tom/docker/projects/retired-engines-settings-20261223.tar.gz` (contains keys: keep it private).
