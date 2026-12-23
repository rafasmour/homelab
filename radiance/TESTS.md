# What has been tried on this card

For anyone (people or agents) about to change or benchmark the local models. Last update 2026-12-23. Add new results here, failures too.

**Host:** RX 7900 XT 20 GB (gfx1100, RDNA3), Ryzen 7 1800X, 15 GB RAM, PCIe 3.0, Resizable BAR off, card capped at 231 W (default 257 W).
**Engine:** Radiance 2.12.1 unless noted. Speeds are tokens per second; "reads" = prompt processing, "writes" = generation.

## Current presets and what is still unproven

| Preset | Checked | Not checked |
|---|---|---|
| `qwen4-multi` | 7 of 7 answers (13K recall and picture included), 15 of 15 tool tasks; same settings: 3 of 3 hidden codes in five 185K chats | `prefill-interleave: auto:0.5`, `checkpoint-draft-window` |
| `qwen4-single` | file validates | never loaded: 393K context (estimate: about 400K fits), 7 guesses with i6r, `checkpoint-draft-window` |
| `glimmer-multi` | first 5 short answers, then the run was stopped | 13K recall, picture, tool tasks, long chats, `prefill-interleave: auto:0.5` |
| `glimmer-single` | file validates | never loaded: 836K context (estimate), 15 coupled guesses with embedding and vision in RAM |

No preset has had an hours-long run. To validate a file without the GPU: `radiance --config FILE --check`.

## How to measure

- **Two tests, never mix their writing speeds.** *Chat test*: four ordinary chat prompts plus 2K and 13K prompts (`bench_radiance.py`). *Engine test*:
  Radiance's own `diagnose` (`kt.py diag`), more predictable text, so higher numbers.
- Prefer ms per step and tokens per step (engine test): they repeat within a few percent. Tokens per second in single runs moves about 10 %.
- The GPU must be free: `projects/radiance-exp/unload.sh`, then run through `gpublock.sh` (in `projects/llama.cpp-RDNA3/build-bins/night-20261222/`).
- **Those scripts still mount `/mnt/ai-models/radiance`, now empty.** Point them at `homelab/radiance/models` first. `unload.sh` also asks the old
  Strata container for its state, and `bench_radiance.py check` needs `strata-exp/bench` and `quality.py` next to `gpublock.sh`.
- Glimmer thinks at `xhigh` by default. A 1,500-token reply limit gave empty answers that looked like failures; use 8,000 or a lower `reasoning_effort`.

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

- **Power limit** at the default 257 W (needs root): `echo 257000000 | sudo tee /sys/class/drm/card1/device/hwmon/hwmon*/power1_cap`, with no model loaded.
- **Resizable BAR:** the engine reports it off as costing launch rate. The board is a B450M DS3H (BIOS F2) with a Ryzen 7 1800X; it may not be possible.
- **`prefill-interleave`:** default `auto:0.25`. Higher = smoother replies during long prompts, slower reading of those prompts. A fixed 4 would be
  fewer steps than the default gives Glimmer.
- A Radiance file with a bf16 n-gram table (the current file packs a 19 GiB one, about 8-bit), and Greek quality against the old Strata setup, which had a
  multilingual fix merged in.

## Sources

Raw data: `/home/tom/docker/projects/radiance-exp/{logs,diag,kld,configs}`. Earlier tests of 8 and 22 December (Strata, llama.cpp, PolyStrata, RustingStrata):
`/home/tom/docker/projects/strata-exp/RESULTS.md`.
The settings of the retired engines are in `/home/tom/docker/projects/retired-engines-settings-20261223.tar.gz` (contains keys: keep it private).
