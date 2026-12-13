# -*- coding: utf-8 -*-
"""llama.cpp Router - Control

GUI de escritorio para arrancar, parar y reiniciar llama-server en modo router,
listar modelos y sus capacidades, y avisar de modelos nuevos.

Sin dependencias externas: solo la biblioteca estandar de Python (tkinter).

Copyright (C) 2026 Juanjo

Este programa es software libre: puedes redistribuirlo y/o modificarlo bajo los
terminos de la Licencia Publica General de GNU, version 3 o posterior, tal como
la publica la Free Software Foundation.

Se distribuye con la esperanza de que sea util, pero SIN NINGUNA GARANTIA.
Consulta el fichero LICENSE para los detalles.
"""

import ctypes
import difflib
import json
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_TITLE = "llama.cpp Router - Control"
APP_VERSION = "1.2.0"

# ------------------------------------------------------------------ paleta
BG       = "#1e1e22"
PANEL    = "#26262c"
PANEL2   = "#212127"
HEADER   = "#2d2d35"
BORDER   = "#3a3a44"
TEXT     = "#e8e8ee"
MUTED    = "#9aa0ad"
DIM      = "#6e7480"
ACCENT   = "#2f81f7"
GREEN    = "#2ea043"
GREEN_D  = "#238636"
RED      = "#da3633"
AMBER    = "#d29922"
AMBER_BG = "#3a2f10"
CONSOLE  = "#0c0c0e"
SEL      = "#2c3a5e"

FONT       = ("Segoe UI", 10)
FONT_SM    = ("Segoe UI", 9)
FONT_B     = ("Segoe UI Semibold", 10)
FONT_H     = ("Segoe UI Semibold", 13)
FONT_H1    = ("Segoe UI Semibold", 15)
FONT_MONO  = ("Consolas", 9)


