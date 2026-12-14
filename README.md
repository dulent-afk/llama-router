# llama-router

**Español** · [English](README.en.md) · [Català](README.ca.md)

Interfaz de escritorio para Windows que controla **llama.cpp en modo router**:
arranca y para el servidor, lista los modelos con sus capacidades, avisa cuando
aparecen modelos nuevos y permite ajustar los parámetros de carga de cada uno.

![Ventana principal](screenshots/principal.png)

## Qué hace

- **Arrancar / Parar / Reiniciar** el router con un clic. La parada mata todo el
  árbol de procesos (Job Object), sin dejar huérfanos.
- **Lista de modelos** con quant, tamaño, contexto, VRAM mínima y máxima, y si
  tienen visión. Los datos de VRAM se leen de `GET /models` y se guardan en caché,
  así que se ven incluso con el router parado.
- **Log en vivo** dentro de la app, leyendo el `--log-file` del servidor. El
  router arranca **sin ventana de consola**; si la quieres, hay una casilla en
  Ajustes para abrirla aparte.
- **Aviso de modelos nuevos**: compara la carpeta con lo que vio el router la
  última vez (entre sesiones) y sigue vigilando en caliente mientras corre.
- **Asistente de visión**: lee el `general.name` de cada `mmproj` y lo empareja
  con su modelo. Sin él, llama.cpp ignora los `mmproj` sueltos.
- **Parámetros por modelo**: editor de contexto, capas en GPU, Flash Attention,
  KV cache, capas MoE/FFN en CPU, slots, sampling… más una zona libre para
  cualquier opción de `llama-server`.
- **Medidores tipo vúmetro** de RAM, VRAM en uso y utilización de GPU, en vivo,
  leídos con la API de Windows (sin dependencias).
- **Medición incremental de VRAM**: `llama.cpp` solo mide los modelos si se le
  pasa `--models-memory-margin`, y entonces los mide **todos**. La app solo lo
  pasa cuando hay algún modelo sin medir, así que los arranques siguientes son
  instantáneos.

## Capturas

| Parámetros por modelo | Casilla de visión |
|---|---|
| ![Parámetros](screenshots/parametros.png) | ![Visión](screenshots/check-vision.png) |

Medidores de RAM, VRAM y GPU:

![Medidores](screenshots/medidores.png)

## Requisitos

- Windows 10/11.
- Una distribución de **llama.cpp** con `llama-server.exe` (modo router).
  Funciona con cualquier backend: CPU, CUDA, Vulkan, SYCL…
- Para ejecutar el `.exe` ya compilado **no hace falta Python**.
  Para compilarlo: Python 3 con `tkinter` y `pyinstaller`.

## Puesta en marcha

1. Coloca la carpeta de la app **junto a** `llama-server.exe`, con los modelos en
   `Models\`:

   ```
   llama.cpp\
   ├── llama-server.exe
   ├── Models\            <- tus .gguf (y los mmproj)
   └── llama-router\
       ├── llama-router.exe
       └── _internal\
   ```

2. Doble clic en `llama-router.exe`.
3. **Iniciar** → el servidor queda en `http://127.0.0.1:8080`.
4. Apunta tu cliente OpenAI (o el chat web del propio llama.cpp, botón
   **Chat web**) a esa dirección.

Todas las rutas son relativas: si mueves la carpeta de llama.cpp entera, sigue
funcionando.

## Configuración

Los ajustes se guardan en `llama-router.json`, junto al ejecutable:

| Clave | Para qué |
|---|---|
| `port` | Puerto del router (por defecto 8080) |
| `models_max` | Modelos cargados a la vez (1 con 16 GB de VRAM) |
| `auto_measure` | Medir la VRAM solo si hay modelos nuevos |
| `show_terminal` | Abrir además una ventana de consola con los logs |
| `autorestart` | Reiniciar solo al detectar modelos nuevos |
| `preset` | Ruta al `.ini` de parámetros por modelo |
| `vram_cache` | Medidas guardadas (se regeneran solas) |

`models.ini` es el preset por modelo que escribe la app. Hay un
[ejemplo](models.ini.example) con las claves más útiles. Una clave ausente
significa "valor por defecto de llama.cpp"; guarda el fichero en UTF-8 **sin BOM**.

## Visión

