# llama-router

[Español](README.md) · **English** · [Català](README.ca.md)

A Windows desktop interface for controlling **llama.cpp in router mode**: start
and stop the server, list the models with their capabilities, get notified when
new models appear, and tune each model's load parameters.

![Main window](screenshots/principal.png)

## What it does

- **Start / Stop / Restart** the router with one click. Stopping kills the whole
  process tree (Job Object), so nothing is left behind.
- **Model list** with quant, size, context, minimum and maximum VRAM, and whether
  the model supports vision. VRAM figures come from `GET /models` and are cached,
  so they are visible even while the router is stopped.
- **Live log** inside the app, read from the server's `--log-file`. The router
  starts **without a console window**; there is a checkbox in Settings if you
  want one anyway.
- **New model notifications**: compares the folder against what the router saw
  last time (across sessions) and keeps watching while it runs.
- **Vision wizard**: reads each `mmproj`'s `general.name` and pairs it with its
  model. Without it, llama.cpp ignores loose `mmproj` files.
- **Per-model parameters**: context, GPU layers, Flash Attention, KV cache,
  MoE/FFN layers on the CPU, slots, sampling… plus a free-form area for any
  `llama-server` option.
- **VU-meter gauges** for RAM, VRAM in use and GPU utilization, live, read
  through the Windows API (no dependencies).
- **Incremental VRAM measurement**: `llama.cpp` only measures models when given
  `--models-memory-margin`, and then it measures **all** of them. The app passes
  it only when some model has not been measured yet, so later starts are instant.

## Screenshots

| Per-model parameters | Vision checkbox |
|---|---|
| ![Parameters](screenshots/parametros.png) | ![Vision](screenshots/check-vision.png) |

## Requirements

- Windows 10/11.
- A **llama.cpp** build with `llama-server.exe` (router mode). Any backend works:
  CPU, CUDA, Vulkan, SYCL…
- Running the prebuilt `.exe` needs **no Python**. To build it: Python 3 with
  `tkinter` and `pyinstaller`.

## Getting started

1. Put the app folder **next to** `llama-server.exe`, with your models in
   `Models\`:

   ```
   llama.cpp\
   ├── llama-server.exe
   ├── Models\            <- your .gguf files (and mmproj)
   └── llama-router\
       ├── llama-router.exe
       └── _internal\
   ```

2. Double-click `llama-router.exe`.
3. **Start** → the server listens on `http://127.0.0.1:8080`.
4. Point your OpenAI client (or llama.cpp's own chat UI, the **Chat web** button)
   at that address.

All paths are relative, so moving the whole llama.cpp folder keeps it working.

## Configuration

Settings live in `llama-router.json`, next to the executable:

| Key | Purpose |
|---|---|
| `port` | Router port (default 8080) |
| `models_max` | Models loaded at once (1 is right for 16 GB of VRAM) |
| `auto_measure` | Measure VRAM only when there are new models |
| `show_terminal` | Also open a console window with the logs |
| `autorestart` | Restart automatically when new models are detected |
| `preset` | Path to the per-model `.ini` |
| `vram_cache` | Stored measurements (regenerated automatically) |

`models.ini` is the per-model preset the app writes. There is an
[example](models.ini.example) with the most useful keys. A missing key means
"llama.cpp default"; save the file as UTF-8 **without BOM**.

## Vision

`llama.cpp` only uses an `mmproj` when you declare it next to the model (in the
same folder or in the preset). If it sits loose in `Models\`, it is ignored and
the model runs text-only.

- The **Vision** wizard pairs them by reading the `mmproj`'s internal name.
- **Parameters** has a **Load vision** checkbox per model to turn it on or off;
  the app remembers the models where you turned it off.

## Building

```bat
build.bat
```

Needs `py -3.12` with `tkinter` and `pyinstaller`
(`py -3.12 -m pip install pyinstaller`). It produces the `llama-router\` folder
and copies it to the parent directory.

## Notes

- llama.cpp's router **only scans the folder at startup**, hence the new-model
  notification and the need to restart after adding one.
- The `.exe` is not code-signed: Windows SmartScreen may ask for confirmation the
  first time.
- Tested on an **Intel Arc A770** (SYCL backend) with llama.cpp build `b12816`,
  but it is GPU-agnostic: model selection is llama.cpp's job.
- llama.cpp's router mode should not be exposed to untrusted networks. The app
  listens on `127.0.0.1` by default.

## Using it from an agent (Harness / DSH)

The router speaks an OpenAI-compatible API on `http://127.0.0.1:8080/v1`. In
router mode the **model ids are the folder names**, with no path and no `.gguf`
(for example `Qwen3.5-9B-Q4_K_M`).

In Harness: **Settings → Models → Custom model API**:

| Field | Value |
|---|---|
| API | OpenAI Chat Completions |
| Base URL | `http://127.0.0.1:8080/v1` |
| Key | anything (llama.cpp ignores it) |
| Catalog | *Fetch available models* with the router already running |

For each model set `contextWindow` equal to the `ctx-size` in `models.ini`,
`maxTokens` 8192 (the rest stays free for the prompt) and `input: [text, image]`
on the ones that ship an `mmproj`.

Two warnings:

- **Not every model emits `tool_calls`.** Tested and working: Qwen3.5 (4B and 9B)
  and Gemma 4. **DeepSeek-Coder-V2-Lite does not**: its template has no tools, so
  it answers in prose and an agent cannot use it.
- The router **does not start itself**: if Harness gets no answer, check that the
  app is running with the router started.

## GPU or CPU: what you need to know

Two settings decide whether a model runs on the GPU or crawls on the CPU. If it
ever answers slowly and the CPU pegs at 100 %, this is why.

- **Always set `n-gpu-layers = 99`.** It forces every layer onto the GPU. Without
  it, when the pinned `ctx-size` does not fit in VRAM, `--fit` lowers the offload
  *silently* and the model starts computing on the CPU.
- **Do not use `cache-type-k/v = q8_0` on SYCL.** Flash attention is not supported
  there: `llama.cpp` logs `Flash Attention over K/V rows not supported, set to
  disabled`, and without FA the quantized KV cache is pushed to RAM. Symptom:
  2-3 GB of VRAM (weights only) and 8 GB of RAM, CPU pegged.
- **Pick a `ctx-size` that fits entirely.** Measured on a 16 GB Arc A770 with a 4B:

  | `ctx-size` | VRAM | Generation |
  |---|---|---|
  | 65 536 | 8.2 GB | 58 tok/s |
  | 262 144 | 15.1 GB | 58 tok/s, no headroom |

  65 536 is the sweet spot: at 262 144 the compute buffer alone takes 8.8 GB and
  nothing is left for the desktop.

Check it: the startup log must say `offloaded NN/NN layers to GPU` and the app's
VRAM gauge must climb well above 5 GB.

## Languages

The interface is available in **Spanish, English and Catalan**. Pick one in
**Settings → Language**; it applies when the application restarts.

Translations are plain, editable JSON files under `lang/`, next to the
executable:

```
lang/
  es.json   <- Spanish (the original text is the key)
  en.json
  ca.json
```

To add a language, copy `en.json`, rename it with the language code
(`fr.json`), translate the values and give it a `"__name__"`: the app picks it
up automatically. An untranslated key falls back to Spanish, so a partial
translation never breaks anything.

## License

[GPL-3.0](LICENSE). You may use, study, modify and redistribute the program; if
you distribute a modified version it must remain free software under the same
license.