# ------------------------------------------------------------------ rutas
def app_dir():
    """Carpeta de la app: la del .exe si esta empaquetada, si no la del .py."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def find_llama_dir(preferred=""):
    """Localiza la carpeta que contiene llama-server.exe."""
    cands = []
    if preferred:
        cands.append(preferred)
    base = app_dir()
    cands += [base, os.path.dirname(base), os.path.dirname(os.path.dirname(base))]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "llama-server.exe")):
            return os.path.abspath(c)
    return os.path.abspath(base)


CONFIG_PATH = os.path.join(app_dir(), "llama-router.json")

# ------------------------------------------------------------------ idiomas
# Las traducciones viven en lang/<codigo>.json, junto al ejecutable.
# La clave es el texto en espanol: si un idioma no traduce una cadena, se queda
# en espanol en vez de mostrar una clave rara.
LANG_DIR = os.path.join(app_dir(), "lang")
_TRANSLATIONS = {}
LANGUAGE = "es"


def available_languages():
    """[(codigo, nombre)] leidos de lang/*.json."""
    out = []
    if os.path.isdir(LANG_DIR):
        for fn in sorted(os.listdir(LANG_DIR)):
            if not fn.lower().endswith(".json"):
                continue
            code = os.path.splitext(fn)[0]
            name = code
            try:
                with open(os.path.join(LANG_DIR, fn), "r", encoding="utf-8-sig") as f:
                    name = (json.load(f) or {}).get("__name__", code)
            except (OSError, ValueError):
                pass
            out.append((code, name))
    if not out:
        out = [("es", "Español")]
    return out


def set_language(code):
    global _TRANSLATIONS, LANGUAGE
    LANGUAGE = (code or "es").strip() or "es"
    data = {}
    for c in ("es", LANGUAGE):
        path = os.path.join(LANG_DIR, c + ".json")
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                d = json.load(f)
            if isinstance(d, dict):
                data.update(d)
        except (OSError, ValueError):
            pass
    _TRANSLATIONS = data


def T(text, **kw):
    """Traduce un texto (la clave es el propio texto en espanol)."""
    s = _TRANSLATIONS.get(text)
    if s is None:
        s = text
    if kw:
        try:
            s = s.format(**kw)
        except (KeyError, IndexError, ValueError):
            pass
    return s


def relaunch_app():
    """Vuelve a lanzar la aplicacion (para aplicar un cambio de idioma)."""
    try:
        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable])
        else:
            subprocess.Popen([sys.executable, os.path.abspath(__file__)])
    except OSError:
        pass

DEFAULT_CONFIG = {
    "llama_dir": "",
    "models_dir": "",
    "preset": "",
    "host": "127.0.0.1",
    "port": 8080,
    "models_max": 1,
    "memory_margin": 1024,
    "autorestart": False,
    "show_terminal": False,
    "language": "",
    "auto_measure": True,
    "vision_off": [],
    "vram_cache": {},
    "known_models": {},
    "geometry": "1180x820",
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        # utf-8-sig: tolera el BOM que mete el Bloc de notas o PowerShell.
        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            cfg.update(json.load(f) or {})
    except (OSError, ValueError):
        pass
    cfg["known_models"] = cfg.get("known_models") or {}
    return cfg


def save_config(cfg):
    try:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)
    except OSError:
        pass


# ------------------------------------------------------------------ GGUF
_U8, _I8, _U16, _I16, _U32, _I32, _F32, _BOOL = 0, 1, 2, 3, 4, 5, 6, 7
_STR, _ARR, _U64, _I64, _F64 = 8, 9, 10, 11, 12
_FIXED = {_U8: 1, _I8: 1, _U16: 2, _I16: 2, _U32: 4, _I32: 4, _F32: 4,
          _BOOL: 1, _U64: 8, _I64: 8, _F64: 8}

_gguf_cache = {}


def gguf_meta(path):
    """Lee solo los metadatos que nos interesan de la cabecera GGUF.

    Devuelve {'arch': str, 'ctx': int, 'name': str} con lo que encuentre.
    Se detiene en cuanto tiene lo necesario para no recorrer el vocabulario.
    """
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_size, st.st_mtime)
    if key in _gguf_cache:
        return _gguf_cache[key]

    out = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                _gguf_cache[key] = out
                return out
            ver = struct.unpack("<I", f.read(4))[0]
            if ver >= 2:
                f.read(8)          # tensor_count
                kv_count = struct.unpack("<Q", f.read(8))[0]
            else:
                f.read(4)
                kv_count = struct.unpack("<I", f.read(4))[0]

            def rstr():
                n = struct.unpack("<Q", f.read(8))[0]
                if n > 1_000_000:
                    raise ValueError("string too long")
                return f.read(n).decode("utf-8", "replace")

            end = min(kv_count, 300)
            for _ in range(end):
                k = rstr()
                vt = struct.unpack("<I", f.read(4))[0]
                if vt == _STR:
                    v = rstr()
                    if k == "general.architecture":
                        out["arch"] = v
                    elif k == "general.name":
                        out["name"] = v
                    elif k == "general.basename":
                        out["basename"] = v
                    elif k == "general.type":
                        out["gtype"] = v
                    elif k.endswith(".context_length"):
                        try:
                            out["ctx"] = int(v)
                        except (TypeError, ValueError):
                            pass
                elif vt in _FIXED:
                    raw = f.read(_FIXED[vt])
                    if k.endswith(".context_length"):
                        fmt = {_U32: "<I", _I32: "<i", _U64: "<Q", _I64: "<q"}.get(vt)
                        if fmt:
                            out["ctx"] = struct.unpack(fmt, raw)[0]
                elif vt == _ARR:
                    et = struct.unpack("<I", f.read(4))[0]
                    cnt = struct.unpack("<Q", f.read(8))[0]
                    if cnt > 2_000_000:
                        break
                    if et in _FIXED:
                        f.seek(_FIXED[et] * cnt, os.SEEK_CUR)
                    elif et == _STR:
                        for _i in range(cnt):
                            n = struct.unpack("<Q", f.read(8))[0]
                            f.seek(n, os.SEEK_CUR)
                    else:
                        break
                else:
                    break
                if "arch" in out and "ctx" in out:
                    break
    except (OSError, struct.error, ValueError):
        pass
    _gguf_cache[key] = out
    return out


# ------------------------------------------------------------------ modelos
def router_model_id(rel_path):
    """Id que usara el router: nombre del fichero, o de la carpeta padre si anida."""
    parts = rel_path.replace("/", os.sep).split(os.sep)
    if len(parts) == 1:
        return os.path.splitext(parts[0])[0]
    return parts[0]


def parse_preset(path):
    """Devuelve {seccion: {clave: valor}} de un models.ini."""
    out = {}
    if not path or not os.path.isfile(path):
        return out
    cur = None
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line[0] in ";#":
                    continue
                m = re.match(r"^\[(.+?)\]$", line)
                if m:
                    cur = m.group(1).strip()
                    out.setdefault(cur, {})
                    continue
                if cur and "=" in line:
                    k, v = line.split("=", 1)
                    out[cur][k.strip().lower()] = v.strip()
    except OSError:
        pass
    return out


def scan_folder(models_dir):
    """Escanea la carpeta y agrupa como lo hace el router."""
    groups = {}
    mmproj_root = []
    if not models_dir or not os.path.isdir(models_dir):
        return groups, mmproj_root
    for root, _dirs, files in os.walk(models_dir):
        for fn in files:
            if not fn.lower().endswith(".gguf"):
                continue
            full = os.path.join(root, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = os.path.relpath(full, models_dir)
            is_mm = "mmproj" in fn.lower()
            if is_mm and os.sep not in rel:
                mmproj_root.append(fn)
                continue
            mid = router_model_id(rel)
            g = groups.setdefault(mid, {"id": mid, "files": [], "mmproj": None,
                                        "size": 0, "mtime": 0.0, "path": None})
            if is_mm:
                g["mmproj"] = full
            else:
                if not g["path"]:
                    g["path"] = full
                g["size"] += st.st_size
            g["mtime"] = max(g["mtime"], st.st_mtime)
    return groups, mmproj_root


def human_gb(n):
    if not n:
        return "-"
    return f"{n / (1024 ** 3):.2f}".replace(".", ",") + " GB"


def human_mib(n):
    if n is None:
        return "-"
    return f"{n / (1024 ** 2):,.0f}".replace(",", ".")


def quant_from_name(name):
    m = re.search(r"(UD-)?(IQ\d+_[A-Z0-9_]+|Q\d+_K_[A-Z]+|Q\d+_K|Q\d+_\d|Q\d+|BF16|F16|F32)",
                  name, re.IGNORECASE)
    return m.group(0).upper() if m else "-"


_QUANT_RE = re.compile(
    r"(ud-)?(iq\d+_[a-z0-9_]+|q\d+_k_[a-z]+|q\d+_k|q\d+_\d|q\d+|bf16|f16|f32|fp16)", re.I)


def clean_key(text):
    """Normaliza un nombre de modelo quitando cuantizacion y separadores.

    'Qwen3.5-4B-Q4_K_M' -> 'qwen3.54b'
    'Qwen_Qwen3.5 4B'   -> 'qwenqwen3.54b'
    """
    if not text:
        return ""
    s = _QUANT_RE.sub("", str(text).lower())
    return re.sub(r"[^a-z0-9.]", "", s)


# ------------------------------------------------------------------ job object
class JobGuard:
    """Mantiene el router y sus procesos hijos dentro de un Job Object de Windows.

    Asi, al cerrar el job muere todo el arbol de procesos de golpe, sin depender
    de taskkill (que puede estar restringido por politicas del sistema).
    """

    def __init__(self):
        self.ok = False
        self.handle = None
        self.k32 = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes  # noqa: F401

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", ctypes.c_uint32),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", ctypes.c_uint32),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", ctypes.c_uint32),
                            ("SchedulingClass", ctypes.c_uint32)]

            class IO(ctypes.Structure):
                _fields_ = [("ReadOperationCount", ctypes.c_uint64),
                            ("WriteOperationCount", ctypes.c_uint64),
                            ("OtherOperationCount", ctypes.c_uint64),
                            ("ReadTransferCount", ctypes.c_uint64),
                            ("WriteTransferCount", ctypes.c_uint64),
                            ("OtherTransferCount", ctypes.c_uint64)]

            class EXT(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BASIC),
                            ("IoInfo", IO),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            h = k32.CreateJobObjectW(None, None)
            if not h:
                return
            info = EXT()
            info.BasicLimitInformation.LimitFlags = 0x2000   # KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k32.CloseHandle(h)
                return
            self.handle = h
            self.k32 = k32
            self.ok = True
        except Exception:
            self.ok = False

    def assign(self, proc):
        if not self.ok:
            return False
        try:
            return bool(self.k32.AssignProcessToJobObject(self.handle, int(proc._handle)))
        except Exception:
            return False

    def kill(self):
        if self.ok and self.handle:
            try:
                self.k32.TerminateJobObject(self.handle, 1)
            except Exception:
                pass

    def close(self):
        if self.handle:
            try:
                self.k32.CloseHandle(self.handle)
            except Exception:
                pass
        self.handle = None
        self.ok = False


# ------------------------------------------------------------------ medidores
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]


class _DXGI_MEM_INFO(ctypes.Structure):
    _fields_ = [("Budget", ctypes.c_uint64), ("CurrentUsage", ctypes.c_uint64),
                ("AvailableForReservation", ctypes.c_uint64),
                ("CurrentReservation", ctypes.c_uint64)]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [("Description", ctypes.c_wchar * 128),
                ("VendorId", ctypes.c_uint), ("DeviceId", ctypes.c_uint),
                ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID), ("Flags", ctypes.c_uint)]


class _PDH_VALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_uint32), ("value", ctypes.c_int64)]


class _PDH_VALUE_D(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_uint32), ("value", ctypes.c_double)]


class _PDH_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PDH_VALUE)]


class _PDH_ITEM_D(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PDH_VALUE_D)]


class SystemMeters:
    """RAM, VRAM en uso y utilizacion de GPU solo con ctypes (Windows)."""

    PDH_FMT_LARGE = 0x00000400
    PDH_FMT_DOUBLE = 0x00000200
    PDH_FMT_NOCAP100 = 0x00008000

    def __init__(self):
        self.ok = False
        self.vram_total_mib = None
        self._gpu_name = ""
        self._pdh = None
        self._mem = None
        self._eng = None
        self.ram_total_gb = None
        self.ram_avail_gb = None
        if os.name != "nt":
            return
        try:
            self._init_dxgi()
        except Exception:
            pass
        try:
            self._init_pdh()
        except Exception:
            self._pdh = None
        self.ok = (self.vram_total_mib or 0) > 0 or self.ram_total_gb
        if self.ok:
            self.read()          # primera muestra (deja listo el rate de GPU)

    # -------------------------------------------------- VRAM total (DXGI)
    def _init_dxgi(self):
        import ctypes as C
        dxgi = C.WinDLL("dxgi")
        factory = C.c_void_p()
        iid = _GUID()
        C.windll.ole32.CLSIDFromString(C.c_wchar_p(
            "{770aae78-f26f-4dba-a829-253c83d1b387}"), C.byref(iid))
        if dxgi.CreateDXGIFactory1(C.byref(iid), C.byref(factory)) != 0:
            return
        adapter = C.c_void_p()

        def call(ptr, index, restype, argtypes, *args):
            vtbl = C.cast(ptr, C.POINTER(C.POINTER(C.c_void_p)))[0]
            fn = C.WINFUNCTYPE(restype, C.c_void_p, *argtypes)(vtbl[index])
            return fn(ptr, *args)

        if call(factory, 12, C.c_long, [C.c_uint32, C.POINTER(C.c_void_p)],
                0, C.byref(adapter)) != 0:
            return
        desc = _DXGI_ADAPTER_DESC1()
        call(adapter, 10, C.c_long, [C.POINTER(_DXGI_ADAPTER_DESC1)], C.byref(desc))
        self._gpu_name = desc.Description or ""
        if desc.DedicatedVideoMemory:
            self.vram_total_mib = desc.DedicatedVideoMemory / 1048576
        self._dxgi = dxgi

    # -------------------------------------------------- uso (PDH)
    def _init_pdh(self):
        import ctypes as C
        pdh = C.WinDLL("pdh")
        self._pdh = pdh
        self._mem = C.c_void_p()
        self._eng = C.c_void_p()
        q = C.c_void_p()
        if pdh.PdhOpenQueryW(None, 0, C.byref(q)) != 0:
            raise OSError("PdhOpenQuery")
        self._query = q
        if pdh.PdhAddEnglishCounterW(q, r"\GPU Adapter Memory(*)\Dedicated Usage",
                                     0, C.byref(self._mem)) != 0:
            self._mem = None
        if pdh.PdhAddEnglishCounterW(q, r"\GPU Engine(*)\Utilization Percentage",
                                     0, C.byref(self._eng)) != 0:
            self._eng = None

    def _array(self, handle, item_struct, fmt):
        import ctypes as C
        size = C.c_uint32(0)
        count = C.c_uint32(0)
        if not handle:
            return []
        self._pdh.PdhGetFormattedCounterArrayW(handle, fmt, C.byref(size),
                                               C.byref(count), None)
        if size.value == 0:
            return []
        buf = C.create_string_buffer(size.value)
        p = C.cast(buf, C.POINTER(item_struct))
        if self._pdh.PdhGetFormattedCounterArrayW(handle, fmt, C.byref(size),
                                                  C.byref(count), p) != 0:
            return []
        return [p[i].FmtValue.value for i in range(count.value)]

    def _ram(self):
        import ctypes as C

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", C.c_uint32), ("dwMemoryLoad", C.c_uint32),
                        ("ullTotalPhys", C.c_uint64), ("ullAvailPhys", C.c_uint64),
                        ("ullTotalPageFile", C.c_uint64),
                        ("ullAvailPageFile", C.c_uint64),
                        ("ullTotalVirtual", C.c_uint64),
                        ("ullAvailVirtual", C.c_uint64),
                        ("ullAvailExtendedVirtual", C.c_uint64)]

        m = MS()
        m.dwLength = C.sizeof(MS)
        if C.windll.kernel32.GlobalMemoryStatusEx(C.byref(m)):
            self.ram_total_gb = m.ullTotalPhys / 1073741824
            self.ram_avail_gb = m.ullAvailPhys / 1073741824

    def read(self):
        """Devuelve {'vram': (usado_mib, total_mib), 'gpu': pct, 'ram': (usado, total)}."""
        self._ram()
        out = {"gpu_name": self._gpu_name}
        if self._pdh is not None and self._query is not None:
            try:
                self._pdh.PdhCollectQueryData(self._query)
                vals = self._array(self._mem, _PDH_ITEM_W,
                                   self.PDH_FMT_LARGE | self.PDH_FMT_NOCAP100)
                usado = max(vals, default=0) / 1048576
                out["vram"] = (usado, self.vram_total_mib)
                eng = self._array(self._eng, _PDH_ITEM_D,
                                  self.PDH_FMT_DOUBLE | self.PDH_FMT_NOCAP100)
                out["gpu"] = sum(v for v in eng if isinstance(v, float))
            except Exception:
                pass
        if "vram" not in out and self.vram_total_mib:
            out["vram"] = (None, self.vram_total_mib)
        if self.ram_total_gb:
            out["ram"] = ((self.ram_total_gb - (self.ram_avail_gb or 0)),
                          self.ram_total_gb)
        return out


class MeterRow:
    """Barra de segmentos tipo vumetro."""

    SEG = 20

    def __init__(self, parent, label, width=168, height=16):
        self.frame = tk.Frame(parent, bg=PANEL)
        tk.Label(self.frame, text=label, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self.cv = tk.Canvas(self.frame, width=width, height=height, bg=PANEL,
                            highlightthickness=0)
        self.cv.pack(side="left", padx=(8, 8))
        self.txt = tk.Label(self.frame, text="—", bg=PANEL, fg=TEXT,
                            font=("Segoe UI", 9))
        self.txt.pack(side="left")
        self._w = width
        self._h = height
        self._draw(0)

    def _seg_color(self, i):
        frac = i / (self.SEG - 1)
        if frac >= 0.85:
            return RED
        if frac >= 0.65:
            return AMBER
        return GREEN

    def _draw(self, pct):
        c = self.cv
        c.delete("all")
        gap = 2
        seg_w = (self._w - gap * (self.SEG - 1)) / self.SEG
        lit = int(round(max(0, min(100, pct)) / 100 * self.SEG))
        for i in range(self.SEG):
            x = i * (seg_w + gap)
            col = self._seg_color(i) if i < lit else "#2a2a32"
            c.create_rectangle(x, 2, x + seg_w, self._h - 2, fill=col, outline="")

    def set(self, pct, texto):
        self._draw(pct)
        self.txt.configure(text=texto)


# ------------------------------------------------------------------ app
class RouterApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        lang = self.cfg.get("language") or ""
        if not lang:
            try:
                import locale
                lang = (locale.getdefaultlocale()[0] or "es")[:2]
            except Exception:
                lang = "es"
        set_language(lang)
        self.llama_dir = find_llama_dir(self.cfg.get("llama_dir", ""))
        self.models_dir = self.cfg.get("models_dir") or os.path.join(self.llama_dir, "Models")
        self.cfg["llama_dir"] = self.llama_dir
        self.cfg["models_dir"] = self.models_dir
        self._ensure_preset()

        self.proc = None
        self.state = "PARADO"          # PARADO / ARRANCANDO / ACTIVO
        self.external = False
        self.log_fh = None
        self.log_path = os.path.join(self.llama_dir, "logs", "router.log")
        self.log_pos = 0
        self.router_models = {}        # id -> dict del endpoint /models
        self.scan_groups = {}
        self.scan_mmproj_orphans = []
        self.pending_added, self.pending_removed, self.pending_changed = [], [], []
        self.banner_origin = ""
        self.q = queue.Queue()
        self._alive = True
        self._after_id = None
        self._measure_pending = False
        self._fast_boot = False
        self.meters = SystemMeters()
        self._autorestart_armed = False
        self.job = None
        self.stopping = False

        self.title(f"{APP_TITLE}  v{APP_VERSION}")
        self.geometry(self.cfg.get("geometry", "1180x820"))
        self.minsize(980, 640)
        self.configure(bg=BG)
        self._init_style()
        self._build_ui()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._drain_queue)
        threading.Thread(target=self._poller, daemon=True).start()
        self._refresh_baseline_banner()
        self._update_banner_ui()
        self._set_state("PARADO")

    # -------------------------------------------------------------- estilo
    def _init_style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                     foreground=TEXT, rowheight=28, borderwidth=0, font=FONT)
        st.configure("Treeview.Heading", background=HEADER, foreground=DIM,
                     font=("Segoe UI", 8, "bold"), borderwidth=0, relief="flat")
        st.map("Treeview.Heading", background=[("active", HEADER)])
        st.map("Treeview", background=[("selected", SEL)],
               foreground=[("selected", TEXT)])
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Vertical.TScrollbar", background=PANEL, troughcolor=PANEL2,
                     bordercolor=PANEL2, arrowcolor=MUTED)
        # desplegables en oscuro (si no, el tema los pinta blancos)
        st.configure("TCombobox", fieldbackground=PANEL, background=PANEL,
                     foreground=TEXT, arrowcolor=MUTED, bordercolor=BORDER,
                     lightcolor=PANEL, darkcolor=PANEL, selectbackground=SEL,
                     selectforeground=TEXT, padding=4)
        st.map("TCombobox",
               fieldbackground=[("readonly", PANEL), ("disabled", PANEL2)],
               foreground=[("readonly", TEXT)],
               background=[("active", PANEL2)],
               arrowcolor=[("active", ACCENT)],
               bordercolor=[("focus", ACCENT)])
        for opt, col in (("background", PANEL), ("foreground", TEXT),
                         ("selectBackground", SEL), ("selectForeground", TEXT)):
            self.option_add(f"*TCombobox*Listbox.{opt}", col)

    # -------------------------------------------------------------- UI
    def _build_ui(self):
        # --- cabecera de estado
        head = tk.Frame(self, bg=PANEL, height=52)
        head.pack(fill="x")
        head.pack_propagate(False)
        self.dot = tk.Canvas(head, width=18, height=18, bg=PANEL, highlightthickness=0)
        self.dot.pack(side="left", padx=(18, 4))
        self.dot_id = self.dot.create_oval(3, 3, 15, 15, fill=RED, outline="")
        self.lbl_state = tk.Label(head, text=T("ROUTER PARADO"), bg=PANEL, fg=RED, font=FONT_H)
        self.lbl_state.pack(side="left")
        self.lbl_meta = tk.Label(head, text="", bg=PANEL, fg=MUTED, font=FONT_SM)
        self.lbl_meta.pack(side="left", padx=(24, 0))

        # --- vumetros: RAM / VRAM / utilizacion de GPU
        self.meters_frame = tk.Frame(self, bg=PANEL, height=54)
        self.meters_frame.pack(fill="x")
        self.meters_frame.pack_propagate(False)
        self.m_ram = self.m_vram = self.m_gpu = None
        if self.meters.ok:
            self.m_ram = MeterRow(self.meters_frame, T("RAM"))
            self.m_ram.frame.pack(side="left", padx=(18, 24), pady=11)
            self.m_vram = MeterRow(self.meters_frame, T("VRAM"))
            self.m_vram.frame.pack(side="left", padx=(0, 24), pady=11)
            self.m_gpu = MeterRow(self.meters_frame, T("GPU"))
            self.m_gpu.frame.pack(side="left", pady=11)
            tk.Label(self.meters_frame, text=self.meters._gpu_name, bg=PANEL,
                     fg=DIM, font=("Segoe UI", 8)).pack(side="right", padx=18)
            self._update_meters(self.meters.read())
        else:
            self.meters_frame.pack_forget()

        # --- banner
        self.banner = tk.Frame(self, bg=AMBER_BG, height=64)
        self.banner.pack_propagate(False)
        bar = tk.Frame(self.banner, bg=AMBER, width=4)
        bar.pack(side="left", fill="y")
        ic = tk.Canvas(self.banner, width=30, height=30, bg=AMBER_BG, highlightthickness=0)
        ic.pack(side="left", padx=(16, 10))
        ic.create_oval(1, 1, 29, 29, fill=AMBER, outline="")
        ic.create_text(15, 15, text="!", fill="#1e1808", font=("Segoe UI", 14, "bold"))
        box = tk.Frame(self.banner, bg=AMBER_BG)
        box.pack(side="left", fill="both", expand=True, pady=9)
        self.lbl_banner_t = tk.Label(box, text="", bg=AMBER_BG, fg="#f0cd82",
                                     font=FONT_B, anchor="w")
        self.lbl_banner_t.pack(fill="x")
        self.lbl_banner_s = tk.Label(box, text="", bg=AMBER_BG, fg="#c4a86c",
                                     font=FONT_SM, anchor="w")
        self.lbl_banner_s.pack(fill="x")
        self.btn_banner = tk.Button(self.banner, text=T("Reiniciar ahora"), bg=AMBER, fg="#221a06",
                                    font=FONT_B, relief="flat", bd=0, padx=14, pady=6,
                                    activebackground="#e0a92e", cursor="hand2",
                                    command=self._banner_action)
        self.btn_banner.pack(side="right", padx=(8, 16))
        tk.Button(self.banner, text=T("Descartar"), bg=AMBER_BG, fg="#c4a86c", font=FONT_SM,
                  relief="flat", bd=0, padx=8, cursor="hand2",
                  activebackground=AMBER_BG, command=self._dismiss_banner).pack(side="right")

        # --- barra de botones
        bar = tk.Frame(self, bg=PANEL2, height=60)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self.b_start = self._mkbtn(bar, T("Iniciar"), GREEN_D, self.start, "left",
                                   first=True)
        self.b_stop = self._mkbtn(bar, T("Parar"), "#3c3c46", self.stop, "left")
        self.b_restart = self._mkbtn(bar, T("Reiniciar"), "#3c3c46", self.restart, "left")
        tk.Frame(bar, bg=PANEL2, width=16).pack(side="left")
        self._mkbtn(bar, T("Chat web"), "#34343e", self.open_chat, "left")
        self._mkbtn(bar, T("Carpeta"), "#34343e", self.open_folder, "left")
        self._mkbtn(bar, T("Ajustes"), "#34343e", self.open_settings, "right")
        self._mkbtn(bar, T("Visión"), "#34343e", self.open_vision, "right")
        self._mkbtn(bar, T("Parámetros"), "#34343e", self.open_params, "right")
        self.lbl_path = tk.Label(bar, text="", bg=PANEL2, fg=DIM, font=FONT_SM)
        self.lbl_path.pack(side="right", padx=(0, 18))

        # --- cuerpo: tabla + detalle/log
        body = tk.PanedWindow(self, orient="vertical", bg=BG, bd=0,
                              sashwidth=5, sashrelief="flat")

        tf = tk.Frame(body, bg=BG)
        cols = ("name", "quant", "size", "ctx", "vram", "vision", "state")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="browse")
        heads = {"name": (T("MODELO"), 380), "quant": (T("QUANT"), 90), "size": (T("TAMAÑO"), 90),
                 "ctx": (T("CONTEXTO"), 100), "vram": (T("VRAM MÍN → MÁX"), 170),
                 "vision": (T("VISIÓN"), 80), "state": (T("ESTADO"), 110)}
        for c in cols:
            label, w = heads[c]
            self.tree.heading(c, text=label)
            self.tree.column(c, width=w, anchor="w" if c == "name" else "center",
                             stretch=(c == "name"))
        vs = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        self.tree.tag_configure("loaded", foreground="#7ee2a8")
        self.tree.tag_configure("new", foreground="#f2c14e")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_detail())
        body.add(tf, minsize=180, height=340, stretch="never")

        bf = tk.PanedWindow(body, orient="horizontal", bg=BG, bd=0,
                            sashwidth=5, sashrelief="flat")
        det = tk.Frame(bf, bg=PANEL)
        tk.Label(det, text=T("DETALLE DEL MODELO"), bg=PANEL, fg=DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=16, pady=(10, 4))
        self.detail = tk.Text(det, bg=PANEL, fg=TEXT, font=FONT_SM, relief="flat",
                              bd=0, padx=16, pady=0, wrap="none", height=10,
                              cursor="arrow")
        self.detail.pack(fill="both", expand=True, padx=0, pady=(0, 10))
        self.detail.tag_configure("k", foreground=DIM)
        self.detail.tag_configure("v", foreground=TEXT)
        self.detail.tag_configure("ok", foreground="#7ee2a8")
        self.detail.tag_configure("warn", foreground="#f2c14e")
        self.detail.configure(state="disabled")
        bf.add(det, minsize=340, width=470)

        lg = tk.Frame(bf, bg=CONSOLE)
        hd = tk.Frame(lg, bg="#1a1a20", height=30)
        hd.pack(fill="x")
        hd.pack_propagate(False)
        tk.Label(hd, text=T("LOG EN VIVO"), bg="#1a1a20", fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=12)
        self.lbl_logstate = tk.Label(hd, text=T("detenido"), bg="#1a1a20", fg=DIM, font=FONT_SM)
        self.lbl_logstate.pack(side="right", padx=12)
        self.logw = tk.Text(lg, bg=CONSOLE, fg="#b9c0b9", font=FONT_MONO, relief="flat",
                            bd=0, padx=10, pady=6, wrap="none", state="disabled")
        self.logw.pack(fill="both", expand=True)
        bf.add(lg, minsize=300)
        body.add(bf, minsize=200, stretch="always")

        # --- pie (se empaqueta abajo ANTES que el cuerpo, o el cuerpo se lo come)
        foot = tk.Frame(self, bg="#1a1a1f", height=28)
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        self.lbl_foot_l = tk.Label(foot, text=T("Listo"), bg="#1a1a1f", fg=DIM, font=FONT_SM)
        self.lbl_foot_l.pack(side="left", padx=14)
        self.lbl_foot_r = tk.Label(foot, text="", bg="#1a1a1f", fg=DIM, font=FONT_SM)
        self.lbl_foot_r.pack(side="right", padx=14)
        self.foot = foot

        body.pack(fill="both", expand=True)

        self.lbl_path.configure(text=self.llama_dir)

    def _mkbtn(self, parent, text, bg, cmd, side="left", first=False):
        b = tk.Button(parent, text=text, bg=bg, fg=TEXT, font=FONT_B, relief="flat",
                      bd=0, padx=18, pady=8, activebackground="#4a4a56",
                      activeforeground=TEXT, cursor="hand2", command=cmd,
                      disabledforeground="#5a5a66")
        b.pack(side=side, padx=(18 if first else 6, 0), pady=11)
        if side == "right":
            b.pack_configure(padx=(0, 18))
        return b

    # -------------------------------------------------------------- estado UI
    def _set_state(self, state, extra=""):
        self.state = state
        colors = {"PARADO": RED, "ARRANCANDO": AMBER, "ACTIVO": GREEN}
        c = colors.get(state, RED)
        self.dot.itemconfigure(self.dot_id, fill=c)
        self.lbl_state.configure(
            text=T("ROUTER {estado}", estado=T(state))
            + (T(" (externo)") if self.external and state == "ACTIVO" else ""),
            fg=c)
        self.lbl_meta.configure(text=extra or self._header_meta())
        running = state in ("ACTIVO", "ARRANCANDO")
        self.b_start.configure(state="disabled" if running else "normal",
                               bg="#2a2a32" if running else GREEN_D)
        self.b_stop.configure(state="normal" if running else "disabled",
                              bg="#3c3c46" if running else "#2a2a32")
        self.b_restart.configure(state="normal" if running else "disabled",
                                 bg="#3c3c46" if running else "#2a2a32")

    def _header_meta(self):
        port = self.cfg.get("port", 8080)
        bits = [T("Puerto {n}", n=port)]
        loaded = [m for m in self.router_models.values()
                  if m.get("status") == "loaded"]
        if loaded:
            eff = loaded[0].get("effective") or {}
            devs = eff.get("devices") or []
            if devs:
                bits.append(T("VRAM libre {libre} / {total} MiB",
                              libre=devs[0].get("free_mib", "-"),
                              total=devs[0].get("total_mib", "-")))
        bits.append(T("Modelos {n}", n=len(self.scan_groups)))
        return "   \u00b7   ".join(bits)

    def _update_meters(self, data):
        """Pinta los vumetros con una lectura de SystemMeters."""
        if not data:
            return
        v = data.get("vram")
        if v and self.m_vram is not None:
            usado, total = v
            if total:
                pct = (usado or 0) / total * 100.0
                txt = (f"{usado:,.0f} / {total:,.0f} MiB".replace(",", "."))
                self.m_vram.set(pct, txt)
        r = data.get("ram")
        if r and self.m_ram is not None:
            usado, total = r
            pct = (usado / total * 100.0) if total else 0.0
            txt = f"{usado:.1f} / {total:.1f} GB".replace(".", ",")
            self.m_ram.set(pct, txt)
        g = data.get("gpu")
        if g is not None and self.m_gpu is not None:
            self.m_gpu.set(g, f"{g:.0f} %")

    # -------------------------------------------------------------- acciones
    def start(self):
        if self.state in ("ACTIVO", "ARRANCANDO"):
            return
        exe = os.path.join(self.llama_dir, "llama-server.exe")
        if not os.path.isfile(exe):
            messagebox.showerror(T("Falta llama-server.exe"),
                                 T("No encuentro:\n{ruta}\n\nRevisa la carpeta de llama.cpp en Ajustes.",
                                   ruta=exe))
            return
        if not os.path.isdir(self.models_dir):
            messagebox.showerror(T("Falta la carpeta de modelos"), self.models_dir)
            return
        try:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        except OSError as e:
            messagebox.showerror(T("No puedo crear la carpeta de logs"), str(e))
            return
        try:
            with open(self.log_path, "w", encoding="utf-8"):
                pass
        except OSError as e:
            messagebox.showerror(T("No puedo escribir el log"), str(e))
            return
        self.log_pos = 0
        self.log_fh = open(self.log_path, "r", encoding="utf-8", errors="replace")
        self._clear_log()

        args = [exe,
                "--models-dir", self.models_dir,
                "--models-max", str(int(self.cfg.get("models_max", 1))),
                "--host", self.cfg.get("host", "127.0.0.1"),
                "--port", str(int(self.cfg.get("port", 8080))),
                "--log-file", self.log_path]
        # La medicion de VRAM de llama.cpp solo se activa con --models-memory-margin
        # y mide TODOS los modelos. Solo la pedimos cuando hay alguno sin medir.
        self._measure_pending = False
        do_measure = self._need_measurement()
        margin = int(self.cfg.get("memory_margin", 0) or 0)
        if do_measure:
            if margin <= 0:
                margin = 1024
            args += ["--models-memory-margin", str(margin)]
            self._measure_pending = True
        self._fast_boot = not do_measure
        preset = self.cfg.get("preset") or ""
        if preset:
            if not os.path.isfile(preset):
                messagebox.showwarning(T("Preset no encontrado"),
                                       f"No existe:\n{preset}\n\nArranco sin preset.")
            else:
                args += ["--models-preset", preset]
        args += [a for a in (self.cfg.get("extra_args") or []) if a]

        show_term = bool(self.cfg.get("show_terminal", False))
        try:
            if os.name != "nt":
                flags = 0
            elif show_term:
                flags = subprocess.CREATE_NEW_CONSOLE
            else:
                flags = subprocess.CREATE_NO_WINDOW
            kwargs = {}
            if not show_term:
                # sin consola: nada de ventanas; el log llega por --log-file
                kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
            self.proc = subprocess.Popen(args, cwd=self.llama_dir,
                                         creationflags=flags, **kwargs)
        except OSError as e:
            messagebox.showerror(T("No pude arrancar el router"), str(e))
            return
        # Encerrar el arbol de procesos para poder pararlo de golpe.
        self.job = JobGuard()
        if self.job.ok:
            self.job.assign(self.proc)
        self.external = False
        self.router_models = {}
        self._set_state("ARRANCANDO",
                        T("Arrancando y midiendo la VRAM de los modelos nuevos...")
                        if self._measure_pending else T("Arrancando (rápido, sin remedir)..."))
        self._set_foot(T("Router lanzado (pid {pid}).", pid=self.proc.pid)
                       + (T(" Ventana de terminal abierta.") if show_term
                          else T(" Los logs salen en el panel de abajo.")))
        self.lbl_logstate.configure(text=T("en directo"), fg="#7ee2a8")
        self._refresh_table()

    def stop(self, ask=True):
        if self.state == "PARADO" and not self.external:
            return True
        extra = (T("Se cerrará la ventana de terminal y se descargarán los modelos de la VRAM.")
                 if self.cfg.get("show_terminal")
                 else T("Se descargarán los modelos de la VRAM."))
        if ask and not messagebox.askyesno(T("Parar el router"),
                                           extra + "\n\n" + T("¿Continuar?")):
            return False
        self.stopping = True
        self._set_state("ARRANCANDO", T("Deteniendo..."))
        proc = self.proc
        if proc is not None:
            if self.job and self.job.ok:
                self.job.kill()          # mata el arbol entero de golpe
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
            self._taskkill_pid(proc.pid)  # red de seguridad si algo quedo fuera
        else:
            self._taskkill_all()
        if self.job:
            self.job.close()
            self.job = None

        t0 = time.time()
        while time.time() - t0 < 6.0 and self._health_ok(timeout=0.4):
            time.sleep(0.2)
        still = self._health_ok(timeout=0.6)

        self.proc = None
        self.router_models = {}
        self._close_log()
        self.lbl_logstate.configure(text=T("detenido"), fg=DIM)
        if still:
            self.external = True
            self.stopping = False
            self._set_state("ACTIVO", T("Sigue respondiendo: no pude detenerlo (¿permisos?)"))
            self._set_foot(T("No pude detener el router. Prueba a cerrar su ventana de terminal."))
            return False
        self.external = False
        self.stopping = False
        self._set_state("PARADO")
        self._set_foot(T("Router detenido."))
        self._refresh_table()
        self._update_detail()
        self._update_banner_ui()
        return True

    def restart(self):
        if self.state in ("ACTIVO", "ARRANCANDO"):
            if not self.stop(ask=False):
                return
        self.start()

    def _taskkill_pid(self, pid):
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           creationflags=0x08000000, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass

    def _taskkill_all(self):
        try:
            subprocess.run(["taskkill", "/IM", "llama-server.exe", "/F"],
                           creationflags=0x08000000, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass

    # -------------------------------------------------------------- red
    def _base_url(self):
        return f"http://{self.cfg.get('host', '127.0.0.1')}:{int(self.cfg.get('port', 8080))}"

    def _health_ok(self, timeout=0.6):
        try:
            with urllib.request.urlopen(self._base_url() + "/health", timeout=timeout) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _fetch_models(self, timeout=1.5):
        try:
            with urllib.request.urlopen(self._base_url() + "/models", timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError):
            return None
        out = {}
        for m in data.get("data") or []:
            mid = m.get("id")
            if not mid:
                continue
            mem = m.get("memory") or {}
            mn = (mem.get("min") or {})
            mx = (mem.get("max") or {})
            eff = (mem.get("effective") or {})
            arch = m.get("architecture") or {}
            meta = m.get("meta") or {}

            def dev(blk):
                ds = blk.get("devices") or []
                for d in ds:
                    if d.get("kind") == "device":
                        return d
                return {}

            def need_mib(d):
                if not d:
                    return None
                b = (d.get("model") or 0) + (d.get("context") or 0) + (d.get("compute") or 0)
                return int(b / 1048576) if b else None

            dmin, dmax, deff = dev(mn), dev(mx), dev(eff)
            ref = deff or dmin
            out[mid] = {
                "id": mid,
                "status": (m.get("status") or {}).get("value", "?"),
                "args": (m.get("status") or {}).get("args") or [],
                "source": m.get("source", ""),
                "vision": "image" in (arch.get("input_modalities") or []),
                "ctx_train": m.get("context_length"),
                "n_params": meta.get("n_params"),
                "size": meta.get("size"),
                "ftype": meta.get("ftype"),
                "min_ctx": mn.get("n_ctx"),
                "max_ctx": mx.get("n_ctx"),
                "eff_ctx": eff.get("n_ctx"),
                "min_mib": need_mib(dmin),
                "max_mib": need_mib(dmax),
                "free_mib": int((deff.get("free") or 0) / 1048576) if deff else None,
                "total_mib": int((ref.get("total") or 0) / 1048576) if ref else None,
            }
        return out

    # -------------------------------------------------------------- hilo
    def _poller(self):
        last_scan = 0.0
        while self._alive:
            try:
                if self.proc and self.proc.poll() is not None:
                    rc = self.proc.returncode
                    self.q.put(("exited", rc))
                alive = self._health_ok()
                models = self._fetch_models() if alive else None
                self.q.put(("poll", alive, models))

                now = time.time()
                if now - last_scan > 3.0:
                    groups, orphans = scan_folder(self.models_dir)
                    self.q.put(("scan", groups, orphans))
                    last_scan = now
                self.q.put(("log", self._read_log_delta()))
                self.q.put(("meters", self.meters.read()))
            except Exception:
                pass
            time.sleep(1.1)

    def _read_log_delta(self):
        if not self.log_fh:
            return ""
        try:
            chunk = self.log_fh.read()
        except (OSError, ValueError):
            return ""
        return chunk or ""

    def _close_log(self):
        if self.log_fh:
            try:
                self.log_fh.close()
            except OSError:
                pass
        self.log_fh = None

    def _drain_queue(self):
        if not self._alive:
            return
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "poll":
                    self._on_poll(item[1], item[2])
                elif kind == "scan":
                    self._on_scan(item[1], item[2])
                elif kind == "exited":
                    self._on_exited(item[1])
                elif kind == "log":
                    self._append_log(item[1])
                elif kind == "meters":
                    self._update_meters(item[1])
        except queue.Empty:
            pass
        self._after_id = self.after(120, self._drain_queue)

    def _on_poll(self, alive, models):
        if self.stopping:
            return
        if alive and models is not None:
            self.router_models = models
            if self.state != "ACTIVO":
                self.external = self.proc is None
                self._set_state("ACTIVO")
                self._on_router_ready()
            else:
                self.lbl_meta.configure(text=self._header_meta())
            self._refresh_table()
            self._update_detail()
            if self._measure_pending and models and \
                    all(m.get("min_mib") for m in models.values()):
                n = self._save_vram_cache()
                self._measure_pending = False
                self._set_foot(T("Medición de VRAM guardada ({n} modelos). "
                                 "Los próximos arranques serán instantáneos.", n=n))
                self._refresh_table()
        elif not alive and self.state == "ACTIVO":
            self._set_state("PARADO")
            self._set_foot(T("El router dejó de responder."))

    def _on_exited(self, rc):
        if self.stopping:
            return
        if self.state != "PARADO":
            self.proc = None
            self.router_models = {}
            self._close_log()
            if self.job:
                self.job.close()
                self.job = None
            self._set_state("PARADO")
            self.lbl_logstate.configure(text=T("detenido"), fg=DIM)
            self._set_foot(T("El router terminó con código {rc}. Revisa el log.", rc=rc))
            self._refresh_table()
            self._update_detail()

    def _on_router_ready(self):
        self.lbl_logstate.configure(text=T("en directo"), fg="#7ee2a8")
        if self._measure_pending:
            self._set_foot(T("Router activo. Midiendo la VRAM de los modelos nuevos en segundo plano..."))
        else:
            self._set_foot(T("Router activo. Arranque rápido: sin remedir, uso los datos guardados."))
        self._accept_snapshot_as_baseline()

    def _on_scan(self, groups, orphans):
        self.scan_groups = groups
        self.scan_mmproj_orphans = orphans
        # Primera vez que vemos la carpeta: fijamos la referencia sin avisar.
        if groups and not (self.cfg.get("known_models") or {}):
            self.cfg["known_models"] = self._snapshot()
            save_config(self.cfg)
        if self.state == "PARADO":
            self._refresh_table()
            self._update_detail()
        self.lbl_meta.configure(text=self._header_meta())
        txt = T("{n} modelos · {tam} en disco", n=len(groups),
                tam=human_gb(sum(g['size'] for g in groups.values())))
        pend = self._vision_candidates()
        if pend:
            names = {os.path.basename(v).lower() for v in pend.values()}
            txt += T(" · {n} mmproj sin asignar", n=len(names))
        self.lbl_foot_r.configure(text=txt)
        self._recompute_pending()

    # -------------------------------------------------------------- modelos nuevos
    def _snapshot(self):
        return {k: {"size": g["size"], "mtime": round(g["mtime"], 0)}
                for k, g in self.scan_groups.items()}

    def _refresh_baseline_banner(self):
        """Compara al arrancar la app: nuevos desde la ultima sesion."""
        self.banner_origin = "sesion"

    def _recompute_pending(self):
        if not self.scan_groups:
            return
        base = self.cfg.get("known_models") or {}
        cur = self._snapshot()
        if not base:
            self.pending_added, self.pending_removed, self.pending_changed = [], [], []
            self._update_banner_ui()
            return
        added = [k for k in cur if k not in base]
        removed = [k for k in base if k not in cur]
        changed = [k for k in cur if k in base and
                   (cur[k]["size"] != base[k].get("size"))]
        if (added, removed, changed) != (self.pending_added, self.pending_removed,
                                         self.pending_changed):
            self.pending_added, self.pending_removed, self.pending_changed = added, removed, changed
            if self.state == "ACTIVO":
                self.banner_origin = "sesion"
            self._update_banner_ui()
            if (added or removed) and self.cfg.get("autorestart") and \
                    self.state == "ACTIVO" and not self._autorestart_armed:
                self._autorestart_armed = True
                self._set_foot(T("Cambios detectados: reiniciando automaticamente..."))
                self.after(1500, self.restart)

    def _update_banner_ui(self):
        added, removed, changed = self.pending_added, self.pending_removed, self.pending_changed
        if self.state == "PARADO":
            baseline = self.cfg.get("known_models") or {}
            cur = self._snapshot()
            if baseline and cur:
                added = [k for k in cur if k not in baseline]
                removed = [k for k in baseline if k not in cur]
                changed = [k for k in cur if k in baseline and cur[k]["size"] != baseline[k].get("size")]
                self.pending_added, self.pending_removed, self.pending_changed = added, removed, changed
        total = len(added) + len(removed) + len(changed)
        if not total:
            self.banner.pack_forget()
            return
        parts = []
        if added:
            parts.append(T("{n} nuevo", n=len(added)) if len(added) == 1
                         else T("{n} nuevos", n=len(added)))
        if changed:
            parts.append(T("{n} modificado", n=len(changed)) if len(changed) == 1
                         else T("{n} modificados", n=len(changed)))
        if removed:
            parts.append(T("{n} desaparecido", n=len(removed)) if len(removed) == 1
                         else T("{n} desaparecidos", n=len(removed)))
        where = (T("desde la última sesión") if self.state == "PARADO"
                 else T("detectados con el router activo"))
        self.lbl_banner_t.configure(text=T("{lista} {donde}",
                                           lista=T(" y ").join(parts), donde=where))
        names = []
        for k in (added + changed)[:3]:
            names.append(k)
        extra = T("  (+{n} más)", n=total - 3) if total > 3 else ""
        self.lbl_banner_s.configure(text=", ".join(names) + extra)
        self.btn_banner.configure(text="Reiniciar ahora" if self.state != "PARADO" else T("Iniciar ahora"))
        self.banner.pack(fill="x", after=self.winfo_children()[0])

    def _banner_action(self):
        if self.state == "PARADO":
            self.start()
        else:
            self.restart()

    def _dismiss_banner(self):
        self.pending_added, self.pending_removed, self.pending_changed = [], [], []
        self._accept_snapshot_as_baseline()
        self._update_banner_ui()

    def _accept_snapshot_as_baseline(self):
        cur = self._snapshot()
        if cur:
            self.cfg["known_models"] = cur
            save_config(self.cfg)
            self.pending_added, self.pending_removed, self.pending_changed = [], [], []
            self._autorestart_armed = False
            self._update_banner_ui()

    # ---------------------------------------------------------- vision
    def _preset_path(self):
        return os.path.join(app_dir(), "models.ini")

    def _ensure_preset(self):
        """Migra el antiguo vision.ini al preset unico models.ini."""
        new = self._preset_path()
        old = os.path.join(app_dir(), "vision.ini")
        if not os.path.exists(new) and os.path.exists(old):
            try:
                os.replace(old, new)
            except OSError:
                pass
        cur = self.cfg.get("preset") or ""
        if cur and os.path.abspath(cur) == os.path.abspath(old):
            self.cfg["preset"] = new
            save_config(self.cfg)
        elif not cur and os.path.exists(new):
            self.cfg["preset"] = new
            save_config(self.cfg)
        return new

    def _rel(self, p):
        """Ruta relativa a la carpeta de llama.cpp (la app arranca ahi)."""
        try:
            return os.path.relpath(p, self.llama_dir).replace(os.sep, "/")
        except ValueError:
            return p.replace(os.sep, "/")

    def _mmproj_path(self, name):
        """Convierte un nombre de mmproj en ruta relativa a la carpeta de llama.cpp."""
        if "/" in name or "\\" in name:
            return name.replace(os.sep, "/")
        for root, _dirs, files in os.walk(self.models_dir):
            for fn in files:
                if fn.lower() == name.lower():
                    return self._rel(os.path.join(root, fn))
        return name

    def _write_preset(self, sections):
        """Escribe models.ini (UTF-8 sin BOM) desde {modelo: {clave: valor}}."""
        path = self._preset_path()
        lines = ["version = 1", ""]
        for mid in sorted(sections):
            kv = {k: str(v).strip() for k, v in (sections[mid] or {}).items()
                  if str(v).strip() != "" and k != "model"}
            g = self.scan_groups.get(mid)
            if not kv or not g or not g.get("path"):
                continue
            lines.append(f"[{mid}]")
            lines.append(f"model = {self._rel(g['path'])}")
            for k in sorted(kv):
                v = kv[k]
                if k == "mmproj":
                    v = self._mmproj_path(v)
                lines.append(f"{k} = {v}")
            lines.append("")
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("\r\n".join(lines))
        except OSError as e:
            messagebox.showerror("No pude guardar el preset", str(e))
            return None
        self.cfg["preset"] = path
        save_config(self.cfg)
        return path

    def open_params(self):
        self._ensure_preset()
        mid = None
        sel = self.tree.selection()
        if sel:
            mid = self.tree.item(sel[0], "values")[0]
        ParamsDialog(self, preselect=mid)

    def _assigned_mmproj(self):
        """Nombres de mmproj ya declarados en el preset activo."""
        preset = parse_preset(self.cfg.get("preset") or "")
        out = set()
        for kv in preset.values():
            mv = kv.get("mmproj")
            if mv:
                out.add(os.path.basename(mv.replace("/", os.sep)).lower())
        return out

    def _all_mmproj(self):
        out = []
        for root, _dirs, files in os.walk(self.models_dir):
            for fn in files:
                if fn.lower().endswith(".gguf") and "mmproj" in fn.lower():
                    out.append(fn)
        return sorted(set(out))

    def _model_mmproj(self, mid):
        """mmproj que le corresponde a un modelo: asignado, en su carpeta o detectado."""
        preset = parse_preset(self.cfg.get("preset") or "")
        sec = preset.get(mid) or {}
        if sec.get("mmproj"):
            return os.path.basename(sec["mmproj"].replace("/", os.sep))
        g = self.scan_groups.get(mid)
        if g and g.get("mmproj"):
            return os.path.basename(g["mmproj"])
        key = clean_key(mid)
        if not key:
            return ""
        best, score = "", 0.0
        for fname in self._all_mmproj():
            meta = gguf_meta(os.path.join(self.models_dir, fname))
            tgt = clean_key(meta.get("name") or meta.get("basename"))
            if not tgt:
                continue
            if tgt in key or key in tgt:
                r = 1.0
            else:
                r = difflib.SequenceMatcher(None, tgt, key).ratio()
            if r > score:
                best, score = fname, r
        return best if score >= 0.8 else ""

    def _vision_candidates(self):
        """Empareja los mmproj sin asignar con sus modelos usando los metadatos
        del propio mmproj (general.name / general.basename)."""
        if not self.scan_mmproj_orphans or not self.scan_groups:
            return {}
        off = set(self.cfg.get("vision_off") or [])
        assigned = self._assigned_mmproj()
        bases = {mid: clean_key(mid) for mid in self.scan_groups if mid not in off}
        out = {}
        for fname in self.scan_mmproj_orphans:
            if fname.lower() in assigned:
                continue
            path = os.path.join(self.models_dir, fname)
            meta = gguf_meta(path)
            if (meta.get("gtype") or "").lower() not in ("", "mmproj"):
                continue
            target = clean_key(meta.get("name") or meta.get("basename"))
            if not target:
                continue
            best, score = None, 0.0
            for mid, mkey in bases.items():
                if not mkey:
                    continue
                if target in mkey or mkey in target:
                    r = 1.0
                else:
                    r = difflib.SequenceMatcher(None, target, mkey).ratio()
                if r > score:
                    best, score = mid, r
            if best and score >= 0.8:
                wanted = bases[best]
                for mid, mkey in bases.items():
                    if mkey == wanted:
                        out[mid] = path
        return out

    def open_vision(self):
        cands = self._vision_candidates()
        if not cands:
            messagebox.showinfo(
                T("Visión"),
                T("No encuentro ficheros mmproj sin asignar que pueda emparejar con "
                  "tus modelos.\n\nSe emparejan leyendo los metadatos del mmproj "
                  "(general.name)."))
            return
        cur = self.cfg.get("preset") or ""
        mine = self._preset_path()
        if cur and os.path.abspath(cur) != os.path.abspath(mine):
            messagebox.showwarning(
                T("Ya tienes un preset"),
                T("La visión se declara en tu preset:\n{preset}\n\nAñade ahí las "
                  "lineas 'mmproj = ...' por modelo, o quita el preset en Ajustes "
                  "para que la app lo gestione.", preset=cur))
            return
        lista = "\n".join(f"  · {mid}  →  {os.path.basename(cands[mid])}"
                          for mid in sorted(cands))
        if not messagebox.askyesno(
                T("Activar visión"),
                T("Voy a emparejar:\n\n{lista}\n\nSe guarda en models.ini y el resto "
                  "de modelos siguen saliendo de la carpeta.\n\n¿Continuar?",
                  lista=lista)):
            return
        sections = parse_preset(mine)
        for mid, mm in cands.items():
            g = self.scan_groups.get(mid)
            if not g or not g.get("path"):
                continue
            sec = sections.setdefault(mid, {})
            sec["model"] = self._rel(g["path"])
            sec["mmproj"] = self._rel(mm)
        if not self._write_preset(sections):
            return
        off = set(self.cfg.get("vision_off") or []) - set(cands)
        self.cfg["vision_off"] = sorted(off)
        save_config(self.cfg)
        self._refresh_table()
        self._update_detail()
        if messagebox.askyesno(
                T("Visión configurada"),
                T("Guardado en:\n{ruta}\n\nHay que reiniciar el router para que la "
                  "visión se active.\n\n¿Reiniciar ahora?", ruta=mine)):
            if self.state == "ACTIVO":
                self.restart()
            else:
                self._set_foot(T("Visión guardada. Inicia el router para aplicarla."))

    # ---------------------------------------------------------- cache de VRAM
    def _cache_entry(self, mid, group):
        """Datos medidos guardados de un modelo, solo si el fichero no ha cambiado."""
        cache = self.cfg.get("vram_cache") or {}
        e = cache.get(mid)
        if not e or not group:
            return None
        if e.get("size") != group["size"]:
            return None
        if abs((e.get("mtime") or 0) - group["mtime"]) > 1:
            return None
        return e

    def _need_measurement(self):
        """¿Hay algun modelo sin medir? Solo entonces merece la pena que llame.cpp mida."""
        if not self.cfg.get("auto_measure", True):
            return False
        if not self.scan_groups:
            return False
        return any(self._cache_entry(mid, g) is None for mid, g in self.scan_groups.items())

    def _save_vram_cache(self):
        cache = dict(self.cfg.get("vram_cache") or {})
        saved = 0
        for mid, rm in self.router_models.items():
            g = self.scan_groups.get(mid)
            if not g or not rm.get("min_mib"):
                continue
            cache[mid] = {
                "size": g["size"], "mtime": round(g["mtime"]),
                "min_mib": rm["min_mib"], "max_mib": rm.get("max_mib"),
                "min_ctx": rm.get("min_ctx"), "max_ctx": rm.get("max_ctx"),
                "ctx_train": rm.get("ctx_train"), "vision": bool(rm.get("vision")),
                "n_params": rm.get("n_params"), "ftype": rm.get("ftype"),
            }
            saved += 1
        cache = {k: v for k, v in cache.items() if k in self.scan_groups}
        self.cfg["vram_cache"] = cache
        save_config(self.cfg)
        return saved

    # -------------------------------------------------------------- tabla
    def _row_data(self):
        rows = []
        for mid, g in sorted(self.scan_groups.items()):
            rm = self.router_models.get(mid) or {}
            cache = self._cache_entry(mid, g) or {}
            quant = quant_from_name(mid)
            size = human_gb(g["size"])

            ctx = rm.get("ctx_train") or cache.get("ctx_train")
            if not ctx:
                meta = gguf_meta(g["path"]) if g.get("path") else {}
                ctx = meta.get("ctx")
            ctx_txt = f"{ctx:,}".replace(",", ".") if ctx else "—"

            if rm.get("min_mib"):
                vram = f"{rm['min_mib']:,} → {rm['max_mib']:,}".replace(",", ".")
            elif cache.get("min_mib"):
                vram = f"{cache['min_mib']:,} → {cache['max_mib']:,}".replace(",", ".")
            elif rm:
                vram = T("— (midiendo)")
            else:
                vram = T("sin medir")

            if rm:
                vision = "Sí" if rm.get("vision") else "—"
            elif cache:
                vision = "Sí" if cache.get("vision") else "—"
            else:
                vision = "Sí" if self._vision_offline(mid, g) else "—"

            if rm:
                st = {"loaded": T("cargado"), "loading": T("cargando"),
                      "unloaded": T("disponible")}.get(rm.get("status"), rm.get("status"))
                tag = "loaded" if rm.get("status") == "loaded" else ""
            else:
                st = T("detenido")
                tag = ""
            if mid in self.pending_added:
                tag = "new"
            rows.append((mid, quant, size, ctx_txt, vram, vision, st, tag))
        return rows

    def _vision_offline(self, mid, group):
        if group.get("mmproj"):
            return True
        preset = parse_preset(self.cfg.get("preset") or "")
        sec = preset.get(mid) or {}
        if sec.get("mmproj"):
            return True
        for name, kv in preset.items():
            mv = kv.get("model", "")
            if mv and os.path.basename(mv).lower() in [os.path.basename(f).lower()
                                                        for f in group.get("files", [])]:
                if kv.get("mmproj"):
                    return True
        return False

    def _refresh_table(self):
        sel = self.tree.selection()
        sel_id = self.tree.item(sel[0], "values")[0] if sel else None
        self.tree.delete(*self.tree.get_children())
        for name, quant, size, ctx, vram, vision, st, tag in self._row_data():
            self.tree.insert("", "end", values=(name, quant, size, ctx, vram, vision, st),
                             tags=(tag,) if tag else ())
        if sel_id:
            for iid in self.tree.get_children():
                if self.tree.item(iid, "values")[0] == sel_id:
                    self.tree.selection_set(iid)
                    break

    # -------------------------------------------------------------- detalle
    def _update_detail(self):
        sel = self.tree.selection()
        d = self.detail
        d.configure(state="normal")
        d.delete("1.0", "end")
        if not sel:
            d.insert("end", T("Selecciona un modelo de la lista."), "k")
            d.configure(state="disabled")
            return
        mid = self.tree.item(sel[0], "values")[0]
        g = self.scan_groups.get(mid)
        rm = self.router_models.get(mid)

        def line(k, v, tag="v"):
            d.insert("end", f"{k:<26}", "k")
            d.insert("end", f"{v}\n", tag)

        line(T("Id (router)"), mid)
        if g:
            line(T("Archivo"), os.path.basename(g["path"]) if g.get("path") else "—")
            line(T("Tamaño en disco"), human_gb(g["size"]))
        line(T("Quant"), quant_from_name(mid))
        if rm:
            if rm.get("n_params"):
                line("Parámetros", f"{rm['n_params'] / 1e9:.2f} B".replace(".", ","))
            if rm.get("ftype"):
                line(T("Tipo (ftype)"), rm["ftype"])
            if rm.get("ctx_train"):
                line(T("Contexto entrenamiento"), f"{rm['ctx_train']:,}".replace(",", ".") + " tokens")
            if rm.get("min_mib"):
                line(T("VRAM mín (4k ctx)"), f"{rm['min_mib']:,} MiB".replace(",", "."))
                line(T("VRAM máx"), f"{rm['max_mib']:,} MiB".replace(",", "."))
            if rm.get("eff_ctx"):
                line(T("Contexto efectivo"), f"{rm['eff_ctx']:,}".replace(",", ".") + " tokens",
                     "ok")
            line("Visión", "Sí" if rm.get("vision") else "No",
                 "ok" if rm.get("vision") else "warn")
            line(T("Estado"), {"loaded": T("cargado"), "loading": T("cargando"),
                            "unloaded": T("disponible")}.get(rm.get("status"), rm.get("status")),
                 "ok" if rm.get("status") == "loaded" else "v")
            line(T("Fuente"), rm.get("source", "—"))
        else:
            meta = gguf_meta(g["path"]) if g and g.get("path") else {}
            cache = self._cache_entry(mid, g) if g else None
            if cache:
                if cache.get("n_params"):
                    line("Parámetros", f"{cache['n_params'] / 1e9:.2f} B".replace(".", ","))
                if cache.get("ftype"):
                    line(T("Tipo (ftype)"), cache["ftype"])
                line(T("VRAM mín (4k ctx)"), f"{cache['min_mib']:,} MiB".replace(",", "."))
                line(T("VRAM máx"), f"{cache['max_mib']:,} MiB".replace(",", "."))
                line(T("Medición"), T("guardada de un arranque anterior"), "ok")
            if meta.get("ctx"):
                line(T("Contexto entrenamiento"),
                     f"{meta['ctx']:,}".replace(",", ".") + " tokens")
            if meta.get("arch"):
                line(T("Arquitectura"), meta["arch"])
            vis = self._vision_offline(mid, g) if g else False
            line("Visión", "Sí" if vis else "No", "ok" if vis else "warn")
            line(T("Estado"), T("router detenido"), "v")
            if not cache:
                d.insert("end", T("\nArranca el router para medir la VRAM.\n"), "k")
        if g and g.get("mmproj"):
            line("mmproj", os.path.basename(g["mmproj"]), "ok")
        tiene_vision = rm.get("vision") if rm else (self._vision_offline(mid, g) if g else False)
        if not tiene_vision:
            cand = self._vision_candidates().get(mid)
            if cand:
                line(T("mmproj disponible"), os.path.basename(cand), "warn")
                line("", T("Pulsa el botón Visión para activarla"), "k")
        preset = parse_preset(self.cfg.get("preset") or "")
        extra = {k: v for k, v in (preset.get(mid) or {}).items()
                 if k not in ("model", "mmproj")}
        if extra:
            d.insert("end", "\nParámetros de carga (models.ini):\n", "k")
            for k in sorted(extra):
                line(k, extra[k], "v")
        d.configure(state="disabled")

    # -------------------------------------------------------------- log
    def _clear_log(self):
        self.logw.configure(state="normal")
        self.logw.delete("1.0", "end")
        self.logw.configure(state="disabled")

    def _append_log(self, chunk):
        if not chunk:
            return
        self.logw.configure(state="normal")
        self.logw.insert("end", chunk)
        lines = int(self.logw.index("end-1c").split(".")[0])
        if lines > 3000:
            self.logw.delete("1.0", f"{lines - 3000}.0")
        self.logw.see("end")
        self.logw.configure(state="disabled")

    # -------------------------------------------------------------- utilidades
    def _set_foot(self, text):
        self.lbl_foot_l.configure(text=text)

    def open_chat(self):
        import webbrowser
        webbrowser.open(self._base_url().replace("0.0.0.0", "127.0.0.1"))

    def open_folder(self):
        try:
            os.startfile(self.models_dir)
        except OSError:
            messagebox.showerror(T("No puedo abrir la carpeta"), self.models_dir)

    def open_settings(self):
        SettingsDialog(self)

    def apply_settings(self):
        save_config(self.cfg)
        self.models_dir = self.cfg.get("models_dir") or self.models_dir
        self.llama_dir = find_llama_dir(self.cfg.get("llama_dir", ""))
        self.cfg["llama_dir"] = self.llama_dir
        self.log_path = os.path.join(self.llama_dir, "logs", "router.log")
        self.lbl_path.configure(text=self.llama_dir)
        self._refresh_table()
        self._set_state(self.state)

    def _on_close(self):
        if self.state in ("ACTIVO", "ARRANCANDO"):
            if not messagebox.askyesno(T("Salir"),
                                   T("El router está en marcha.\n\n¿Pararlo y salir?")):
                return
            self.stop(ask=False)
        self.cfg["geometry"] = self.geometry()
        save_config(self.cfg)
        self._alive = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self._close_log()
        try:
            self.destroy()
        except tk.TclError:
            pass


# ------------------------------------------------------------------ parametros
# (clave del preset, etiqueta, tipo, valores, ayuda)
PARAM_SPEC = [
    ("ctx-size",       "Contexto (tokens)",    "entry", None,
     "0 o vacío = el del modelo; --fit lo ajusta a la VRAM."),
    ("n-gpu-layers",   "Capas en GPU",         "combo", ["auto", "all"],
     "auto = las que quepan en la GPU."),
    ("flash-attn",     "Flash Attention",      "combo", ["auto", "on", "off"],
     "on ahorra VRAM en el contexto."),
    ("cache-type-k",   "KV cache K",           "combo", ["f16", "bf16", "q8_0", "q4_0"],
     "q8_0 reduce la VRAM del contexto."),
    ("cache-type-v",   "KV cache V",           "combo", ["f16", "bf16", "q8_0", "q4_0"],
     "q8_0 reduce la VRAM del contexto."),
    ("n-cpu-moe",      "Capas MoE en CPU",     "entry", None,
     "Solo MoE (gemma-26B). Sube mucho el contexto."),
    ("n-cpu-ffn",      "Capas FFN en CPU",     "entry", None,
     "Solo modelos densos."),
    ("parallel",       "Slots en paralelo",    "entry", None,
     "1 = un solo usuario (más contexto disponible)."),
    ("batch-size",     "Batch",                "entry", None, ""),
    ("ubatch-size",    "uBatch",               "entry", None, ""),
    ("n-predict",      "Tokens máximos",       "entry", None,
     "-1 = sin límite."),
    ("temp",           "Temperatura",          "entry", None, ""),
    ("top-p",          "Top-p",                "entry", None, ""),
    ("top-k",          "Top-k",                "entry", None, ""),
    ("min-p",          "Min-p",                "entry", None, ""),
    ("repeat-penalty", "Repeat penalty",       "entry", None, ""),
    ("alias",          "Alias",                "entry", None,
     "Nombre alternativo para la API."),
]
NUMERIC_KEYS = {"ctx-size", "n-cpu-moe", "n-cpu-ffn", "parallel", "batch-size",
                "ubatch-size", "n-predict", "temp", "top-p", "top-k", "min-p",
                "repeat-penalty"}


class ParamsDialog(tk.Toplevel):
    """Editor de parametros de carga por modelo (se guardan en models.ini)."""

    def __init__(self, app, preselect=None):
        super().__init__(app)
        self.app = app
        self.title(T("Parámetros de carga por modelo"))
        self.configure(bg=BG)
        self.geometry("1120x820")
        self.minsize(980, 660)
        self.transient(app)
        self.grab_set()
        self.bind("<Escape>", lambda e: self.destroy())

        self.path = app._preset_path()
        self.sec = {k: dict(v) for k, v in parse_preset(self.path).items()}
        self.vars = {}
        self.hints = {}
        self.current = None
        self.mmprojs = self._available_mmproj()

        # ---- izquierda: lista de modelos
        left = tk.Frame(self, bg=PANEL2, width=330)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text=T("MODELO"), bg=PANEL2, fg=DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=14, pady=(14, 6))
        self.listbox = tk.Listbox(left, bg=PANEL, fg=TEXT, selectbackground=SEL,
                                  selectforeground=TEXT, font=FONT_SM, relief="flat",
                                  bd=0, highlightthickness=0, activestyle="none",
                                  exportselection=False)
        self.listbox.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.ids = sorted(app.scan_groups)
        for mid in self.ids:
            self.listbox.insert("end", mid)
        self.listbox.bind("<<ListboxSelect>>", lambda e: self._on_select())
        tk.Label(left, text=T("Los cambios se aplican al reiniciar el router."),
                 bg=PANEL2, fg=DIM, font=("Segoe UI", 8), wraplength=300,
                 justify="left").pack(anchor="w", padx=14, pady=(0, 12))

        # ---- derecha
        right = tk.Frame(self, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        self.lbl_title = tk.Label(right, text="", bg=BG, fg=TEXT, font=FONT_H1,
                                  anchor="w")
        self.lbl_title.pack(fill="x", padx=20, pady=(16, 0))
        self.lbl_state = tk.Label(right, text="", bg=BG, fg=MUTED, font=FONT_SM,
                                  anchor="w")
        self.lbl_state.pack(fill="x", padx=20, pady=(2, 8))
        form = tk.Frame(right, bg=BG)
        form.pack(fill="x", padx=20)
        for i, spec in enumerate(PARAM_SPEC):
            self._add_field(form, i, spec)
        # vision: casilla + proyector
        r = len(PARAM_SPEC)
        self.var_vis = tk.BooleanVar()
        self.chk_vis = tk.Checkbutton(
            form, text=T("Cargar visión"), variable=self.var_vis, bg=BG, fg=TEXT,
            selectcolor=PANEL, activebackground=BG, activeforeground=TEXT,
            font=FONT_SM, anchor="w", highlightthickness=0, bd=0,
            command=self._toggle_vis)
        self.chk_vis.grid(row=r, column=0, sticky="w", pady=3)
        self.vars["mmproj"] = tk.StringVar()
        self.cbo_mmproj = ttk.Combobox(form, textvariable=self.vars["mmproj"],
                                       values=[T("(ninguno)")] + self.mmprojs,
                                       width=30, font=FONT_SM, state="readonly")
        self.cbo_mmproj.grid(row=r, column=1, sticky="w", pady=3)
        self.hint_vis = tk.Label(form, text="", bg=BG, fg=DIM, font=("Segoe UI", 8))
        self.hint_vis.grid(row=r, column=2, sticky="w", padx=(12, 0))

        self.lbl_eff = tk.Label(right, text="", bg=BG, fg=DIM,
                                font=("Segoe UI", 8), anchor="w", justify="left")
        self.lbl_eff.pack(fill="x", padx=20, pady=(8, 0))

        tk.Label(right, text=T("OTRAS OPCIONES (avanzado)  ·  clave = valor, una por línea"),
                 bg=BG, fg=DIM, font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=20,
                                                                   pady=(14, 4))
        self.adv = tk.Text(right, height=4, bg=PANEL, fg=TEXT, font=FONT_MONO,
                           relief="flat", bd=0, padx=10, pady=6, insertbackground=TEXT,
                           wrap="none")
        self.adv.pack(fill="both", expand=True, padx=20)
        tk.Label(right,
                 text=T("Cualquier opción de llama-server vale aquí, sin las rayas. "
                        "Ej.:  n-cpu-moe = 24   ·   cache-type-v = q8_0   ·   temp = 0.7"),
                 bg=BG, fg=DIM, font=("Segoe UI", 8), anchor="w").pack(fill="x", padx=20,
                                                                       pady=(4, 0))

        bar = tk.Frame(right, bg=BG)
        bar.pack(fill="x", padx=20, pady=14)
        tk.Button(bar, text=T("Guardar"), bg=GREEN_D, fg=TEXT, font=FONT_B, relief="flat",
                  bd=0, padx=20, pady=8, cursor="hand2",
                  command=self._save).pack(side="right")
        tk.Button(bar, text=T("Cancelar"), bg="#3c3c46", fg=TEXT, font=FONT_SM,
                  relief="flat", bd=0, padx=16, pady=8, cursor="hand2",
                  command=self.destroy).pack(side="right", padx=(0, 8))
        tk.Button(bar, text=T("Quitar todo"), bg="#3c3c46", fg=TEXT, font=FONT_SM,
                  relief="flat", bd=0, padx=16, pady=8, cursor="hand2",
                  command=self._clear_current).pack(side="left")

        if self.ids:
            idx = self.ids.index(preselect) if preselect in self.ids else 0
            self.listbox.selection_set(idx)
            self.listbox.see(idx)
            self._on_select()

    # ------------------------------------------------------------------
    def _available_mmproj(self):
        out = []
        d = self.app.models_dir
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith(".gguf") and "mmproj" in fn.lower():
                    out.append(fn)
        return sorted(set(out))

    def _add_field(self, parent, row, spec):
        key, label, kind, values, hint = spec
        tk.Label(parent, text=T(label), bg=BG, fg=MUTED, font=FONT_SM).grid(
            row=row, column=0, sticky="w", pady=2, padx=(0, 10))
        var = tk.StringVar()
        if kind == "combo":
            w = ttk.Combobox(parent, textvariable=var, values=values, width=18,
                             font=FONT_SM)
        else:
            w = tk.Entry(parent, textvariable=var, width=20, bg=PANEL, fg=TEXT,
                         insertbackground=TEXT, relief="flat", font=FONT_SM)
        w.grid(row=row, column=1, sticky="w", pady=2)
        hl = tk.Label(parent, text=T(hint or ""), bg=BG, fg=DIM, font=("Segoe UI", 8))
        hl.grid(row=row, column=2, sticky="w", padx=(12, 0))
        self.hints[key] = hl
        self.vars[key] = var

    def _on_select(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        mid = self.ids[sel[0]]
        if self.current and self.current != mid:
            self._store(self.current)
        self.current = mid
        self._load(mid)

    def _defaults_for(self, mid):
        """Textos de "valor por defecto" que se muestran en cada campo vacio."""
        g = self.app.scan_groups.get(mid) or {}
        cache = self.app._cache_entry(mid, g) or {}
        ctx = cache.get("ctx_train")
        if not ctx:
            meta = gguf_meta(g.get("path")) if g.get("path") else {}
            ctx = meta.get("ctx")
        ctx_txt = (f"{ctx:,}".replace(",", ".") if ctx
                   else T("el del modelo"))
        vision = "vacío = sin visión"
        return {
            "ctx-size": T("vacío = {ctx} (el del modelo; --fit lo ajusta)", ctx=ctx_txt),
            "n-gpu-layers": T("vacío = auto (las que quepan)"),
            "flash-attn": T("vacío = auto"),
            "cache-type-k": T("vacío = f16"),
            "cache-type-v": T("vacío = f16"),
            "n-cpu-moe": T("solo MoE; vacío = 0"),
            "n-cpu-ffn": T("solo densos; vacío = 0"),
            "parallel": T("vacío = auto"),
            "batch-size": T("vacío = 2048"),
            "ubatch-size": T("vacío = 512"),
            "n-predict": T("vacío = sin límite (-1)"),
            "temp": T("vacío = 0.80"),
            "top-p": T("vacío = 0.95"),
            "top-k": T("vacío = 40"),
            "min-p": T("vacío = 0.05"),
            "repeat-penalty": T("vacío = 1.00"),
            "alias": T("vacío = el nombre del fichero"),
        }, vision

    def _toggle_vis(self):
        """Habilitar/deshabilitar el desplegable segun la casilla."""
        if not self.current:
            return
        on = bool(self.var_vis.get())
        self.cbo_mmproj.configure(state="readonly" if on else "disabled")
        if on and self.vars["mmproj"].get().strip() in ("", T("(ninguno)")):
            det = self.app._model_mmproj(self.current)
            if det:
                self.vars["mmproj"].set(det)

    def _load(self, mid):
        sec = self.sec.get(mid, {})
        self.lbl_title.configure(text=mid)
        for key, *_ in PARAM_SPEC:
            self.vars[key].set(sec.get(key, ""))
        # vision: casilla + proyector
        assigned = sec.get("mmproj", "")
        det = self.app._model_mmproj(mid)
        self.var_vis.set(bool(assigned))
        if assigned:
            self.vars["mmproj"].set(os.path.basename(assigned.replace("/", os.sep)))
        else:
            self.vars["mmproj"].set(det or T("(ninguno)"))
        have = bool(self.mmprojs)
        self.chk_vis.configure(state="normal" if have else "disabled")
        self.cbo_mmproj.configure(state="readonly" if (have and assigned)
                                  else "disabled")
        if not have:
            self.hint_vis.configure(text=T("no hay ningún mmproj en la carpeta"))
        elif det:
            self.hint_vis.configure(text=T("detectado: {nombre}", nombre=det))
        else:
            self.hint_vis.configure(text=T("no hay mmproj para este modelo"))
        known = {k for k, *_ in PARAM_SPEC} | {"model", "mmproj"}
        extra = [f"{k} = {v}" for k, v in sorted(sec.items()) if k not in known]
        self.adv.delete("1.0", "end")
        self.adv.insert("1.0", "\n".join(extra))

        # aviso de cuantos parametros tiene fijados
        n = len([k for k in sec if k != "model"])
        if n:
            self.lbl_state.configure(
                text=T("{n} parámetro(s) fijados en models.ini para este modelo.", n=n),
                fg="#7ee2a8")
        else:
            self.lbl_state.configure(
                text=T("Sin parámetros fijados: este modelo usa los valores por defecto."),
                fg=MUTED)

        # pistas con el valor por defecto de ESTE modelo
        defs, _vis = self._defaults_for(mid)
        for key, _lab, _kind, _vals, hint in PARAM_SPEC:
            self.hints[key].configure(text=defs.get(key) or T(hint or ""))

        # parametros efectivos si el router esta arriba
        rm = self.app.router_models.get(mid) or {}
        args = list(rm.get("args") or [])[1:]
        hide = {"--model", "--mmproj", "--alias", "--host", "--port",
                "--log-colors", "--models-preset", "--models-dir"}
        clean, i = [], 0
        while i < len(args):
            a = args[i]
            if a in hide:
                i += 2
                continue
            clean.append(a)
            i += 1
        if clean:
            self.lbl_eff.configure(
                text=T("Argumentos reales del router:\n{args}",
                       args=" ".join(clean)[:170]), fg=MUTED)
        elif self.app.state == "ACTIVO":
            self.lbl_eff.configure(
                text=T("Modelo no cargado ahora mismo: sus argumentos efectivos "
                       "aparecerán cuando se pida."), fg=DIM)
        else:
            self.lbl_eff.configure(
                text=T("Router parado: los argumentos efectivos se verán al arrancar."),
                fg=DIM)

    def _store(self, mid):
        sec = {}
        for key, *_rest in PARAM_SPEC:
            v = self.vars[key].get().strip()
            if v:
                sec[key] = v
        if self.var_vis.get():
            mm = self.vars["mmproj"].get().strip()
            if mm and mm != T("(ninguno)"):
                sec["mmproj"] = mm
        for line in self.adv.get("1.0", "end").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    sec[k] = v
        self.sec[mid] = sec

    def _validate(self):
        labels = {k: lab for k, lab, *_ in PARAM_SPEC}
        for mid, sec in self.sec.items():
            for key in NUMERIC_KEYS:
                v = sec.get(key)
                if v is None:
                    continue
                try:
                    float(v)
                except (TypeError, ValueError):
                    messagebox.showerror(
                        T("Valor no válido"),
                        T("{modelo}\n\n«{campo}» debe ser un número, o quedarse vacío "
                          "para usar el valor por defecto.",
                          modelo=mid, campo=T(labels.get(key, key))),
                        parent=self)
                    return False
            ngl = sec.get("n-gpu-layers")
            if ngl not in (None, "", "auto", "all"):
                try:
                    int(ngl)
                except (TypeError, ValueError):
                    messagebox.showerror(
                        T("Valor no válido"),
                        T("{modelo}\n\n«Capas en GPU» admite auto, all o un número.",
                          modelo=mid),
                        parent=self)
                    return False
        return True

    def _clear_current(self):
        if not self.current:
            return
        self.sec.pop(self.current, None)
        self._load(self.current)

    def _save(self):
        if self.current:
            self._store(self.current)
        self.sec = {k: v for k, v in self.sec.items() if v}
        if not self._validate():
            return
        path = self.app._write_preset(self.sec)
        if not path:
            return
        # recordar los modelos donde el usuario apago la vision
        off = set(self.app.cfg.get("vision_off") or [])
        for mid in self.ids:
            sec = self.sec.get(mid) or {}
            if sec.get("mmproj"):
                off.discard(mid)
            elif self.app._model_mmproj(mid):
                off.add(mid)
        self.app.cfg["vision_off"] = sorted(off)
        save_config(self.app.cfg)
        self.app._refresh_table()
        self.app._update_detail()
        self.destroy()
        if messagebox.askyesno(
                T("Parámetros guardados"),
                T("Guardado en:\n{ruta}\n\nSe aplican al reiniciar el router."
                  "\n\n¿Reiniciar ahora?", ruta=path),
                parent=self.app):
            if self.app.state == "ACTIVO":
                self.app.restart()
            else:
                self.app._set_foot(T("Parámetros guardados. Inicia el router para aplicarlos."))


# ------------------------------------------------------------------ ajustes
class SettingsDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Ajustes")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        cfg = app.cfg
        pad = {"padx": 18, "pady": 6}

        def row(label, value, r, width=46):
            tk.Label(self, text=label, bg=BG, fg=MUTED, font=FONT_SM).grid(
                row=r, column=0, sticky="w", padx=18, pady=7)
            v = tk.StringVar(value=str(value))
            e = tk.Entry(self, textvariable=v, width=width, bg=PANEL, fg=TEXT,
                         insertbackground=TEXT, relief="flat", font=FONT_SM)
            e.grid(row=r, column=1, sticky="we", padx=(0, 18), pady=7, ipady=4)
            return v, e

        self.v_dir = row(T("Carpeta llama.cpp"), cfg.get("llama_dir", ""), 0)
        self.v_models = row(T("Carpeta de modelos"), cfg.get("models_dir", ""), 1)
        self.v_preset = row(T("Preset (opcional)"), cfg.get("preset", ""), 2)
        self.v_port = row(T("Puerto"), cfg.get("port", 8080), 3, 12)
        self.v_max = row(T("Modelos simultáneos"), cfg.get("models_max", 1), 4, 12)
        self.v_margin = row(T("Margen VRAM al medir (MiB)"), cfg.get("memory_margin", 1024), 5, 12)

        self.v_measure = tk.BooleanVar(value=bool(cfg.get("auto_measure", True)))
        tk.Checkbutton(self, text=T("Medir la VRAM solo cuando haya modelos nuevos (recomendado)"),
                       variable=self.v_measure, bg=BG, fg=TEXT, selectcolor=PANEL,
                       activebackground=BG, activeforeground=TEXT,
                       font=FONT_SM).grid(row=8, column=0, columnspan=2, sticky="w",
                                          padx=18, pady=(10, 2))

        self.v_auto = tk.BooleanVar(value=bool(cfg.get("autorestart")))
        tk.Checkbutton(self, text=T("Reiniciar automáticamente al detectar modelos nuevos"),
                       variable=self.v_auto, bg=BG, fg=TEXT, selectcolor=PANEL,
                       activebackground=BG, activeforeground=TEXT,
                       font=FONT_SM).grid(row=6, column=0, columnspan=2, sticky="w",
                                          padx=18, pady=(10, 4))
        self.v_term = tk.BooleanVar(value=bool(cfg.get("show_terminal", False)))
        tk.Checkbutton(self, text=T("Abrir también una ventana de terminal externa con los logs"),
                       variable=self.v_term, bg=BG, fg=TEXT, selectcolor=PANEL,
                       activebackground=BG, activeforeground=TEXT,
                       font=FONT_SM).grid(row=7, column=0, columnspan=2, sticky="w",
                                          padx=18, pady=(2, 4))
        tk.Button(self, text=T("Examinar preset..."), bg="#34343e", fg=TEXT, font=FONT_SM,
                  relief="flat", bd=0, padx=10, pady=4, cursor="hand2",
                  command=self._pick_preset).grid(row=2, column=2, padx=(0, 18))

        # idioma
        self.langs = available_languages()
        tk.Label(self, text=T("Idioma"), bg=BG, fg=MUTED,
                 font=FONT_SM).grid(row=9, column=0, sticky="w", padx=18, pady=7)
        self.var_lang = tk.StringVar()
        cur_lang = cfg.get("language") or LANGUAGE
        self.var_lang.set(next((n for cd, n in self.langs if cd == cur_lang),
                               self.langs[0][1]))
        ttk.Combobox(self, textvariable=self.var_lang,
                     values=[n for _c, n in self.langs], width=32,
                     state="readonly", font=FONT_SM).grid(row=9, column=1,
                                                          sticky="w", pady=7)

        bar = tk.Frame(self, bg=BG)
        bar.grid(row=10, column=0, columnspan=3, sticky="e", padx=18, pady=(16, 18))
        tk.Button(bar, text=T("Cancelar"), bg="#3c3c46", fg=TEXT, font=FONT_SM, relief="flat",
                  bd=0, padx=16, pady=7, cursor="hand2",
                  command=self.destroy).pack(side="right", padx=(8, 0))
        tk.Button(bar, text=T("Guardar"), bg=GREEN_D, fg=TEXT, font=FONT_B, relief="flat",
                  bd=0, padx=18, pady=7, cursor="hand2",
                  command=self._save).pack(side="right")

    def _pick_preset(self):
        p = filedialog.askopenfilename(title="models.ini",
                                       filetypes=[("INI", "*.ini"), (T("Todos"), "*.*")],
                                       initialdir=self.app.llama_dir)
        if p:
            self.v_preset.set(p)

    def _save(self):
        try:
            port = int(self.v_port.get())
            if not (1 <= port <= 65535):
                raise ValueError
            mx = int(self.v_max.get())
            margin = int(self.v_margin.get())
        except ValueError:
            messagebox.showerror(T("Valores inválidos"), T("Puerto, modelos y margen deben ser números."))
            return
        c = self.app.cfg
        prev_lang = c.get("language") or LANGUAGE
        code = next((cd for cd, n in self.langs if n == self.var_lang.get()), None)
        if code:
            c["language"] = code
        c["llama_dir"] = self.v_dir.get().strip()
        c["models_dir"] = self.v_models.get().strip()
        c["preset"] = self.v_preset.get().strip()
        c["port"] = port
        c["models_max"] = mx
        c["memory_margin"] = margin
        c["autorestart"] = bool(self.v_auto.get())
        c["show_terminal"] = bool(self.v_term.get())
        c["auto_measure"] = bool(self.v_measure.get())
        self.app.apply_settings()
        self.destroy()
        if code and code != prev_lang:
            if messagebox.askyesno(
                    T("Idioma"),
                    T("El idioma se aplica al reiniciar la aplicación.\n\n"
                      "¿Reiniciar ahora?"), parent=self.app):
                relaunch_app()
                self.app.destroy()


def main():
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = RouterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