`llama.cpp` solo usa un `mmproj` si se lo declaras junto al modelo (en su misma
carpeta o en el preset). Si está suelto en `Models\`, se ignora y el modelo queda
en solo texto.

- El asistente **Visión** los empareja leyendo el nombre interno del `mmproj`.
- En **Parámetros** hay una casilla **Cargar visión** por modelo para activarla o
  desactivarla; la app recuerda los modelos donde la apagaste.

## Compilar

```bat
build.bat
```

Requiere `py -3.12` con `tkinter` y `pyinstaller`
(`py -3.12 -m pip install pyinstaller`). Genera la carpeta `llama-router\` y la
copia al directorio padre.

## Notas

- El router de llama.cpp **solo escanea la carpeta al arrancar**, de ahí el aviso
  de modelos nuevos y la necesidad de reiniciar tras añadir uno.
- El `.exe` no está firmado: la primera vez Windows SmartScreen puede pedir
  confirmación.
- Probado con una **Intel Arc A770** (backend SYCL) y llama.cpp build `b12816`,
  pero no depende de la GPU: el selector de modelos lo pone llama.cpp.
- El modo router de llama.cpp no debe exponerse a redes no confiables. La app
  escucha en `127.0.0.1` por defecto.

## Usarlo desde un agente (Harness / DSH)

El router habla una API compatible con OpenAI en `http://127.0.0.1:8080/v1`. En
modo router los **ids de modelo son los nombres de la carpeta**, sin ruta ni
`.gguf` (por ejemplo `Qwen3.5-9B-Q4_K_M`).

En Harness: **Ajustes → Modelos → API de modelo personalizada**:

| Campo | Valor |
|---|---|
| API | OpenAI Chat Completions |
| URL base | `http://127.0.0.1:8080/v1` |
| Clave | cualquiera (llama.cpp la ignora) |
| Catálogo | *Fetch available models* con el router ya arrancado |

Por cada modelo declara `contextWindow` igual al `ctx-size` de `models.ini`,
`maxTokens` 8192 (el resto queda para el prompt) y `input: [text, image]` en los
que lleven `mmproj`.

Dos avisos:

- **No todos los modelos emiten `tool_calls`.** Probados y funcionando: Qwen3.5
  (4B y 9B) y Gemma 4. **DeepSeek-Coder-V2-Lite no**: su plantilla no tiene
  herramientas, así que responde en prosa y un agente no puede usarlo.
- El router **no arranca solo**: si Harness no recibe respuesta, comprueba que la
  app está en marcha con el router iniciado.

## GPU o CPU: lo que hay que saber

Estos dos ajustes deciden si un modelo corre en la GPU o se arrastra en la CPU.
Si alguna vez responde lento y la CPU se pone al 100 %, es esto.

- **`n-gpu-layers = 99` siempre.** Fuerza todas las capas a la GPU. Sin él, si el
  `ctx-size` fijado no cabe en la VRAM, `--fit` reduce el offload *en silencio* y
  el modelo empieza a calcular en CPU.
- **Nada de `cache-type-k/v = q8_0` en SYCL.** El flash-attention no está
  soportado ahí: `llama.cpp` avisa con `Flash Attention over K/V rows not
  supported, set to disabled`, y sin FA el KV cache cuantizado se va a la RAM.
  Síntoma: 2-3 GB de VRAM (solo los pesos) y 8 GB de RAM, con la CPU al 100 %.
- **`ctx-size` que quepa entero.** Medido en una Arc A770 de 16 GB con un 4B:

  | `ctx-size` | VRAM | Generación |
  |---|---|---|
  | 65 536 | 8,2 GB | 58 tok/s |
  | 262 144 | 15,1 GB | 58 tok/s, sin margen |

  65 536 es el punto dulce: a 262 144 el búfer de cómputo solo ocupa 8,8 GB y no
  queda margen ni para el escritorio.

Comprobación: en el log de arranque debe decir `offloaded NN/NN layers to GPU` y
el medidor de VRAM de la app tiene que subir muy por encima de 5 GB.

## Idiomas

La interfaz está disponible en **español, inglés y catalán**. El idioma se cambia
en **Ajustes → Idioma** y se aplica al reiniciar la aplicación.

Las traducciones son ficheros JSON editables en `lang/`, junto al ejecutable:

```
lang/
  es.json   <- español (el texto original es la clave)
  en.json
  ca.json
```

Para añadir un idioma, copia `en.json`, renómbralo con su código (`fr.json`),
traduce los valores y ponle un `"__name__"`: la app lo detecta sola. Una clave
sin traducir se queda en español, así que una traducción a medias nunca rompe
nada.

## Licencia

[GPL-3.0](LICENSE). Puedes usar, estudiar, modificar y redistribuir el programa;
si distribuyes una versión modificada, tiene que seguir siendo software libre
bajo la misma licencia.
