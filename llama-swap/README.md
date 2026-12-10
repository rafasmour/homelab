# llama-swap

One OpenAI-compatible address, `https://ai.<DOMAIN>/v1` (or `http://llama-swap:8080/v1` on the `webgateway`
network), for engines that
cannot share the RX 7900 XT (one at a time):

| Entry | Engine | Container | Names |
|---|---|---|---|
| `llama-cpp` | llama.cpp router ([../llama-cpp](../llama-cpp/README.md)) | `llama-server` (its own compose stack) | every preset and downloaded model the router lists |
| `qwen-4-35b-a3b-strata` | Strata ([../strata/Dockerfile](../strata/Dockerfile)), Qwen4-35B-A3B GSQ-RCO IQ3_XXS, 3 slots x 192K (`../strata/.env`) | `strata-qwen4`, started by llama-swap | `qwen-4-35b-a3b-strata`, `qwen-4-35b-a3b-multi` |
| `qwen-4-35b-a3b-strata-q4` | Strata, Qwen4-35B-A3B Unsloth UD-Q4_K_M, 1 slot x 192K (`../strata/.env.single`) | `strata-qwen4-q4`, started by llama-swap | `qwen-4-35b-a3b-strata-q4`, `qwen-4-35b-a3b-single` |

A request names a model; llama-swap stops the engine that holds the GPU (`docker stop`) and starts the other
(`docker start` / `docker run`), then proxies. Switching costs a cold load: ~1 min for llama.cpp, minutes for Strata.
The two Strata entries are separate engines too, so alternating `-multi` and `-single` requests swaps between them.
Qwen4 runs only on Strata since 2026-12-09 (the llama.cpp Qwen4 preset and its GGUF were removed).

## Files

- `config.template.yaml`: the hand-written config. Each entry has `aliases: []  # @discover <id>`.
- `gen-config.py`: writes `data/config.yaml` (what llama-swap reads; `--watch-config` reloads it) from the
  template and the engines' `GET /v1/models`. Event-driven: Docker `start` events of the engine containers, and the
  llama.cpp router's `GET /models/sse` (reload, download finished, model removed). A stopped engine keeps the names
  it listed last (`data/models.json`); before an engine has answered once, its names come from
  `../llama-cpp/models/router-config.ini`, `../strata/.env` and `../strata/.env.single`.
- `Dockerfile`: `docker:cli` + the llama-swap release binary (checksum-pinned) + python3 for the generator.

## Setup

```sh
cp .env.example .env                       # LLAMA_API_KEY = the value in ../llama-cpp/.env
docker build -t strata:gfx1100 --build-arg STRATA_REF=$(sed -n 's/^STRATA_REF=//p' ../strata/.env) ../strata
docker compose up -d --build
```

Strata's model files (trunk view, pack, expert profile, MTP runtime) must exist in
`../llama-cpp/models/qwen/qwen-4-35b-a3b/GSQ-RCO-IQ3_XXS/strata/` (multi) and `.../UD-Q4_K_M/strata/` (single)
(+ `shared/`: n-gram table, mmproj) (recipe:
`/home/tom/docker/projects/strata-exp/RESULTS.md`).

## Security and limits

- The container mounts `/var/run/docker.sock`: root-equivalent control of the host's Docker.
- Traefik publishes it at `https://ai.<DOMAIN>` (it took the route over from `llama-server`). Every path except
  `/health` needs the shared `LLAMA_API_KEY`, the `/ui` dashboard and `/upstream/<model>/...` included; llama-swap checks
  it and the engines check it again. `/upstream/llama-cpp/models...` reaches the llama.cpp router's download API.
- While Strata holds the GPU, `llama-server` is stopped: clients that call it directly (models UI, Hindsight's
  relay) fail until a llama.cpp model is requested through llama-swap again.
- Restarting llama-swap stops the running engine and preloads the Strata multi engine.
