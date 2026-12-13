# llama-router

[Español](README.md) · [English](README.en.md) · **Català**

Interfície d'escriptori per a Windows que controla **llama.cpp en mode router**:
arrenca i atura el servidor, llista els models amb les seves capacitats, avisa
quan apareixen models nous i permet ajustar els paràmetres de càrrega de
cadascun.

![Finestra principal](screenshots/principal.png)

## Què fa

- **Arrencar / Aturar / Reiniciar** el router amb un clic. L'aturada mata tot
  l'arbre de processos (Job Object), sense deixar orfes.
- **Llista de models** amb el quant, la mida, el context, la VRAM mínima i màxima
  i si tenen visió. Les dades de VRAM es llegeixen de `GET /models` i es guarden
  en memòria cau, així que es veuen fins i tot amb el router aturat.
- **Registre en directe** dins de l'aplicació, llegint el `--log-file` del
  servidor. El router arrenca **sense finestra de consola**; si la vols, hi ha
  una casella a Configuració per obrir-la a part.
- **Avís de models nous**: compara la carpeta amb el que va veure el router
  l'última vegada (entre sessions) i continua vigilant mentre funciona.
- **Assistent de visió**: llegeix el `general.name` de cada `mmproj` i
  l'emparella amb el seu model. Sense això, llama.cpp ignora els `mmproj` solts.
- **Paràmetres per model**: editor de context, capes a la GPU, Flash Attention,
  memòria cau KV, capes MoE/FFN a la CPU, slots, mostreig… i una àrea lliure per
  a qualsevol opció de `llama-server`.
- **Mesuradors tipus vu** de RAM, VRAM en ús i utilització de la GPU, en directe,
  llegits amb l'API de Windows (sense dependències).
- **Mesura incremental de VRAM**: `llama.cpp` només mesura els models si se li
  passa `--models-memory-margin`, i llavors els mesura **tots**. L'aplicació
  només el passa quan hi ha algun model sense mesurar, així que els arrencaments
  següents són instantanis.

## Captures

| Paràmetres per model | Casella de visió |
|---|---|
| ![Paràmetres](screenshots/parametros.png) | ![Visió](screenshots/check-vision.png) |

La interfície en català:

![Interfície en català](screenshots/catala.png)

## Requisits

- Windows 10/11.
- Una distribució de **llama.cpp** amb `llama-server.exe` (mode router).
  Funciona amb qualsevol backend: CPU, CUDA, Vulkan, SYCL…
- Per executar el `.exe` ja compilat **no cal Python**. Per compilar-lo: Python 3
  amb `tkinter` i `pyinstaller`.

## Posada en marxa

1. Col·loca la carpeta de l'aplicació **al costat** de `llama-server.exe`, amb els
   models a `Models\`:

   ```
   llama.cpp\
   ├── llama-server.exe
   ├── Models\            <- els teus .gguf (i els mmproj)
   └── llama-router\
       ├── llama-router.exe
       └── _internal\
   ```

2. Doble clic a `llama-router.exe`.
3. **Arrencar** → el servidor queda a `http://127.0.0.1:8080`.
4. Apunta-hi el teu client OpenAI (o el xat web del mateix llama.cpp, botó
   **Xat web**) a aquesta adreça.

Tots els camins són relatius: si mous la carpeta de llama.cpp sencera, continua
funcionant.

## Configuració

Els ajustos es guarden a `llama-router.json`, al costat de l'executable:

| Clau | Per a què |
|---|---|
| `port` | Port del router (per defecte 8080) |
| `models_max` | Models carregats alhora (1 amb 16 GB de VRAM) |
| `auto_measure` | Mesurar la VRAM només si hi ha models nous |
| `show_terminal` | Obrir a més una finestra de consola amb els registres |
| `autorestart` | Reiniciar sol en detectar models nous |
| `preset` | Camí al `.ini` de paràmetres per model |
| `vram_cache` | Mesures guardades (es regeneren soles) |

`models.ini` és el preset per model que escriu l'aplicació. Hi ha un
[exemple](models.ini.example) amb les claus més útils. Una clau absent significa
"valor per defecte de llama.cpp"; desa el fitxer en UTF-8 **sense BOM**.

## Visió

`llama.cpp` només fa servir un `mmproj` si el declares al costat del model (a la
seva mateixa carpeta o al preset). Si està solt a `Models\`, s'ignora i el model
queda en només text.

- L'assistent **Visió** els emparella llegint el nom intern del `mmproj`.
- A **Paràmetres** hi ha una casella **Carregar visió** per model per activar-la
  o desactivar-la; l'aplicació recorda els models on l'has apagada.

## Compilar

```bat
build.bat
```

Cal `py -3.12` amb `tkinter` i `pyinstaller`
(`py -3.12 -m pip install pyinstaller`). Genera la carpeta `llama-router\` i la
copia al directori pare.

## Notes

- El router de llama.cpp **només escaneja la carpeta en arrencar**, d'aquí l'avís
  de models nous i la necessitat de reiniciar després d'afegir-ne un.
- El `.exe` no està signat: el primer cop Windows SmartScreen pot demanar
  confirmació.
- Provat amb una **Intel Arc A770** (backend SYCL) i llama.cpp build `b12816`,
  però no depèn de la GPU: el selector de models el posa llama.cpp.
- El mode router de llama.cpp no s'ha d'exposar a xarxes no fiables. L'aplicació
  escolta a `127.0.0.1` per defecte.

## Idiomes

La interfície està disponible en **espanyol, anglès i català**. L'idioma es canvia
a **Configuració → Idioma** i s'aplica en reiniciar l'aplicació.

Les traduccions són fitxers JSON editables a `lang/`, al costat de l'executable:

```
lang/
  es.json   <- espanyol (el text original és la clau)
  en.json
  ca.json
```

Per afegir un idioma, copia `en.json`, canvia'n el nom pel codi (`fr.json`),
tradueix els valors i posa-hi un `"__name__"`: l'aplicació el detecta sola. Una
clau sense traduir es queda en espanyol, així que una traducció a mitges no
trenca mai res.

## Llicència

[GPL-3.0](LICENSE). Pots usar, estudiar, modificar i redistribuir el programa; si
distribueixes una versió modificada, ha de continuar essent programari lliure
sota la mateixa llicència.
