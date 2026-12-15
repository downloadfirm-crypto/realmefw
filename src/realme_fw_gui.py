#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Download Firm - baixador universal de firmware oficial (beta).
Multi-marca, link oficial, com traducao automatica pelo idioma do sistema.
So biblioteca padrao (Python 3)."""

import os, sys, json, re, html, math, random, time, locale, threading, webbrowser
import urllib.request, urllib.error
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import updater
import downloader
import telemetry
try:
    import samsung
except Exception:
    samsung = None

# ---- tabela de erros: codigo -> (titulo curto, explicacao basica) ----
ERROR_TABLE = {
    "E100": ("CDN bloqueou o download", "O servidor recusa download direto. Baixe pelo navegador."),
    "E101": ("Arquivo incompleto", "Terminou fora do tamanho esperado. Retome (Baixar de novo) ou use o navegador."),
    "E102": ("Falha de rede", "Nao foi possivel completar a conexao. Verifique a internet."),
    "E110": ("Sem link", "A versao selecionada nao tem link para baixar."),
    "E200": ("Falha na Samsung (FUS)", "Nao foi possivel falar com o servidor da Samsung."),
    "E201": ("IMEI necessario", "Este firmware exige um IMEI valido do aparelho."),
    "E400": ("Atualizacao falhou", "Nao foi possivel baixar ou aplicar a atualizacao."),
    "E999": ("Erro inesperado", "Algo deu errado. O relatorio foi salvo."),
}

UA = "DownloadFirm/1.0 (+firmware link resolver; single-user)"
OUR_REPO = "https://raw.githubusercontent.com/downloadfirm-crypto/realmefw/main/"

# ---- Realme ----
BASE = "https://realmefirmware.com"
INDEX = BASE + "/realme-firmware-by-models/"
CDN = "https://rms01.realme.net/sw/"
LABELS = ["Device", "Codename", "Region", "Version", "System",
          "Android", "Size", "Type", "Release Date", "Package Name"]
BLOCK = {"usb-driver", "terms-and-conditions", "privacy-policy", "disclaimer",
         "about-us", "realme-laptops-drivers", "realme-firmware-by-models",
         "find-realme-models", "contact-us", "contact", "home"}
FWD = "https://firmwaredrive.com"
CSV_URL = "https://raw.githubusercontent.com/Technical-Mishra-XD/ONLINE-SOLUTION/refs/heads/main/realme.csv"
CSV_SOURCES = [OUR_REPO + "catalogs/realme_official.csv", CSV_URL]
# ---- Xiaomi ----
XIAOMI_URL = "https://raw.githubusercontent.com/XiaomiFirmwareUpdater/miui-updates-tracker/master/data/latest.yml"
XIAOMI_SOURCES = [OUR_REPO + "catalogs/xiaomi_latest.yml", XIAOMI_URL]


def appdir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

CATALOG = os.path.join(appdir(), "catalog.json")
CSV_CACHE = os.path.join(appdir(), "official_links.csv")
XIAOMI_CACHE = os.path.join(appdir(), "xiaomi_latest.yml")


# ============================ util rede ============================
def fetch(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _cached_multi(cache_path, sources, force=False, validate=lambda d: len(d) > 50):
    if force and os.path.exists(cache_path):
        try:
            os.remove(cache_path)
        except OSError:
            pass
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8", errors="replace") as f:
            return f.read()
    for src in sources:
        try:
            d = fetch(src)
            if d and validate(d):
                try:
                    with open(cache_path, "w", encoding="utf-8") as f:
                        f.write(d)
                except OSError:
                    pass
                return d
        except Exception:
            continue
    raise RuntimeError("catalogo indisponivel em todas as fontes")


# ============================ Realme dados ============================
def slug_of(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def clean_name(alt, slug):
    name = html.unescape(alt or "").strip()
    name = re.sub(r"(?i)\s*(firmware|flash file|download|stock rom)\s*$", "", name).strip()
    if not name:
        name = re.sub(r"(?i)\s*(firmware|download|rmx\w+)\s*$", "",
                      slug.replace("-", " ").title()).strip()
    return name or slug


def build_catalog():
    htmltext = fetch(INDEX)
    devs = {}
    for m in re.finditer(r'<a[^>]+href="(' + re.escape(BASE) +
                         r'/[^"]+?)"[^>]*>\s*<img[^>]+alt="([^"]*)"', htmltext, re.I):
        url, alt = m.group(1), m.group(2)
        slug = slug_of(url)
        if slug in BLOCK or "/category/" in url or url.rstrip("/") == BASE:
            continue
        devs[url] = clean_name(alt, slug)
    out = sorted(({"name": n, "url": u, "slug": slug_of(u)} for u, n in devs.items()),
                 key=lambda d: d["name"].lower())
    with open(CATALOG, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def load_catalog(force=False):
    if not force:
        for src in CATALOG_SOURCES_JSON:
            try:
                d = json.loads(fetch(src))
                if isinstance(d, list) and d:
                    return d
            except Exception:
                pass
        if os.path.exists(CATALOG):
            with open(CATALOG, encoding="utf-8") as f:
                return json.load(f)
    return build_catalog()

CATALOG_SOURCES_JSON = [OUR_REPO + "catalogs/catalog.json"]


def strip_tags(s):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def parse_device(url):
    page = fetch(url)
    info = {}
    for lab in LABELS:
        m = re.search(r"(?:<strong>|<b>)\s*" + re.escape(lab) +
                      r"\s*:\s*(?:</strong>|</b>)(.*?)</p>", page, re.I | re.S)
        if m:
            info[lab] = strip_tags(m.group(1))
    links = re.findall(r'href="(https?://[^"]+?\.zip)"', page, re.I)
    off = [l for l in links if "realme.net" in l]
    info["links"] = list(dict.fromkeys(off + links))
    return info


def resolve_package(text):
    t = re.sub(r"(?i)\.zip$", "", text.strip().strip('"'))
    if re.search(r"(?i)RMX\w*export_", t):
        return [CDN + re.search(r"(?i)(RMX\w*export_[^/\s]+)", t).group(1) + ".zip"]
    cod = re.search(r"(?i)(RMX\d{3,5}[A-Z]*)", t)
    ver = re.search(r"(?i)(?:EX|export)[_\-]?(\d+[._][A-Z]\.\d+)", t)
    ts = re.search(r"(\d{12,18})", t)
    if not (cod and ver and ts):
        return []
    codename, version, timestamp = cod.group(1).upper(), ver.group(1).replace("-", "_"), ts.group(1)
    stamps = []
    if len(timestamp) == 16:
        stamps.append(timestamp)
    elif len(timestamp) == 14:
        stamps += ["20" + timestamp, timestamp + "00", timestamp]
    else:
        stamps += [timestamp + "0" * (16 - len(timestamp)) if len(timestamp) < 16 else timestamp, timestamp]
    seen, ordered = set(), []
    for s in stamps:
        if s not in seen:
            seen.add(s); ordered.append(s)
    return [f"{CDN}{codename}export_{version}_{s}.zip" for s in ordered]


def fwd_search_folders(codename):
    page = fetch(FWD + "/search?q=" + codename)
    ids = re.findall(r'/folders/(\d+)', page) + re.findall(r'b=folder&id=(\d+)', page)
    seen, out = set(), []
    for i in ids:
        if i not in seen:
            seen.add(i); out.append(FWD + "/folders/" + i)
    return out


def fwd_versions(codename):
    best, best_url = [], None
    for u in fwd_search_folders(codename)[:5]:
        try:
            page = fetch(u)
        except Exception:
            continue
        files = re.findall(r'(?i)(Realme[^\s"<>]*' + re.escape(codename) + r'[^\s"<>]*\.zip)', page)
        files = list(dict.fromkeys(files))
        if len(files) > len(best):
            best, best_url = files, u
    return best, best_url


def parse_fname(fname, codename):
    stem = re.sub(r"(?i)\.zip$", "", fname)
    m = re.search(r"(?i)" + re.escape(codename) +
                  r"_(?:EX_|GDPR_|export_)?(\d+[._][A-Za-z]\.\d+)", stem)
    version = m.group(1) if m else stem
    ts = re.search(r"(\d{12,18})", stem)
    return version, (ts.group(1) if ts else None)


def load_official_csv(force=False):
    return _cached_multi(CSV_CACHE, CSV_SOURCES, force, validate=lambda d: "," in d)


def official_builds(codename):
    import csv as _csv, io as _io
    rows = []
    try:
        data = load_official_csv()
    except Exception:
        return rows
    for r in _csv.reader(_io.StringIO(data)):
        if len(r) < 6:
            continue
        model, fname, region, url = r[2].strip(), r[3].strip(), r[4].strip(), r[5].strip()
        if model.upper() != codename.upper() or not url.startswith("http"):
            continue
        m = re.search(r"(?i)_(\d+[._][A-Za-z]\.\d+)_", fname)
        rows.append({"version": m.group(1) if m else fname, "file": fname, "region": region, "url": url})
    best = {}
    for r in rows:
        v = r["version"]
        if v not in best or ("export" in r["file"].lower() and "export" not in best[v]["file"].lower()):
            best[v] = r
    return list(best.values())


# ============================ Xiaomi dados ============================
def _yval(v):
    v = v.strip()
    if len(v) >= 2 and v[0] in "'\"" and v[-1] == v[0]:
        v = v[1:-1]
    return v


def _parse_yaml_list(text):
    recs, cur = [], None
    for line in text.splitlines():
        if line.startswith("- "):
            if cur:
                recs.append(cur)
            cur = {}
            m = re.match(r"- ([A-Za-z0-9_]+):\s?(.*)$", line)
            if m:
                cur[m.group(1)] = _yval(m.group(2))
        elif cur is not None:
            m = re.match(r"\s+([A-Za-z0-9_]+):\s?(.*)$", line)
            if m:
                cur[m.group(1)] = _yval(m.group(2))
    if cur:
        recs.append(cur)
    return recs


_XIAOMI_RECS = None


def _xiaomi_load(force=False):
    global _XIAOMI_RECS
    if _XIAOMI_RECS is None or force:
        data = _cached_multi(XIAOMI_CACHE, XIAOMI_SOURCES, force, validate=lambda d: "link:" in d)
        _XIAOMI_RECS = [r for r in _parse_yaml_list(data) if r.get("link")]
    return _XIAOMI_RECS


def xiaomi_devices():
    recs = _xiaomi_load()
    seen, out = set(), []
    for r in recs:
        cod = r.get("codename", "")
        if cod and cod not in seen:
            seen.add(cod)
            out.append({"name": r.get("name", cod), "codename": cod})
    out.sort(key=lambda d: d["name"].lower())
    return out


def xiaomi_get_builds(dev):
    recs = _xiaomi_load()
    builds = []
    for r in recs:
        if r.get("codename") != dev["codename"]:
            continue
        url = r.get("link", "")
        detail = ("%s\nVersao: %s\nAndroid: %s  -  %s  -  %s\nTamanho: %s\nMD5: %s\n\n"
                  "LINK OFICIAL (CDN Xiaomi) - pode baixar." % (
                      r.get("name", ""), r.get("version", "?"), r.get("android", "?"),
                      r.get("branch", ""), r.get("method", ""), r.get("size", "?"), r.get("md5", "")))
        builds.append({"version": r.get("version", "?"),
                       "type": "%s/%s" % (r.get("branch", ""), r.get("method", "")),
                       "url": url, "cands": [url], "exact": True, "verified": True,
                       "detail": detail})
    builds.sort(key=lambda b: b["version"], reverse=True)
    return builds, {}


# ============================ Realme builds (fluxo unico) ============================
def realme_devices():
    return load_catalog()


def realme_get_builds(dev):
    info = parse_device(dev["url"])
    builds = []
    links = info.get("links") or []
    pkg = info.get("Package Name") or ""
    detail0 = "  ".join("%s: %s" % (l, info[l]) for l in LABELS if info.get(l))
    builds.append({"version": info.get("Version") or "?", "type": info.get("Type") or "",
                   "file": (pkg + ".zip") if pkg else "", "url": links[0] if links else None,
                   "cands": links, "exact": bool(links), "verified": False, "detail": detail0})
    cod = info.get("Codename")
    if cod:
        have = {b["version"] for b in builds}
        try:
            for r in official_builds(cod):
                v = r["version"]
                det = ("Versao: %s\nArquivo: %s\nRegioes: %s\n\nLINK OFICIAL VERIFICADO - pode baixar."
                       % (v, r["file"], r["region"]))
                if v in have:
                    for b in builds:
                        if b["version"] == v:
                            b.update(url=r["url"], cands=[r["url"]], exact=True, verified=True, detail=det)
                else:
                    builds.append({"version": v, "type": "", "file": r["file"], "url": r["url"],
                                   "cands": [r["url"]], "exact": True, "verified": True, "detail": det})
                    have.add(v)
        except Exception:
            pass
        try:
            files, _ = fwd_versions(cod)
            for f in files:
                version, ts = parse_fname(f, cod)
                if version in have:
                    continue
                urls = resolve_package(f) if ts else []
                det = ("Versao: %s\nArquivo: %s\n\n" % (version, f) +
                       ("Links reconstruidos (NAO verificados) - teste; AccessDenied/404 = "
                        "build nao publica no CDN oficial." if urls else
                        "Nome com data curta: sem como reconstruir a URL oficial."))
                builds.append({"version": version, "type": "", "file": f,
                               "url": (urls[0] if urls else None), "cands": urls,
                               "exact": False, "verified": False, "detail": det})
                have.add(version)
        except Exception:
            pass
    builds.sort(key=lambda b: b["version"], reverse=True)
    return builds, info


# ============================ Samsung (FUS) ============================
def samsung_get_builds(dev):
    """dev traz model, region, imei. Lista a versao mais recente + upgrades.
    O download/descriptografia acontece no fluxo FUS (prefixo SAMSUNG| no link)."""
    if samsung is None:
        raise RuntimeError("modulo samsung indisponivel (falta pycryptodome)")
    model, region, imei = dev["model"], dev["region"], dev.get("imei", "")
    latest, others = samsung.get_latest(model, region)
    builds = []
    seen = set()
    for i, fw in enumerate([latest] + others):
        if fw in seen:
            continue
        seen.add(fw)
        pda = fw.split("/")[0]
        tag = "SAMSUNG|%s|%s|%s|%s" % (model, region, imei, fw)
        det = ("Modelo: %s\nRegiao: %s\nVersao (PDA/CSC/MODEM): %s\n\n"
               "FIRMWARE OFICIAL SAMSUNG (FUS). O download e a descriptografia "
               "(.enc4 -> .zip) acontecem dentro do app.\n"
               "Obs.: firmwares recentes exigem um IMEI valido do aparelho." % (model, region, fw))
        builds.append({"version": pda, "type": "latest" if i == 0 else "upgrade",
                       "file": "", "url": tag, "cands": [tag], "exact": True,
                       "verified": True, "detail": det})
    return builds, {"model": model, "region": region}


# ============================ Marcas ============================
BRANDS = [
    {"id": "realme", "label": "Realme / Oppo / OnePlus", "ready": True,
     "devices": realme_devices, "builds": realme_get_builds},
    {"id": "xiaomi", "label": "Xiaomi / Redmi / POCO", "ready": True,
     "devices": xiaomi_devices, "builds": xiaomi_get_builds},
    {"id": "samsung", "label": "Samsung Galaxy", "ready": True,
     "devices": (samsung.samsung_devices if samsung else list),
     "builds": samsung_get_builds, "region": True},
    {"id": "pixel", "label": "Google Pixel (em breve)", "ready": False},
    {"id": "motorola", "label": "Motorola (em breve)", "ready": False},
]


# ============================ i18n ============================
def detect_lang():
    code = ""
    for getter in (lambda: locale.getlocale()[0], lambda: locale.getdefaultlocale()[0]):
        try:
            code = (getter() or "")
            if code:
                break
        except Exception:
            code = ""
    code = (code or os.environ.get("LANG", "")).lower()
    if "portug" in code or code.startswith("pt"):
        return "pt"
    if "span" in code or "espa" in code or code.startswith("es"):
        return "es"
    return "en"


T = {
    "pt": {
        "slogan": "Firmware oficial, direto na bancada.",
        "search": "Buscar modelo:", "brand": "Marca:", "lang": "Idioma:",
        "lists": "Listas", "manual": "Manual", "update": "Buscar update",
        "models": "MODELOS", "versions": "VERSOES  (clique para ver os links)",
        "details": "DETALHES", "links": "LINKS PARA COPIAR / BAIXAR",
        "download": "Baixar", "open": "Abrir", "copy": "Copiar",
        "loading_cat": "Carregando catalogo...", "ready_models": "%d modelos. Selecione um.",
        "reading": "Lendo %s ...", "found": "%d versao(oes)  -  %d com link oficial verificado.",
        "loader_title": "Diagnosticando o aparelho...", "loader_sub": "montando todos os links possiveis...",
        "soon": "Marca em breve. Por enquanto: Realme e Xiaomi.",
        "up_to_date": "Voce ja esta na versao mais recente (v%s).",
        "new_version": "Nova versao disponivel: v%s",
    },
    "en": {
        "slogan": "Official firmware, straight to your bench.",
        "search": "Search model:", "brand": "Brand:", "lang": "Language:",
        "lists": "Lists", "manual": "Manual", "update": "Check update",
        "models": "MODELS", "versions": "VERSIONS  (click to see links)",
        "details": "DETAILS", "links": "LINKS TO COPY / DOWNLOAD",
        "download": "Download", "open": "Open", "copy": "Copy",
        "loading_cat": "Loading catalog...", "ready_models": "%d models. Pick one.",
        "reading": "Reading %s ...", "found": "%d version(s)  -  %d with verified official link.",
        "loader_title": "Diagnosing the device...", "loader_sub": "building every possible link...",
        "soon": "Brand coming soon. For now: Realme and Xiaomi.",
        "up_to_date": "You are on the latest version (v%s).",
        "new_version": "New version available: v%s",
    },
    "es": {
        "slogan": "Firmware oficial, directo a tu banco.",
        "search": "Buscar modelo:", "brand": "Marca:", "lang": "Idioma:",
        "lists": "Listas", "manual": "Manual", "update": "Buscar update",
        "models": "MODELOS", "versions": "VERSIONES  (clic para ver los enlaces)",
        "details": "DETALLES", "links": "ENLACES PARA COPIAR / DESCARGAR",
        "download": "Descargar", "open": "Abrir", "copy": "Copiar",
        "loading_cat": "Cargando catalogo...", "ready_models": "%d modelos. Elige uno.",
        "reading": "Leyendo %s ...", "found": "%d version(es)  -  %d con enlace oficial verificado.",
        "loader_title": "Diagnosticando el dispositivo...", "loader_sub": "armando todos los enlaces posibles...",
        "soon": "Marca pronto. Por ahora: Realme y Xiaomi.",
        "up_to_date": "Ya tienes la ultima version (v%s).",
        "new_version": "Nueva version disponible: v%s",
    },
}

PHRASES = {
    "pt": [
        "Caiu na privada mas foi so um segundinho, da pra salvar?",
        "Nao molhou nao, so caiu dentro da piscina.",
        "Tava carregando e explodiu sozinho, eu nem tava usando.",
        "Formata ai mas nao apaga minhas fotos nem o whatsapp.",
        "So esquenta quando eu falo com a minha sogra.",
        "Coloquei no arroz mas acho que botei pouco arroz.",
        "Meu neto mexeu e agora so abre de cabeca pra baixo.",
        "Antes funcionava, so da problema depois que eu mexo.",
        "A bateria vicia? entao boto no congelador de vez em quando.",
        "Nao sei a senha, mas o aparelho e meu, pode confiar.",
    ],
    "en": [
        "It fell in the toilet but just for a second, can you save it?",
        "It didn't get wet, it only fell in the pool.",
        "It exploded while charging, I wasn't even using it.",
        "Wipe it but don't delete my photos or WhatsApp.",
        "It only heats up when I call my mother-in-law.",
        "I put it in rice but maybe not enough rice.",
        "It worked before, it only breaks after I touch it.",
        "I don't know the password, but the phone is mine, trust me.",
    ],
    "es": [
        "Se cayo al inodoro pero solo un segundito, se salva?",
        "No se mojo, solo se cayo a la piscina.",
        "Exploto cargando, ni lo estaba usando.",
        "Formatealo pero no borres mis fotos ni el whatsapp.",
        "Solo se calienta cuando hablo con mi suegra.",
        "Lo puse en arroz pero quiza puse poco arroz.",
        "Antes andaba, solo falla despues de que lo toco.",
        "No se la contrasena, pero el telefono es mio, confia.",
    ],
}
ICONS = ["\U0001F527", "\U0001F4F1", "\U0001F50B", "⚡", "\U0001F4A7",
         "\U0001F9F0", "\U0001F50C", "\U0001FA79", "\U0001F6E0", "\U0001F4F6"]


# ============================ tema ============================
C_TOP = (16, 20, 60); C_MID = (74, 32, 120); C_BOT = (170, 48, 120)
CARD = "#1b1a38"; GLASS = "#232147"; FIELD = "#2b2a52"; TXT = "#eceaff"
SUB = "#b9b4e6"; BORDER = "#4b3f86"; OK = "#49e3a5"; WARN = "#ffcf6b"; MUTE = "#8b86b8"
ACC_DL = "#6c5ce7"; ACC_OP = "#d14bd4"; ACC_CP = "#4b86e0"; ACC_SOFT = "#39356d"


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


# ============================ GUI ============================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.lang = detect_lang()
        self.title("Download Firm  v%s  -  %s" % (updater.APP_VERSION, self.t("slogan")))
        self.geometry("980x700")
        self.minsize(880, 620)
        try:
            self.attributes("-alpha", 0.975)
        except tk.TclError:
            pass
        self.brand = BRANDS[0]
        self.devices = []
        self.filtered = []
        self.builds = []
        self._win = None
        self._load_job = None
        try:
            downloader.set_log_file(os.path.join(appdir(), "logs", "downloads.log"))
        except Exception:
            pass
        self._style()
        self._build()
        self.after(80, self._load_devices_async)
        self.after(2500, lambda: self._check_update(manual=False))

    def t(self, key, *args):
        s = T.get(self.lang, T["en"]).get(key) or T["en"].get(key, key)
        return (s % args) if args else s

    # ---------- estilo ----------
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        fam = "Segoe UI"
        st.configure(".", background=GLASS, foreground=TXT, fieldbackground=FIELD,
                     bordercolor=BORDER, lightcolor=GLASS, darkcolor=GLASS, font=(fam, 10))
        for n, bg in [("Glass.TFrame", GLASS), ("Card.TFrame", CARD)]:
            st.configure(n, background=bg)
        st.configure("TLabel", background=GLASS, foreground=TXT)
        st.configure("Card.TLabel", background=CARD, foreground=TXT)
        st.configure("Title.TLabel", background=CARD, foreground="#ffffff", font=(fam, 17, "bold"))
        st.configure("Slogan.TLabel", background=CARD, foreground="#d9c9ff", font=(fam, 9, "italic"))
        st.configure("Sub.TLabel", background=CARD, foreground=SUB, font=(fam, 9))
        st.configure("Head.TLabel", background=GLASS, foreground=SUB, font=(fam, 9, "bold"))
        st.configure("TEntry", fieldbackground=FIELD, foreground=TXT, insertcolor=TXT, bordercolor=BORDER, padding=6)
        st.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TXT, arrowcolor=TXT, padding=4)
        st.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TXT)])
        st.configure("TPanedwindow", background=GLASS)

        def mk(name, bg, hover):
            st.configure(name, background=bg, foreground="#ffffff", borderwidth=0,
                         focusthickness=0, padding=(12, 9), font=(fam, 10, "bold"))
            st.map(name, background=[("active", hover), ("pressed", hover)], foreground=[("disabled", SUB)])
        mk("Dl.TButton", ACC_DL, "#8a7bff"); mk("Open.TButton", ACC_OP, "#ea68ec")
        mk("Copy.TButton", ACC_CP, "#6ea6f2"); mk("Soft.TButton", ACC_SOFT, "#4a4588")

    # ---------- layout ----------
    def _build(self):
        self.bg = tk.Canvas(self, highlightthickness=0, bd=0)
        self.bg.pack(fill="both", expand=True)
        self.bg.bind("<Configure>", self._on_resize)
        root = ttk.Frame(self.bg, style="Glass.TFrame")
        self._win = self.bg.create_window(16, 16, anchor="nw", window=root)

        header = ttk.Frame(root, style="Card.TFrame", padding=(16, 10))
        header.pack(fill="x")
        left = ttk.Frame(header, style="Card.TFrame"); left.pack(side="left")
        ttk.Label(left, text="◆  Download Firm", style="Title.TLabel").pack(anchor="w")
        ttk.Label(left, text=self.t("slogan") + "   •   beta", style="Slogan.TLabel").pack(anchor="w")
        self.btn_upd = ttk.Button(header, text="⬆ " + self.t("update"), style="Soft.TButton",
                                  command=lambda: self._check_update(manual=True))
        self.btn_upd.pack(side="right")
        ttk.Button(header, text="☰ " + self.t("manual"), style="Soft.TButton",
                   command=self._manual).pack(side="right", padx=8)
        ttk.Button(header, text="⟳ " + self.t("lists"), style="Soft.TButton",
                   command=self._refresh_sources).pack(side="right")

        bar = ttk.Frame(root, style="Glass.TFrame", padding=(2, 10)); bar.pack(fill="x")
        ttk.Label(bar, text=self.t("brand"), style="Head.TLabel").pack(side="left", padx=(2, 4))
        self.cbo_brand = ttk.Combobox(bar, state="readonly", width=24,
                                      values=[b["label"] for b in BRANDS])
        self.cbo_brand.current(0)
        self.cbo_brand.pack(side="left")
        self.cbo_brand.bind("<<ComboboxSelected>>", self._on_brand)
        # combo de regiao (CSC) - aparece so para Samsung
        self.lbl_region = ttk.Label(bar, text="  CSC", style="Head.TLabel")
        self.cbo_region = ttk.Combobox(bar, width=22, values=[])
        self.cbo_region.bind("<<ComboboxSelected>>", lambda e: self._on_model_select())
        ttk.Label(bar, text="   " + self.t("lang"), style="Head.TLabel").pack(side="left", padx=(8, 4))
        self.cbo_lang = ttk.Combobox(bar, state="readonly", width=6, values=["pt", "en", "es"])
        self.cbo_lang.set(self.lang)
        self.cbo_lang.pack(side="left")
        self.cbo_lang.bind("<<ComboboxSelected>>", self._on_lang)
        ttk.Label(bar, text="   ⌕", style="Head.TLabel", font=("Segoe UI", 13)).pack(side="left", padx=(8, 2))
        self.q = ttk.Entry(bar); self.q.pack(side="left", fill="x", expand=True)
        self.q.bind("<KeyRelease>", lambda e: self._filter())

        body = ttk.Frame(root, style="Glass.TFrame"); body.pack(fill="both", expand=True)
        lf = ttk.Frame(body, style="Glass.TFrame"); lf.pack(side="left", fill="y")
        self.lbl_models = ttk.Label(lf, text=self.t("models"), style="Head.TLabel")
        self.lbl_models.pack(anchor="w", pady=(2, 4))
        self.lst = tk.Listbox(lf, width=28, activestyle="none", exportselection=False, bg=FIELD, fg=TXT,
                              bd=0, highlightthickness=1, highlightbackground=BORDER,
                              selectbackground=ACC_DL, selectforeground="#fff", font=("Segoe UI", 10))
        self.lst.pack(fill="y", expand=True)
        self.lst.bind("<<ListboxSelect>>", self._on_model_select)

        pw = ttk.Panedwindow(body, orient="vertical"); pw.pack(side="left", fill="both", expand=True, padx=(12, 0))
        vfr = ttk.Frame(pw, style="Glass.TFrame")
        self.lbl_vers = ttk.Label(vfr, text=self.t("versions"), style="Head.TLabel")
        self.lbl_vers.pack(anchor="w", pady=(0, 4))
        self.vers = tk.Listbox(vfr, activestyle="none", exportselection=False, bg=FIELD, fg=TXT, bd=0,
                               highlightthickness=1, highlightbackground=BORDER, selectbackground="#352f68",
                               selectforeground="#fff", font=("Consolas", 11), height=10)
        self.vers.pack(fill="both", expand=True)
        self.vers.bind("<<ListboxSelect>>", lambda e: self._show_selected())
        pw.add(vfr, weight=3)
        dfr = ttk.Frame(pw, style="Glass.TFrame")
        self.lbl_det = ttk.Label(dfr, text=self.t("details"), style="Head.TLabel"); self.lbl_det.pack(anchor="w")
        self.detail = tk.Text(dfr, height=5, wrap="word", bg=CARD, fg=SUB, bd=0, highlightthickness=1,
                              highlightbackground=BORDER, font=("Consolas", 9), padx=8, pady=6)
        self.detail.configure(state="disabled")
        self.detail.pack(fill="both", expand=True, pady=(4, 0))
        pw.add(dfr, weight=1)

        lp = ttk.Frame(root, style="Card.TFrame", padding=(12, 10)); lp.pack(fill="x", pady=(10, 0))
        self.lbl_links = ttk.Label(lp, text=self.t("links"), style="Sub.TLabel"); self.lbl_links.pack(anchor="w")
        self.cand = tk.Listbox(lp, height=3, activestyle="none", exportselection=False, bg=FIELD, fg=TXT, bd=0,
                               highlightthickness=1, highlightbackground=BORDER, selectbackground=ACC_DL,
                               selectforeground="#fff", font=("Consolas", 9))
        self.cand.pack(fill="x", pady=(4, 6)); self.cand.bind("<<ListboxSelect>>", lambda e: self._sync_link())
        self.link = ttk.Entry(lp); self.link.pack(fill="x")
        row = ttk.Frame(lp, style="Card.TFrame"); row.pack(fill="x", pady=(8, 0))
        self.b_dl = ttk.Button(row, text="⬇  " + self.t("download"), style="Dl.TButton", command=self._download)
        self.b_dl.pack(side="left")
        self.b_op = ttk.Button(row, text="↗  " + self.t("open"), style="Open.TButton", command=self._open)
        self.b_op.pack(side="left", padx=8)
        self.b_cp = ttk.Button(row, text="⧉  " + self.t("copy"), style="Copy.TButton", command=self._copy)
        self.b_cp.pack(side="left")

        # estado do download (a UI do progresso e um overlay animado - ver _dl_begin)
        self._dl_flag = {"v": False}
        self._dl_busy = False
        self._dl_ov = None

        self.status = tk.Label(self, text="", anchor="w", bg=CARD, fg=SUB, font=("Segoe UI", 9), padx=10, pady=4)
        self.status.pack(fill="x", side="bottom")

    def _on_resize(self, e):
        self._draw_gradient(e.width, e.height)
        if self._win:
            self.bg.coords(self._win, 16, 16)
            self.bg.itemconfig(self._win, width=max(e.width - 32, 100), height=max(e.height - 32, 100))

    def _draw_gradient(self, w, h):
        c = self.bg; c.delete("grad")
        if w < 4 or h < 4:
            return
        for y in range(0, h, 2):
            t = y / max(h - 1, 1)
            a, b, t2 = (C_TOP, C_MID, t / 0.5) if t < 0.5 else (C_MID, C_BOT, (t - 0.5) / 0.5)
            col = _hex(tuple(int(a[i] + (b[i] - a[i]) * t2) for i in range(3)))
            c.create_line(0, y, w, y + 2, fill=col, tags="grad")
        c.tag_lower("grad")

    def _set_status(self, s):
        self.status.config(text=s)

    # ---------- idioma / marca ----------
    def _on_lang(self, e=None):
        self.lang = self.cbo_lang.get()
        messagebox.showinfo("Download Firm", "Idioma: %s\n\nReabra o app para aplicar 100%%." % self.lang)
        self.title("Download Firm  v%s  -  %s" % (updater.APP_VERSION, self.t("slogan")))

    def _on_brand(self, e=None):
        self.brand = BRANDS[self.cbo_brand.current()]
        # mostra o combo de regiao (CSC) so para marcas que precisam (Samsung)
        if self.brand.get("region") and samsung is not None:
            if not self.cbo_region.winfo_ismapped():
                self.lbl_region.pack(side="left", after=self.cbo_brand)
                self.cbo_region.pack(side="left", after=self.lbl_region)
            if not self.cbo_region["values"]:
                self.cbo_region["values"] = ["%s - %s" % (c, n) for c, n in samsung.SAMSUNG_CSC]
                self.cbo_region.current(0)   # default Brasil (ZTO)
        else:
            self.lbl_region.pack_forget(); self.cbo_region.pack_forget()
        if not self.brand.get("ready"):
            self._set_status(self.t("soon"))
            self.lst.delete(0, "end"); self.vers.delete(0, "end"); self._set_cands([])
            return
        if self.brand.get("region") and samsung is None:
            self._set_status("Samsung indisponivel: falta pycryptodome na build.")
            return
        self._load_devices_async()

    def _samsung_region(self):
        val = self.cbo_region.get().strip()
        return (val.split(" - ")[0] if val else "").upper()

    # ---------- carregar aparelhos ----------
    def _load_devices_async(self):
        self._set_status(self.t("loading_cat"))
        threading.Thread(target=self._load_devices, daemon=True).start()

    def _load_devices(self):
        try:
            devs = self.brand["devices"]()
            self.devices = devs
            self.after(0, self._filter)
            self.after(0, lambda: self._set_status(self.t("ready_models", len(devs))))
        except Exception as e:
            self.after(0, lambda: self._set_status("Erro: %s" % e))

    def _refresh_sources(self):
        self._set_status("...")
        def work():
            try:
                if self.brand["id"] == "realme":
                    load_catalog(force=True); load_official_csv(force=True)
                elif self.brand["id"] == "xiaomi":
                    _xiaomi_load(force=True)
                self.devices = self.brand["devices"]()
                self.after(0, self._filter)
                self.after(0, lambda: self._set_status(self.t("ready_models", len(self.devices))))
            except Exception as e:
                self.after(0, lambda: self._set_status("Erro: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _filter(self):
        term = self.q.get().strip().lower()
        self.filtered = [d for d in self.devices
                         if not term or term in d["name"].lower() or term in str(d.get("codename", d.get("slug", ""))).lower()]
        # Samsung: permite usar um modelo digitado que nao esteja no catalogo
        if self.brand.get("region") and not self.filtered:
            tt = self.q.get().strip().upper()
            if re.match(r"^SM-[A-Z0-9]{3,}", tt):
                self.filtered = [{"name": "Usar: " + tt, "model": tt}]
        self.lst.delete(0, "end")
        for d in self.filtered[:400]:
            self.lst.insert("end", "  " + d["name"])

    # ---------- selecao -> builds ----------
    def _on_model_select(self, e=None):
        if self._load_job:
            self.after_cancel(self._load_job)
        self._load_job = self.after(250, self._load_builds_async)

    def _load_builds_async(self):
        self._load_job = None
        sel = self.lst.curselection()
        if not sel:
            return
        dev = self.filtered[sel[0]]
        if self.brand.get("region"):
            region = self._samsung_region()
            if not region:
                self._set_status("Selecione a regiao (CSC)."); return
            dev = dict(dev); dev["region"] = region
        self._set_status(self.t("reading", dev["name"]))
        self.vers.delete(0, "end"); self._set_cands([])
        self._show_loader()
        brand = self.brand

        def work():
            try:
                builds, _meta = brand["builds"](dev)
                self.after(0, lambda: self._fill_builds(builds))
            except Exception as e:
                self.after(0, self._hide_loader)
                self.after(0, lambda: self._set_status("Erro: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _fill_builds(self, builds):
        self.builds = builds
        self._hide_loader()
        self._refresh_builds(select=0)
        nv = sum(1 for b in builds if b.get("verified"))
        self._set_status(self.t("found", len(builds), nv))

    @staticmethod
    def _tag(b):
        if b.get("verified"):
            return "oficial OK", OK
        if b.get("url") and b.get("exact"):
            return "oficial", OK
        if b.get("url"):
            return "tentativa", WARN
        return "sem link", MUTE

    def _refresh_builds(self, select=None):
        self.vers.delete(0, "end")
        for i, b in enumerate(self.builds):
            tag, col = self._tag(b)
            extra = ("  " + b["type"]) if b.get("type") else ""
            self.vers.insert("end", f"  {b['version']:<14}  [{tag}]{extra}")
            self.vers.itemconfig(i, foreground=col)
        self.vers.config(height=min(max(len(self.builds), 6), 20))
        if select is not None and self.builds:
            self.vers.selection_clear(0, "end"); self.vers.selection_set(select); self._show_selected()

    def _show_selected(self):
        s = self.vers.curselection()
        if not s or not self.builds:
            return
        b = self.builds[s[0]]
        self.detail.config(state="normal"); self.detail.delete("1.0", "end")
        self.detail.insert("end", b.get("detail") or "")
        self.detail.config(state="disabled")
        self._set_cands(b.get("cands") or ([b["url"]] if b.get("url") else []))

    # ---------- links ----------
    def _set_cands(self, urls):
        self.cand.delete(0, "end")
        for u in urls:
            self.cand.insert("end", u)
        if urls:
            self.cand.selection_set(0)
        self._sync_link()

    def _sync_link(self):
        u = self._cur()
        if u.startswith("SAMSUNG|"):
            p = u.split("|")
            u = "Samsung %s / %s / %s" % (p[1], p[2], p[4])
        self.link.delete(0, "end"); self.link.insert(0, u)

    def _cur(self):
        s = self.cand.curselection()
        if s:
            return self.cand.get(s[0]).strip()
        return self.cand.get(0).strip() if self.cand.size() else ""

    def _copy(self):
        u = self._cur()
        if not u:
            return
        if u.startswith("SAMSUNG|"):
            p = u.split("|"); u = "%s %s %s" % (p[1], p[2], p[4])
        self.clipboard_clear(); self.clipboard_append(u); self._set_status("Copiado: " + u)

    def _open(self):
        u = self._cur()
        if not u:
            return
        if u.startswith("SAMSUNG|"):
            messagebox.showinfo("Samsung", "Firmware Samsung e baixado pelo proprio app "
                                "(botao Baixar). Nao ha URL direta para o navegador.")
            return
        webbrowser.open_new_tab(u); self._set_status("-> " + u)

    # ---------- overlay de progresso do download (cobre a tela, animado) ----------
    def _dl_begin(self, title):
        if self._dl_busy:
            self._set_status("Ja existe um download em andamento.")
            return False
        self._dl_busy = True
        self._dl_flag["v"] = False
        ov = tk.Frame(self, bg=CARD); ov.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._dl_ov = ov
        card = tk.Frame(ov, bg=GLASS, highlightbackground=ACC_DL, highlightthickness=2)
        card.place(relx=0.5, rely=0.5, anchor="center", width=560, height=440)
        self._cv = tk.Canvas(card, width=140, height=140, bg=GLASS, highlightthickness=0)
        self._cv.pack(pady=(22, 2))
        self._anim_scale = 0.70
        tk.Label(card, text="⬇  " + title, bg=GLASS, fg=TXT,
                 font=("Segoe UI", 14, "bold"), wraplength=500, justify="center").pack()
        self._dl_phrase = tk.Label(card, text="", bg=GLASS, fg="#ffd98a",
                                   font=("Segoe UI", 10, "italic"), wraplength=480, justify="center")
        self._dl_phrase.pack(pady=(8, 2))
        self.dl_bar = ttk.Progressbar(card, mode="indeterminate", maximum=100)
        self.dl_bar.pack(fill="x", padx=48, pady=(14, 4)); self.dl_bar.start(12)
        self.dl_info = tk.Label(card, text="conectando...", bg=GLASS, fg=SUB, font=("Segoe UI", 10))
        self.dl_info.pack()
        ttk.Button(card, text="Cancelar", style="Soft.TButton",
                   command=lambda: self._dl_flag.update(v=True)).pack(pady=(16, 0))
        # animacao + frases (reusa o motor do loader)
        self._phrase_label = self._dl_phrase
        self._loading = True; self._angle = 0; self._scan = 0; self._scandir = 1
        self._next_phrase(); self._animate()
        return True

    def _dl_set(self, done, total, speed, phase=""):
        def ui():
            if not self._dl_busy or not getattr(self, "dl_bar", None):
                return
            if str(self.dl_bar["mode"]) != "determinate":
                self.dl_bar.stop(); self.dl_bar.config(mode="determinate")
            self.dl_bar.config(value=(done * 100.0 / total) if total else 0)
            pre = (phase + ": ") if phase else ""
            if total:
                eta = (total - done) / speed if speed > 0 else 0
                self.dl_info.config(text="%s%s / %s  -  %s/s  -  ETA %ds" % (
                    pre, downloader.human(done), downloader.human(total),
                    downloader.human(speed), int(eta)))
            else:
                self.dl_info.config(text="%s%s  -  %s/s" % (pre, downloader.human(done),
                                                            downloader.human(speed)))
        self.after(0, ui)

    def _dl_end(self, msg=None):
        self._dl_busy = False
        self._loading = False
        job = getattr(self, "_phrase_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._cv = None
        if getattr(self, "_dl_ov", None):
            try:
                self._dl_ov.destroy()
            except Exception:
                pass
            self._dl_ov = None
        if msg:
            self._set_status(msg)

    # ---------- tela de erro (overlay glass) ----------
    def _error(self, code, detail="", action_label=None, action=None):
        title, basic = ERROR_TABLE.get(code, ERROR_TABLE["E999"])
        self._set_status("%s - %s" % (code, title))
        ov = tk.Frame(self, bg=CARD); ov.place(relx=0, rely=0, relwidth=1, relheight=1)
        card = tk.Frame(ov, bg=GLASS, highlightbackground="#e0556a", highlightthickness=2)
        card.place(relx=0.5, rely=0.5, anchor="center", width=540, height=360)
        cv = tk.Canvas(card, width=96, height=96, bg=GLASS, highlightthickness=0)
        cv.pack(pady=(26, 6))
        cv.create_oval(14, 14, 82, 82, outline="#e0556a", width=4)
        cv.create_line(36, 36, 60, 60, fill="#e0556a", width=5, capstyle="round")
        cv.create_line(60, 36, 36, 60, fill="#e0556a", width=5, capstyle="round")
        tk.Label(card, text="Erro %s" % code, bg=GLASS, fg="#ff9db0",
                 font=("Consolas", 20, "bold")).pack()
        tk.Label(card, text=title, bg=GLASS, fg=TXT, font=("Segoe UI", 13, "bold")).pack(pady=(4, 0))
        tk.Label(card, text=basic, bg=GLASS, fg=SUB, font=("Segoe UI", 10),
                 wraplength=460, justify="center").pack(pady=(6, 0))
        rep = tk.Label(card, text="", bg=GLASS, fg=MUTE, font=("Segoe UI", 8))
        rep.pack(pady=(10, 0))
        bf = ttk.Frame(card, style="Card.TFrame"); bf.pack(pady=(14, 0))

        def close():
            try:
                ov.destroy()
            except Exception:
                pass
        if action_label and action:
            ttk.Button(bf, text=action_label, style="Dl.TButton",
                       command=lambda: (close(), action())).pack(side="left", padx=6)
        ttk.Button(bf, text="Fechar", style="Soft.TButton", command=close).pack(side="left", padx=6)

        # relatorio automatico (salva local; envia ao GitHub se habilitado)
        def send():
            num = telemetry.report(code, title, detail)
            self.after(0, lambda: rep.config(
                text=("relatorio enviado (#%s)" % num) if num else "relatorio salvo localmente"))
        rep.config(text="enviando relatorio...")
        threading.Thread(target=send, daemon=True).start()

    def _download(self):
        u = self._cur()
        if not u:
            self._error("E110")
            return
        if u.startswith("SAMSUNG|"):
            _, model, region, imei, fw = u.split("|", 4)
            self._samsung_download(model, region, imei, fw)
            return
        name = u.split("?")[0].rstrip("/").split("/")[-1] or "firmware.zip"
        dest = filedialog.asksaveasfilename(
            title=self.t("download"), initialfile=name,
            defaultextension=os.path.splitext(name)[1] or ".zip",
            filetypes=[("Firmware", "*.zip *.ozip *.ofp *.tar *.md5 *.*"), ("Todos", "*.*")])
        if not dest:
            return
        if not self._dl_begin(os.path.basename(dest)):
            return

        def prog(done, total, speed):
            self._dl_set(done, total, speed)

        def note(msg):
            self.after(0, lambda: (self._dl_busy and getattr(self, "dl_info", None)
                                   and self.dl_info.config(text=msg)))

        def work():
            try:
                downloader.download(u, dest, progress=prog, cancel=lambda: self._dl_flag["v"], note=note)
            except downloader.Cancelled:
                self.after(0, lambda: self._dl_end("Download cancelado"))
                return
            except downloader.HotlinkBlocked as e:
                det = "url=%s | %s" % (u, e)
                self.after(0, lambda: (self._dl_end(),
                    self._error("E100", det, action_label="Abrir no navegador",
                                action=lambda: webbrowser.open_new_tab(u))))
                return
            except downloader.SizeMismatch as e:
                det = "%s | %s" % (u, e)
                self.after(0, lambda: (self._dl_end(),
                    self._error("E101", det, action_label="Abrir no navegador",
                                action=lambda: webbrowser.open_new_tab(u))))
                return
            except Exception as e:
                det = "%s | %s" % (u, e)
                self.after(0, lambda: (self._dl_end(), self._error("E102", det)))
                return

            def done_ui():
                self._dl_end("Concluido: " + dest)
                if messagebox.askyesno("Pronto", "Download concluido:\n%s\n\nAbrir a pasta?" % dest):
                    try:
                        os.startfile(os.path.dirname(dest))
                    except Exception:
                        pass
            self.after(0, done_ui)
        threading.Thread(target=work, daemon=True).start()

    def _samsung_download(self, model, region, imei, fw):
        out_dir = filedialog.askdirectory(title="Pasta para salvar o firmware Samsung")
        if not out_dir:
            return
        if not self._dl_begin("Samsung %s (%s)" % (model, region)):
            return
        self.dl_info.config(text="consultando servidor FUS...")

        def prog(done, total, speed, phase):
            self._dl_set(done, total, speed,
                         "Baixando" if phase == "download" else "Descriptografando")

        def work(imei_try):
            try:
                path = samsung.download_decrypt(model, region, out_dir, fw=fw,
                                                progress=prog, cancel=lambda: self._dl_flag["v"],
                                                imei=imei_try)
            except samsung.Cancelled:
                self.after(0, lambda: self._dl_end("Download cancelado"))
                return
            except Exception as e:
                msg = str(e)
                # IMEI so e pedido quando necessario: 1a falha sem IMEI -> pergunta e repete
                if not imei_try:
                    self.after(0, lambda: self._samsung_ask_imei(model, work))
                    return
                det = "%s/%s %s | %s" % (model, region, fw, msg)
                self.after(0, lambda: (self._dl_end(), self._error("E200", det)))
                return

            def done_ui():
                self._dl_end("Concluido: " + path)
                if messagebox.askyesno("Pronto", "Firmware pronto:\n%s\n\nAbrir a pasta?" % path):
                    try:
                        os.startfile(os.path.dirname(path))
                    except Exception:
                        pass
            self.after(0, done_ui)
        threading.Thread(target=lambda: work(imei), daemon=True).start()

    def _samsung_ask_imei(self, model, work):
        # overlay que cobre a tela: so a mensagem, o campo de IMEI e cancelar.
        # Ao digitar os 15 digitos, prossegue automaticamente.
        if getattr(self, "_imei_ov", None):
            return
        ov = tk.Frame(self, bg=CARD); ov.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._imei_ov = ov
        card = tk.Frame(ov, bg=GLASS, highlightbackground=ACC_DL, highlightthickness=2)
        card.place(relx=0.5, rely=0.5, anchor="center", width=560, height=320)
        tk.Label(card, text="\U0001F4F1  IMEI necessario", bg=GLASS, fg=TXT,
                 font=("Segoe UI", 17, "bold")).pack(pady=(30, 6))
        tk.Label(card, text="Para o modelo %s e preciso o numero de IMEI\npara continuar o download."
                 % model, bg=GLASS, fg="#ffd98a", font=("Segoe UI", 11), justify="center").pack()
        ent = ttk.Entry(card, font=("Consolas", 16), justify="center")
        ent.pack(fill="x", padx=60, pady=(24, 6)); ent.focus_set()
        hint = tk.Label(card, text="digite os 15 digitos do IMEI", bg=GLASS, fg=MUTE,
                        font=("Segoe UI", 9)); hint.pack()

        def close():
            try:
                ov.destroy()
            except Exception:
                pass
            self._imei_ov = None

        def proceed():
            digits = re.sub(r"\D", "", ent.get())
            if len(digits) >= 15:
                imei = digits[:15]
                close()
                self.dl_info.config(text="consultando com IMEI...")
                threading.Thread(target=lambda: work(imei), daemon=True).start()
            else:
                hint.config(text="%d/15 digitos" % len(digits))
        ent.bind("<KeyRelease>", lambda e: proceed())
        ent.bind("<Return>", lambda e: proceed())
        ttk.Button(card, text="Cancelar", style="Soft.TButton",
                   command=lambda: (close(), self._dl_end("Cancelado: IMEI necessario"))
                   ).pack(pady=(22, 0))

    # ---------- update do app ----------
    def _check_update(self, manual=False):
        if manual:
            self._set_status("...")
        def work():
            info = updater.check_update()
            self.after(0, lambda: self._on_upd(info, manual))
        threading.Thread(target=work, daemon=True).start()

    def _on_upd(self, info, manual):
        if info.get("error"):
            # falha de rede: NAO bloqueia o app (fail-open), so avisa se foi manual
            if manual:
                self._set_status("Update: " + info["error"])
            return
        if info.get("_newer"):
            self._set_status(self.t("new_version", info.get("version")))
            self._force_update_gate(info)        # OBRIGATORIO: trava o app
        elif manual:
            self._set_status(self.t("up_to_date", updater.APP_VERSION))

    def _force_update_gate(self, info):
        g = getattr(self, "_gate", None)
        if g is not None and g.winfo_exists():
            return
        win = tk.Toplevel(self); self._gate = win
        win.title("Atualizacao obrigatoria"); win.geometry("600x430"); win.configure(bg=CARD)
        win.transient(self); win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", lambda: None)   # nao deixa fechar no X
        tk.Label(win, text="⬆  " + ({"pt": "Atualizacao obrigatoria", "es": "Actualizacion obligatoria"}
                 .get(self.lang, "Mandatory update")), bg=CARD, fg=TXT,
                 font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=18, pady=(18, 2))
        tk.Label(win, text="v%s   →   v%s" % (updater.APP_VERSION, info.get("version")),
                 bg=CARD, fg=SUB, font=("Segoe UI", 10)).pack(anchor="w", padx=18)
        tk.Label(win, text=({"pt": "Para continuar usando o Download Firm, instale a atualizacao.",
                             "es": "Para seguir usando Download Firm, instala la actualizacion."}
                 .get(self.lang, "To keep using Download Firm, install the update.")),
                 bg=CARD, fg="#ffd98a", font=("Segoe UI", 10)).pack(anchor="w", padx=18, pady=(8, 0))
        notes = tk.Text(win, height=8, wrap="word", bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                        highlightbackground=BORDER, padx=8, pady=6)
        notes.pack(fill="both", expand=True, padx=18, pady=10)
        notes.insert("1.0", info.get("notes") or ""); notes.config(state="disabled")
        bar = ttk.Progressbar(win, mode="determinate", maximum=100)
        stt = tk.Label(win, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 8))
        bf = ttk.Frame(win, style="Card.TFrame"); bf.pack(fill="x", padx=18, pady=(0, 14))

        def start():
            bdl.config(state="disabled"); bx.config(state="disabled")
            bar.pack(fill="x", padx=18); stt.pack(anchor="w", padx=18)
            stt.config(text="baixando e verificando SHA-256...")

            def prog(done, total):
                pct = (done * 100 / total) if total else 0
                self.after(0, lambda: (bar.config(value=pct),
                           stt.config(text="%.1f MB%s" % (done / 1e6,
                                      (" / %.1f MB" % (total / 1e6)) if total else ""))))

            def work():
                try:
                    path = updater.download_update(info, prog)
                except Exception as e:
                    self.after(0, lambda: (stt.config(text="Falhou: %s" % e),
                               bdl.config(state="normal"), bx.config(state="normal")))
                    return

                def done_ui():
                    if getattr(sys, "frozen", False) and path.lower().endswith(".exe") and \
                            info.get("type", "replace") == "replace":
                        updater.apply_update(path, sys.executable); self.destroy()
                    else:
                        messagebox.showinfo("Update", "Baixado e verificado:\n%s" % path)
                        try:
                            os.startfile(os.path.dirname(path))
                        except Exception:
                            pass
                self.after(0, done_ui)
            threading.Thread(target=work, daemon=True).start()

        bdl = ttk.Button(bf, text="⬇ Baixar e atualizar agora", style="Dl.TButton", command=start)
        bdl.pack(side="left")
        bx = ttk.Button(bf, text="Sair", style="Soft.TButton", command=self.destroy)
        bx.pack(side="left", padx=8)
        win.update_idletasks()
        try:
            win.grab_set()                 # modal: trava a janela principal
        except tk.TclError:
            pass

    def _update_dialog(self, info):
        win = tk.Toplevel(self); win.title("Update"); win.geometry("560x380"); win.configure(bg=CARD)
        tk.Label(win, text="⬆  v%s" % info.get("version"), bg=CARD, fg=TXT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", padx=14, pady=(14, 2))
        tk.Label(win, text="atual: v%s" % updater.APP_VERSION, bg=CARD, fg=SUB,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=14)
        notes = tk.Text(win, height=10, wrap="word", bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                        highlightbackground=BORDER, padx=8, pady=6)
        notes.pack(fill="both", expand=True, padx=14, pady=10)
        notes.insert("1.0", info.get("notes") or ""); notes.config(state="disabled")
        tk.Label(win, text="Verificado por SHA-256 antes de instalar.", bg=CARD, fg=MUTE,
                 font=("Segoe UI", 8)).pack(anchor="w", padx=14)
        bf = ttk.Frame(win, style="Card.TFrame"); bf.pack(fill="x", padx=14, pady=(4, 12))
        ttk.Button(bf, text="⬇ " + self.t("download"), style="Dl.TButton",
                   command=lambda: (win.destroy(), self._do_update(info))).pack(side="left")
        ttk.Button(bf, text="x", style="Soft.TButton", command=win.destroy).pack(side="left", padx=8)

    def _do_update(self, info):
        prog = tk.Toplevel(self); prog.title("Update"); prog.geometry("460x140"); prog.configure(bg=CARD)
        lbl = tk.Label(prog, text="...", bg=CARD, fg=TXT, font=("Segoe UI", 11))
        lbl.pack(anchor="w", padx=16, pady=(18, 6))
        bar = ttk.Progressbar(prog, mode="determinate", maximum=100); bar.pack(fill="x", padx=16)

        def progress(done, total):
            pct = (done * 100 / total) if total else 0
            self.after(0, lambda: (bar.config(value=pct),
                                   lbl.config(text="%.1f MB%s" % (done / 1e6,
                                              (" / %.1f MB" % (total / 1e6)) if total else ""))))

        def work():
            try:
                path = updater.download_update(info, progress)
            except Exception as e:
                self.after(0, lambda: (prog.destroy(), messagebox.showerror("Update", "Falhou:\n%s" % e)))
                return

            def done_ui():
                prog.destroy()
                if getattr(sys, "frozen", False) and path.lower().endswith(".exe") and info.get("type", "replace") == "replace":
                    updater.apply_update(path, sys.executable); self.destroy()
                else:
                    messagebox.showinfo("Update", "Baixado e verificado:\n%s" % path)
                    try:
                        os.startfile(os.path.dirname(path))
                    except Exception:
                        pass
            self.after(0, done_ui)
        threading.Thread(target=work, daemon=True).start()

    # ---------- tela de carregamento ----------
    def _show_loader(self):
        hj = getattr(self, "_hide_job", None)
        if hj:
            try:
                self.after_cancel(hj)
            except Exception:
                pass
            self._hide_job = None
        if getattr(self, "_overlay", None):
            self._loader_t0 = time.time(); self._loading = True
            return
        ov = tk.Frame(self, bg=CARD); ov.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._overlay = ov
        card = tk.Frame(ov, bg=GLASS, highlightbackground=ACC_DL, highlightthickness=2)
        card.place(relx=0.5, rely=0.5, anchor="center", width=560, height=380)
        self._cv = tk.Canvas(card, width=190, height=190, bg=GLASS, highlightthickness=0)
        self._cv.pack(pady=(26, 4))
        tk.Label(card, text="\U0001FA79  " + self.t("loader_title"), bg=GLASS, fg=TXT,
                 font=("Segoe UI", 16, "bold")).pack()
        self._lphrase = tk.Label(card, text="", bg=GLASS, fg="#ffd98a", font=("Segoe UI", 12, "italic"),
                                 wraplength=480, justify="center")
        self._lphrase.pack(pady=(12, 0))
        tk.Label(card, text=self.t("loader_sub"), bg=GLASS, fg=MUTE, font=("Segoe UI", 9)).pack(pady=(16, 0))
        self._phrase_label = self._lphrase
        self._anim_scale = 1.0
        self._loading = True; self._loader_t0 = time.time(); self._angle = 0; self._scan = 0; self._scandir = 1
        self._next_phrase(); self._animate()

    def _animate(self):
        if not getattr(self, "_loading", False) or not getattr(self, "_cv", None):
            return
        c = self._cv; c.delete("all")
        try:
            w = int(c["width"]); h = int(c["height"])
        except Exception:
            w = h = 190
        cx, cy = w / 2.0, h / 2.0
        s = getattr(self, "_anim_scale", 1.0)
        c.create_rectangle(cx - 30 * s, cy - 52 * s, cx + 30 * s, cy + 52 * s,
                           outline="#8a7bff", width=3, fill="#201d44")
        c.create_rectangle(cx - 24 * s, cy - 42 * s, cx + 24 * s, cy + 40 * s,
                           outline="#4b86e0", width=1, fill="#14122f")
        c.create_oval(cx - 4 * s, cy + 44 * s, cx + 4 * s, cy + 50 * s, outline="#8a7bff")
        y = (cy - 42 * s) + (self._scan / 100.0) * 82 * s
        c.create_line(cx - 24 * s, y, cx + 24 * s, y, fill="#49e3a5", width=2)
        self._scan += self._scandir * 5
        if self._scan >= 100 or self._scan <= 0:
            self._scandir *= -1; self._scan = max(0, min(100, self._scan))
        for k in range(14):
            ang = self._angle + k * (360 / 14)
            x1 = cx + 62 * s * math.cos(math.radians(ang)); y1 = cy + 62 * s * math.sin(math.radians(ang))
            x2 = cx + 76 * s * math.cos(math.radians(ang)); y2 = cy + 76 * s * math.sin(math.radians(ang))
            tt = k / 14.0
            col = _hex((int(75 + 110 * tt), int(90 - 40 * tt), int(230 - 100 * tt)))
            c.create_line(x1, y1, x2, y2, fill=col, width=4, capstyle="round")
        self._angle = (self._angle + 9) % 360
        self.after(55, self._animate)

    def _next_phrase(self):
        if not getattr(self, "_loading", False):
            return
        lbl = getattr(self, "_phrase_label", None)
        if lbl is not None:
            ph = PHRASES.get(self.lang, PHRASES["en"])
            lbl.config(text='%s  "%s"' % (random.choice(ICONS), random.choice(ph)))
        self._phrase_job = self.after(2600, self._next_phrase)

    def _hide_loader(self):
        if not getattr(self, "_overlay", None):
            return
        elapsed = (time.time() - getattr(self, "_loader_t0", 0)) * 1000
        rem = int(max(0, 1800 - elapsed))
        self._hide_job = self.after(rem, self._really_hide) if rem > 0 else self._really_hide()

    def _really_hide(self):
        self._loading = False
        job = getattr(self, "_phrase_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        ov = getattr(self, "_overlay", None)
        if ov:
            ov.destroy(); self._overlay = None; self._cv = None

    # ---------- modo manual (Realme) ----------
    def _manual(self):
        win = tk.Toplevel(self); win.title("Manual"); win.geometry("680x260"); win.configure(bg=CARD)
        tk.Label(win, text="Realme: cole o nome do pacote/arquivo (RMX...):", bg=CARD, fg=TXT).pack(anchor="w", padx=10, pady=(10, 4))
        e = ttk.Entry(win); e.pack(fill="x", padx=10)
        out = tk.Listbox(win, bg=FIELD, fg=TXT, bd=0, highlightthickness=1, highlightbackground=BORDER,
                         selectbackground=ACC_DL, selectforeground="#fff", font=("Consolas", 9))
        out.pack(fill="both", expand=True, padx=10, pady=8)

        def gen():
            out.delete(0, "end")
            cs = resolve_package(e.get())
            for c in cs:
                out.insert("end", c)
            if not cs:
                out.insert("end", "Nao consegui montar (codename RMXxxxx + versao + timestamp).")

        def use():
            urls = [out.get(i) for i in range(out.size()) if out.get(i).startswith("http")]
            if urls:
                self._set_cands(urls); win.destroy()
        bf = ttk.Frame(win, style="Card.TFrame"); bf.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bf, text="⚙ Gerar", style="Dl.TButton", command=gen).pack(side="left")
        ttk.Button(bf, text="✔ Usar", style="Copy.TButton", command=use).pack(side="left", padx=8)


if __name__ == "__main__":
    App().mainloop()
