# Radiance

[Radiance](https://radiance.stilldeadco.de/changelog/) 2.14.0 (`stilldeadcode/radiance:2.14.0`) serves the local language models on
the RX 7900 XT. There is no compose file: [llama-swap](../llama-swap/README.md) starts and stops one container per preset.

| Settings file, model name | Chats | Context | Chat memory | Guesses |
|---|---|---|---|---|
| `qwen4-multi.yaml`, `qwen-4-35b-a3b-multi` | 3 | 532K shared, up to 196K each | i4r | 3 |
| `qwen4-single.yaml`, `qwen-4-35b-a3b-single` | 1 | up to 344K | i6r | 7 |
| `glimmer-multi.yaml`, `muse-glimmer-1.5-30b-multi` | 3 | 841K shared, 280K each | i8 | 7 |
| `glimmer-single.yaml`, `muse-glimmer-1.5-30b-single` | 1 | about 836K | i8 | 15 coupled |

- `models/` (not in git): `qwen4-35b-a3b-iq3r-s-v4-df2-1215.rad` (39.5 GB) and `muse15-iq4r-s-v4-i8head.rad` (17.8 GB) from
  StillDeadcode on Hugging Face.
- `seccomp-radiance.json`: Docker's seccomp profile plus what Radiance needs for `io_uring`.
- The API key is llama-swap's `LLAMA_API_KEY`.
- **Glimmer keeps chats across restarts:** on stop they are written to `cache/` (chat content, up to about 2 GB per preset, never commit it), and the next start loads and
  deletes the file. To switch it off, remove `prefix-cache-save` from the two Glimmer presets.
- The picture reader of both models stays on disk (`vision-tower-placement: disk`) and is read for each picture. Glimmer keeps its
  embedding in RAM: about 5 GB, 7.8 GB while loading. Qwen4 needs about 3 GB, 4 GB while loading. It thinks at its highest level unless a request
  sets `reasoning_effort` (`low`, `medium`, `high`, `xhigh`; `none` acts as `low`); a small `max_tokens` can then end the reply before the answer.
- Never set `RADIANCE_AQL_HOST_CHAIN=1` on this board (Resizable BAR is off): it drops to 8 tokens per second.

**Everything that was tried, with numbers: [TESTS.md](TESTS.md).** Read it before changing a setting.
