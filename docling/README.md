# Docling Serve — document parsing API

CPU-only [Docling](https://github.com/docling-project/docling) conversion service:
PDF, DOCX, XLSX, PPTX, images and HTML in, structured Markdown/JSON out
(layout, reading order, tables, OCR). MIT-licensed, from IBM Research via the
LF AI & Data Foundation.

## Why this stack (evaluation, 2026-12-11)

The parsing service had to fit a host with one AMD RX 7900 XT (20 GiB VRAM)
that is already ~99% occupied by the resident Strata assistant model
(`qwen-4-35b-a3b-multi`, llama-swap's GPU group is exclusive — only one engine
at a time) and 15 GiB of host RAM with heavy swap usage:

- **Chosen: `docling-serve-cpu`.** Small models (layout, TableFormer,
  RapidOCR) run on CPU in ~2 GB RAM, no VRAM, deterministic output, first-class
  table/layout handling. The official image ships torch CPU + model weights, so
  there are no runtime downloads.
- **Rejected: GPU vision LLM as the parsing engine.** Vision models are already
  available on demand (`ocr-xiaomi-0` and `gemma-4-31b-it-vision` router
  presets, plus Strata's own vision mmproj), but loading one evicts the
  assistant model and pays a multi-minute cold reload — wrong shape for an
  always-on service. VLMs also hallucinate on long documents and are slow per
  page; the router presets stay the ad-hoc route.
- **Rejected: marker / MinerU.** PyTorch pipelines tuned for CUDA, multi-GB
  memory footprint, no supported ROCm path here.
- **Rejected: `docling-serve-rocm`.** Exists upstream but is not published
  (~10 GB local build) and would contend with the assistant's VRAM anyway.
- Docling itself can optionally use a small VLM pipeline preset
  (e.g. Granite-Docling-258M); not enabled here — the default pipeline is
  faster and lighter on this host.

## Exposure and authentication

- **Private only.** No Traefik route, no published ports, no built-in auth.
  Other containers on `webgateway` (n8n, hermes, …) reach it at
  `http://docling-serve:5001`.
- The `/ui` playground and `/docs` are served but only reachable from inside
  the Docker network. Before adding a public route, put a Traefik
  authentication middleware in front (see the repository AGENTS.md).

## Usage

Convert a local file (multipart):

```bash
curl -X POST http://docling-serve:5001/v1/convert/file \
  -H 'accept: application/json' \
  -F 'files=@statement.pdf' \
  -F 'to_results=true'
```

Convert from a URL or base64 payload:

```bash
curl -X POST http://docling-serve:5001/v1/convert/source \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{"sources": [{"kind": "http", "url": "https://example.com/report.pdf"}]}'
```

From a host shell with no published port, use `docker exec docling-serve ...`
or run the curl from any container on `webgateway`. Full API reference:
`/docs` (OpenAPI at `/openapi.json`), capabilities at `/v1/capabilities`.

## Verified (2026-12-11)

End-to-end test with a generated two-page Greek statement (born-digital text +
bordered table, plus an image-only page forcing OCR):

- Markdown, table structure, Greek text and balances all recovered; OCR
  confidence 0.83 ("good"). First request 17.8 s including model load; warm
  container sits at ~1 GiB of the 4 GiB limit.
- Caveat: RapidOCR handles Latin-script raster text well, but rasterized
  **Greek** recovers only partially. Born-digital Greek PDFs are unaffected
  (text layer); for Greek scans, prefer the on-demand GPU vision presets
  (`ocr-xiaomi-0` via llama-swap) or a vision LLM.

## Operations

- **State**: none — conversions are in-memory/stateless; there is nothing to
  back up and no data directory.
- **Resources**: `mem_limit: 4g`, `OMP_NUM_THREADS=4`. Host has 15 GiB RAM and
  the assistant stacks keep ~11 GiB busy, so keep the limit; large batch jobs
  should stay sequential.
- **Models**: baked into the image (`DOCLING_SERVE_ARTIFACTS_PATH` can point
  elsewhere if weights ever need to live outside the image).
- **Upgrades**: bump `DOCLING_SERVE_TAG` in `.env`, then
  `docker compose up -d` (release tags, not `latest`).
- **Post-install**: nothing; the service is healthy as soon as `/health`
  answers.