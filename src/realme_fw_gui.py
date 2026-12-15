#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RealmeFW GUI - selecione modelo e versao, copie/abra o link oficial.
Tema vidro em tons azul -> roxo -> rosa. So biblioteca padrao (Python 3)."""

import os, sys, json, re, html, math, random, time, threading, webbrowser
import urllib.request, urllib.error
import tkinter as tk
from tkinter import ttk, messagebox
import updater

BASE = "https://realmefirmware.com"
INDEX = BASE + "/realme-firmware-by-models/"
CDN = "https://rms01.realme.net/sw/"
UA = "RealmeFW/1.0 (+firmware link resolver; single-user)"
LABELS = ["Device", "Codename", "Region", "Version", "System",
          "Android", "Size", "Type", "Release Date", "Package Name"]
BLOCK = {"usb-driver", "terms-and-conditions", "privacy-policy", "disclaimer",
         "about-us", "realme-laptops-drivers", "realme-firmware-by-models",
         "find-realme-models", "contact-us", "contact", "home"}
FWD = "https://firmwaredrive.com"
# NOSSO espelho (abrir este repo no GitHub). O app sempre tenta o nosso 1o,
# depois a fonte original, e por fim a copia local embutida.
OUR_REPO = "https://raw.githubusercontent.com/downloadfirm-crypto/realmefw/main/"
CSV_URL = "https://raw.githubusercontent.com/Technical-Mishra-XD/ONLINE-SOLUTION/refs/heads/main/realme.csv"
CSV_SOURCES = [OUR_REPO + "catalogs/realme_official.csv", CSV_URL]
CATALOG_SOURCES = [OUR_REPO + "catalogs/catalog.json"]


def appdir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

CATALOG = os.path.join(appdir(), "catalog.json")
CSV_CACHE = os.path.join(appdir(), "official_links.csv")


# ============================ dados ============================
def fetch(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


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


def load_catalog():
    if os.path.exists(CATALOG):
        with open(CATALOG, encoding="utf-8") as f:
            return json.load(f)
    return build_catalog()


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
    info["page"] = url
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
        stamps.append("20" + timestamp)
        stamps.append(timestamp + "00")
        stamps.append(timestamp)
    else:
        stamps.append(timestamp + "0" * (16 - len(timestamp)) if len(timestamp) < 16 else timestamp)
        stamps.append(timestamp)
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
    if force and os.path.exists(CSV_CACHE):
        try:
            os.remove(CSV_CACHE)
        except OSError:
            pass
    if os.path.exists(CSV_CACHE):
        with open(CSV_CACHE, encoding="utf-8", errors="replace") as f:
            return f.read()
    data = None
    for src in CSV_SOURCES:                      # nosso espelho -> fonte original
        try:
            d = fetch(src)
            if d and "," in d:
                data = d
                break
        except Exception:
            continue
    if data is None:
        raise RuntimeError("catalogo oficial indisponivel em todas as fontes")
    try:
        with open(CSV_CACHE, "w", encoding="utf-8") as f:
            f.write(data)
    except OSError:
        pass
    return data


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
        rows.append({"version": m.group(1) if m else fname,
                     "file": fname, "region": region, "url": url})
    best = {}
    for r in rows:
        v = r["version"]
        if v not in best or ("export" in r["file"].lower() and "export" not in best[v]["file"].lower()):
            best[v] = r
    return list(best.values())


# ============================ tema ============================
C_TOP = (16, 20, 60)      # azul profundo
C_MID = (74, 32, 120)     # roxo
C_BOT = (170, 48, 120)    # rosa
CARD = "#1b1a38"
GLASS = "#232147"
FIELD = "#2b2a52"
TXT = "#eceaff"
SUB = "#b9b4e6"
BORDER = "#4b3f86"
OK = "#49e3a5"            # oficial verificado
WARN = "#ffcf6b"          # tentativa
MUTE = "#8b86b8"          # sem link
ACC_DL = "#6c5ce7"        # roxo
ACC_OP = "#d14bd4"        # rosa
ACC_CP = "#4b86e0"        # azul
ACC_SOFT = "#39356d"


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


# frases "sem pe nem cabeca" de cliente de assistencia tecnica
PHRASES = [
    "Caiu na privada mas foi so um segundinho, da pra salvar?",
    "Nao molhou nao, so caiu dentro da piscina.",
    "Tava carregando e explodiu sozinho, eu nem tava usando.",
    "A tela quebrou sozinha dentro do bolso, juro.",
    "Formata ai mas nao apaga minhas fotos nem o whatsapp.",
    "O carregador e de outro celular mas sempre funcionou.",
    "So esquenta quando eu falo com a minha sogra.",
    "Coloquei no arroz mas acho que botei pouco arroz.",
    "Meu neto mexeu e agora so abre de cabeca pra baixo.",
    "Bateu numa pedra mas a culpa com certeza e da bateria.",
    "Faz um precinho que eu indico pra loja toda.",
    "Pode ser rapido? vim de longe e preciso dele agora.",
    "Deixei no sol pra secar depois que caiu na chuva.",
    "O moco disse que e virus de corrente do whatsapp.",
    "Meu filho jogou no chao de proposito sem querer.",
    "Antes funcionava, so da problema depois que eu mexo.",
    "Comprei na feira e veio com a conta de outra pessoa.",
    "A bateria vicia? entao boto no congelador de vez em quando.",
    "Sumiu da mesa sozinho, acho que foi a atualizacao.",
    "Nao sei a senha, mas o aparelho e meu, pode confiar.",
]
ICONS = ["\U0001F527", "\U0001F4F1", "\U0001F50B", "⚡", "\U0001F4A7",
         "\U0001F9F0", "\U0001F50C", "\U0001FA79", "\U0001F6E0", "\U0001F4F6"]


# ============================ GUI ============================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("RealmeFW  v%s  -  Firmwares (link oficial)" % updater.APP_VERSION)
        self.geometry("960x680")
        self.minsize(860, 600)
        try:
            self.attributes("-alpha", 0.975)
        except tk.TclError:
            pass
        self.catalog = []
        self.filtered = []
        self.current = None
        self.builds = []
        self._win = None
        self._load_job = None
        self._style()
        self._build()
        self.after(80, self._load_catalog_async)
        self.after(2500, lambda: self._check_update(manual=False))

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
        st.configure("Glass.TFrame", background=GLASS)
        st.configure("Card.TFrame", background=CARD)
        st.configure("TLabel", background=GLASS, foreground=TXT)
        st.configure("Card.TLabel", background=CARD, foreground=TXT)
        st.configure("Title.TLabel", background=CARD, foreground="#ffffff", font=(fam, 16, "bold"))
        st.configure("Sub.TLabel", background=CARD, foreground=SUB, font=(fam, 9))
        st.configure("Head.TLabel", background=GLASS, foreground=SUB, font=(fam, 9, "bold"))
        st.configure("TEntry", fieldbackground=FIELD, foreground=TXT, insertcolor=TXT,
                     bordercolor=BORDER, padding=6)
        st.configure("TPanedwindow", background=GLASS)
        st.configure("Sash", background=BORDER, gripcount=0)

        def mkbtn(name, bg, hover):
            st.configure(name, background=bg, foreground="#ffffff", borderwidth=0,
                         focusthickness=0, padding=(12, 9), font=(fam, 10, "bold"))
            st.map(name, background=[("active", hover), ("pressed", hover)],
                   foreground=[("disabled", SUB)])
        mkbtn("Dl.TButton", ACC_DL, "#8a7bff")
        mkbtn("Open.TButton", ACC_OP, "#ea68ec")
        mkbtn("Copy.TButton", ACC_CP, "#6ea6f2")
        mkbtn("Soft.TButton", ACC_SOFT, "#4a4588")

    # ---------- layout ----------
    def _build(self):
        self.bg = tk.Canvas(self, highlightthickness=0, bd=0)
        self.bg.pack(fill="both", expand=True)
        self.bg.bind("<Configure>", self._on_resize)

        root = ttk.Frame(self.bg, style="Glass.TFrame", padding=0)
        self._win = self.bg.create_window(16, 16, anchor="nw", window=root)

        # cabecalho (card)
        header = ttk.Frame(root, style="Card.TFrame", padding=(16, 12))
        header.pack(fill="x")
        ttk.Label(header, text="◆  RealmeFW", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="link oficial da Realme  •  azul · roxo · rosa",
                  style="Sub.TLabel").pack(side="left", padx=12)
        ttk.Button(header, text="☰ Manual", style="Soft.TButton",
                   command=self._manual).pack(side="right")
        ttk.Button(header, text="⟳ Listas", style="Soft.TButton",
                   command=self._update_async).pack(side="right", padx=8)
        self.btn_upd = ttk.Button(header, text="⬆ Buscar update", style="Soft.TButton",
                                  command=lambda: self._check_update(manual=True))
        self.btn_upd.pack(side="right", padx=(0, 8))

        # busca
        sb = ttk.Frame(root, style="Glass.TFrame", padding=(2, 10))
        sb.pack(fill="x")
        ttk.Label(sb, text="⌕", style="Head.TLabel", font=("Segoe UI", 13)).pack(side="left", padx=(4, 4))
        self.q = ttk.Entry(sb)
        self.q.pack(side="left", fill="x", expand=True)
        self.q.bind("<KeyRelease>", lambda e: self._filter())
        self.q.insert(0, "")

        # corpo: modelos | (versoes/detalhes)
        body = ttk.Frame(root, style="Glass.TFrame")
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body, style="Glass.TFrame")
        left.pack(side="left", fill="y")
        ttk.Label(left, text="MODELOS", style="Head.TLabel").pack(anchor="w", pady=(2, 4))
        self.lst = tk.Listbox(left, width=26, activestyle="none", exportselection=False,
                              bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                              highlightbackground=BORDER, selectbackground=ACC_DL,
                              selectforeground="#ffffff", font=("Segoe UI", 10))
        self.lst.pack(fill="y", expand=True)
        self.lst.bind("<<ListboxSelect>>", self._on_model_select)

        right = ttk.Panedwindow(body, orient="vertical")
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))

        vfr = ttk.Frame(right, style="Glass.TFrame")
        ttk.Label(vfr, text="VERSOES  (clique para ver os links)", style="Head.TLabel").pack(anchor="w", pady=(0, 4))
        self.vers = tk.Listbox(vfr, activestyle="none", exportselection=False,
                               bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                               highlightbackground=BORDER, selectbackground="#352f68",
                               selectforeground="#ffffff", font=("Consolas", 11), height=10)
        self.vers.pack(fill="both", expand=True)
        self.vers.bind("<<ListboxSelect>>", lambda e: self._show_selected())
        right.add(vfr, weight=3)

        dfr = ttk.Frame(right, style="Glass.TFrame")
        ttk.Label(dfr, text="DETALHES", style="Head.TLabel").pack(anchor="w")
        self.detail = tk.Text(dfr, height=5, wrap="word", bg=CARD, fg=SUB, bd=0,
                              highlightthickness=1, highlightbackground=BORDER,
                              font=("Consolas", 9), padx=8, pady=6)
        self.detail.configure(state="disabled")
        self.detail.pack(fill="both", expand=True, pady=(4, 0))
        right.add(dfr, weight=1)

        # painel de links
        lp = ttk.Frame(root, style="Card.TFrame", padding=(12, 10))
        lp.pack(fill="x", pady=(10, 0))
        ttk.Label(lp, text="LINKS PARA COPIAR / BAIXAR", style="Sub.TLabel").pack(anchor="w")
        self.cand = tk.Listbox(lp, height=3, activestyle="none", exportselection=False,
                               bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                               highlightbackground=BORDER, selectbackground=ACC_DL,
                               selectforeground="#ffffff", font=("Consolas", 9))
        self.cand.pack(fill="x", pady=(4, 6))
        self.cand.bind("<<ListboxSelect>>", lambda e: self._sync_link())
        self.link = ttk.Entry(lp)
        self.link.pack(fill="x")
        row = ttk.Frame(lp, style="Card.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="⬇  Baixar", style="Dl.TButton", command=self._download).pack(side="left")
        ttk.Button(row, text="↗  Abrir", style="Open.TButton", command=self._open).pack(side="left", padx=8)
        ttk.Button(row, text="⧉  Copiar", style="Copy.TButton", command=self._copy).pack(side="left")

        self.status = tk.Label(self, text="", anchor="w", bg=CARD, fg=SUB,
                               font=("Segoe UI", 9), padx=10, pady=4)
        self.status.pack(fill="x", side="bottom")

    def _on_resize(self, e):
        self._draw_gradient(e.width, e.height)
        if self._win:
            self.bg.coords(self._win, 16, 16)
            self.bg.itemconfig(self._win, width=max(e.width - 32, 100), height=max(e.height - 32, 100))

    def _draw_gradient(self, w, h):
        c = self.bg
        c.delete("grad")
        if w < 4 or h < 4:
            return
        for y in range(0, h, 2):
            t = y / max(h - 1, 1)
            if t < 0.5:
                t2, a, b = t / 0.5, C_TOP, C_MID
            else:
                t2, a, b = (t - 0.5) / 0.5, C_MID, C_BOT
            col = _hex(tuple(int(a[i] + (b[i] - a[i]) * t2) for i in range(3)))
            c.create_line(0, y, w, y + 2, fill=col, tags="grad")
        c.tag_lower("grad")

    # ---------- status ----------
    def _set_status(self, t):
        self.status.config(text=t)

    # ---------- catalogo ----------
    def _load_catalog_async(self):
        self._set_status("Carregando catalogo...")
        threading.Thread(target=self._load_catalog, daemon=True).start()

    def _load_catalog(self):
        try:
            self.catalog = load_catalog()
            self.after(0, self._filter)
            self.after(0, lambda: self._set_status("%d modelos. Selecione um para ver as versoes." % len(self.catalog)))
        except Exception as e:
            self.after(0, lambda: self._set_status("Erro ao carregar catalogo: %s" % e))

    def _update_async(self):
        self._set_status("Atualizando listas...")

        def work():
            try:
                self.catalog = build_catalog()
                try:
                    load_official_csv(force=True)
                except Exception:
                    pass
                self.after(0, self._filter)
                self.after(0, lambda: self._set_status("Atualizado: %d modelos + catalogo oficial." % len(self.catalog)))
            except Exception as e:
                self.after(0, lambda: self._set_status("Erro: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _filter(self):
        term = self.q.get().strip().lower()
        self.filtered = [d for d in self.catalog
                         if not term or term in d["name"].lower() or term in d["slug"].lower()]
        self.lst.delete(0, "end")
        for d in self.filtered[:400]:
            self.lst.insert("end", "  " + d["name"])

    # ---------- selecao de modelo (auto) ----------
    def _on_model_select(self, e=None):
        if self._load_job:
            self.after_cancel(self._load_job)
        self._load_job = self.after(250, self._load_device_async)

    def _load_device_async(self):
        self._load_job = None
        sel = self.lst.curselection()
        if not sel:
            return
        dev = self.filtered[sel[0]]
        self._set_status("Lendo %s ..." % dev["name"])
        self.vers.delete(0, "end")
        self._set_cands([])
        self._show_loader()

        def work():
            try:
                info = parse_device(dev["url"])
                self.after(0, lambda: self._fill_device(dev, info))
            except Exception as e:
                self.after(0, self._hide_loader)
                self.after(0, lambda: self._set_status("Erro: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _fill_device(self, dev, info):
        self.current = info
        links = info.get("links") or []
        pkg = info.get("Package Name") or ""
        self.builds = [{
            "version": info.get("Version") or "?", "type": info.get("Type") or "",
            "size": info.get("Size") or "", "file": (pkg + ".zip") if pkg else "",
            "region": "", "url": links[0] if links else None, "cands": links,
            "exact": bool(links), "verified": False, "src": "oficial",
        }]
        self._refresh_builds(select=0)
        self._set_status("Lido %s. Buscando versoes e links oficiais..." % dev["name"])
        cod = info.get("Codename")
        if cod:
            threading.Thread(target=self._discover, args=(cod,), daemon=True).start()
        else:
            self._hide_loader()

    def _discover(self, codename):
        official, files = [], []
        try:
            official = official_builds(codename)
        except Exception:
            pass
        try:
            files, _ = fwd_versions(codename)
        except Exception:
            pass

        def apply():
            have = {b["version"] for b in self.builds}
            for r in official:
                v = r["version"]
                if v in have:
                    for b in self.builds:
                        if b["version"] == v:
                            b.update(url=r["url"], cands=[r["url"]], exact=True,
                                     verified=True, region=r["region"], file=b["file"] or r["file"])
                else:
                    self.builds.append({"version": v, "type": "", "size": "", "file": r["file"],
                                        "region": r["region"], "url": r["url"], "cands": [r["url"]],
                                        "exact": True, "verified": True, "src": "csv"})
                    have.add(v)
            for f in files:
                version, ts = parse_fname(f, codename)
                if version in have:
                    for b in self.builds:
                        if b["version"] == version and not b["file"]:
                            b["file"] = f
                    continue
                urls = resolve_package(f) if ts else []
                self.builds.append({"version": version, "type": "", "size": "", "file": f,
                                    "region": "", "url": (urls[0] if urls else None), "cands": urls,
                                    "exact": False, "verified": False, "src": "repo"})
                have.add(version)
            self.builds.sort(key=lambda b: b["version"], reverse=True)
            self._refresh_builds(select=0)
            nv = sum(1 for b in self.builds if b.get("verified"))
            self._hide_loader()
            self._set_status("%d versao(oes)  •  %d com link OFICIAL verificado." % (len(self.builds), nv))
        self.after(0, apply)

    # ---------- render versoes ----------
    @staticmethod
    def _tag(b):
        if b.get("verified"):
            return "oficial OK", OK
        if b["url"] and b["exact"]:
            return "oficial", OK
        if b["url"]:
            return "tentativa", WARN
        return "sem link", MUTE

    def _refresh_builds(self, select=None):
        self.vers.delete(0, "end")
        for idx, b in enumerate(self.builds):
            tag, col = self._tag(b)
            extra = ("  " + b["type"]) if b.get("type") else ""
            self.vers.insert("end", f"  {b['version']:<12}  [{tag}]{extra}")
            self.vers.itemconfig(idx, foreground=col)
        # altura ajustavel a quantidade (entre 6 e 20)
        self.vers.config(height=min(max(len(self.builds), 6), 20))
        if select is not None and self.builds:
            self.vers.selection_clear(0, "end")
            self.vers.selection_set(select)
            self._show_selected()

    def _show_selected(self):
        s = self.vers.curselection()
        if not s or not self.builds:
            return
        b = self.builds[s[0]]
        info = self.current or {}
        self.detail.config(state="normal"); self.detail.delete("1.0", "end")
        if b.get("verified"):
            self.detail.insert("end", f"Versao: {b['version']}    Arquivo: {b['file']}\n")
            if b.get("region"):
                self.detail.insert("end", f"Regioes: {b['region']}\n")
            self.detail.insert("end", "LINK OFICIAL VERIFICADO - pode baixar.")
        elif b["src"] == "oficial":
            self.detail.insert("end", "  ".join(f"{lab}: {info[lab]}" for lab in LABELS if info.get(lab)))
        elif b["url"]:
            self.detail.insert("end", f"Versao: {b['version']}    Arquivo: {b['file']}\n")
            self.detail.insert("end", "Links reconstruidos do nome (NAO verificados). Selecione um abaixo "
                                      "e teste; AccessDenied/404 = build nao publica no CDN oficial.")
        else:
            self.detail.insert("end", f"Versao: {b['version']}    Arquivo: {b['file']}\n")
            self.detail.insert("end", "Nome com data curta: sem como reconstruir a URL oficial.")
        self.detail.config(state="disabled")
        self._set_cands(b.get("cands") or ([b["url"]] if b.get("url") else []))

    # ---------- painel de links ----------
    def _set_cands(self, urls):
        self.cand.delete(0, "end")
        for u in urls:
            self.cand.insert("end", u)
        if urls:
            self.cand.selection_set(0)
        self._sync_link()

    def _sync_link(self):
        self.link.delete(0, "end")
        self.link.insert(0, self._current_url())

    def _current_url(self):
        s = self.cand.curselection()
        if s:
            return self.cand.get(s[0]).strip()
        if self.cand.size():
            return self.cand.get(0).strip()
        return ""

    def _copy(self):
        u = self._current_url()
        if u:
            self.clipboard_clear(); self.clipboard_append(u)
            self._set_status("Link copiado: " + u)

    def _open(self):
        u = self._current_url()
        if u:
            webbrowser.open_new_tab(u); self._set_status("Aberto no navegador: " + u)

    def _download(self):
        u = self._current_url()
        if u:
            webbrowser.open_new_tab(u); self._set_status("Download iniciado no navegador padrao: " + u)

    # ---------- atualizacao do app ----------
    def _check_update(self, manual=False):
        if manual:
            self._set_status("Verificando atualizacoes...")

        def work():
            info = updater.check_update()
            self.after(0, lambda: self._on_update_info(info, manual))
        threading.Thread(target=work, daemon=True).start()

    def _on_update_info(self, info, manual):
        if info.get("error"):
            if manual:
                self._set_status("Update: " + info["error"])
            return
        if info.get("_newer"):
            try:
                self.btn_upd.config(text="⬆ Atualizar! (v%s)" % info.get("version"))
            except Exception:
                pass
            self._set_status("Nova versao disponivel: v%s" % info.get("version"))
            if manual or True:
                self._update_dialog(info)
        elif manual:
            self._set_status("Voce ja esta na versao mais recente (v%s)." % updater.APP_VERSION)

    def _update_dialog(self, info):
        win = tk.Toplevel(self); win.title("Atualizacao disponivel"); win.geometry("560x380")
        win.configure(bg=CARD)
        tk.Label(win, text="⬆  Nova versao v%s" % info.get("version"), bg=CARD, fg=TXT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", padx=14, pady=(14, 2))
        tk.Label(win, text="Voce tem a v%s" % updater.APP_VERSION, bg=CARD, fg=SUB,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=14)
        notes = tk.Text(win, height=10, wrap="word", bg=FIELD, fg=TXT, bd=0,
                        highlightthickness=1, highlightbackground=BORDER, padx=8, pady=6)
        notes.pack(fill="both", expand=True, padx=14, pady=10)
        notes.insert("1.0", info.get("notes") or "Melhorias e correcoes.")
        notes.config(state="disabled")
        tk.Label(win, text="O download e verificado por SHA-256 antes de instalar.",
                 bg=CARD, fg=MUTE, font=("Segoe UI", 8)).pack(anchor="w", padx=14)
        bf = ttk.Frame(win, style="Card.TFrame"); bf.pack(fill="x", padx=14, pady=(4, 12))
        ttk.Button(bf, text="⬇ Baixar e instalar", style="Dl.TButton",
                   command=lambda: (win.destroy(), self._do_update(info))).pack(side="left")
        ttk.Button(bf, text="Agora nao", style="Soft.TButton", command=win.destroy).pack(side="left", padx=8)

    def _do_update(self, info):
        prog = tk.Toplevel(self); prog.title("Baixando atualizacao"); prog.geometry("460x150")
        prog.configure(bg=CARD)
        lbl = tk.Label(prog, text="Baixando...", bg=CARD, fg=TXT, font=("Segoe UI", 11))
        lbl.pack(anchor="w", padx=16, pady=(18, 6))
        bar = ttk.Progressbar(prog, mode="determinate", maximum=100)
        bar.pack(fill="x", padx=16)
        sub = tk.Label(prog, text="verificando integridade (SHA-256)...", bg=CARD, fg=MUTE,
                       font=("Segoe UI", 8))
        sub.pack(anchor="w", padx=16, pady=(6, 0))

        def progress(done, total):
            pct = (done * 100 / total) if total else 0
            self.after(0, lambda: (bar.config(value=pct),
                                   lbl.config(text="Baixando...  %.1f MB%s" %
                                              (done / 1e6, (" / %.1f MB" % (total / 1e6)) if total else ""))))

        def work():
            try:
                path = updater.download_update(info, progress)
            except Exception as e:
                self.after(0, lambda: (prog.destroy(),
                                       messagebox.showerror("Atualizacao", "Falhou:\n%s" % e)))
                return

            def done_ui():
                prog.destroy()
                if getattr(sys, "frozen", False) and path.lower().endswith(".exe") and \
                        (info.get("type", "replace") == "replace"):
                    updater.apply_update(path, sys.executable)
                    self.destroy()
                else:
                    messagebox.showinfo("Atualizacao",
                                        "Baixado e verificado:\n%s\n\nExecute para instalar." % path)
                    try:
                        os.startfile(os.path.dirname(path))
                    except Exception:
                        pass
            self.after(0, done_ui)
        threading.Thread(target=work, daemon=True).start()

    # ---------- tela de carregamento (tecnico) ----------
    def _show_loader(self):
        hj = getattr(self, "_hide_job", None)
        if hj:
            try:
                self.after_cancel(hj)
            except Exception:
                pass
            self._hide_job = None
        if getattr(self, "_overlay", None):
            self._loader_t0 = time.time()
            self._loading = True
            return
        ov = tk.Frame(self, bg=CARD)
        ov.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._overlay = ov
        card = tk.Frame(ov, bg=GLASS, highlightbackground=ACC_DL, highlightthickness=2)
        card.place(relx=0.5, rely=0.5, anchor="center", width=560, height=380)
        self._cv = tk.Canvas(card, width=190, height=190, bg=GLASS, highlightthickness=0)
        self._cv.pack(pady=(26, 4))
        self._ltitle = tk.Label(card, text="\U0001FA79  Diagnosticando o aparelho...",
                                bg=GLASS, fg=TXT, font=("Segoe UI", 16, "bold"))
        self._ltitle.pack()
        self._lphrase = tk.Label(card, text="", bg=GLASS, fg="#ffd98a",
                                 font=("Segoe UI", 12, "italic"), wraplength=480, justify="center")
        self._lphrase.pack(pady=(12, 0))
        self._lsub = tk.Label(card, text="montando todos os links possiveis...",
                              bg=GLASS, fg=MUTE, font=("Segoe UI", 9))
        self._lsub.pack(pady=(16, 0))
        self._loading = True
        self._loader_t0 = time.time()
        self._angle = 0
        self._scan = 0
        self._scandir = 1
        self._next_phrase()
        self._animate()

    def _animate(self):
        if not getattr(self, "_loading", False) or not getattr(self, "_cv", None):
            return
        c = self._cv
        c.delete("all")
        cx, cy = 95, 95
        # corpo do celular
        c.create_rectangle(cx - 30, cy - 52, cx + 30, cy + 52, outline="#8a7bff", width=3, fill="#201d44")
        c.create_rectangle(cx - 24, cy - 42, cx + 24, cy + 40, outline="#4b86e0", width=1, fill="#14122f")
        c.create_line(cx - 6, cy - 47, cx + 6, cy - 47, fill="#8a7bff", width=2)
        c.create_oval(cx - 4, cy + 44, cx + 4, cy + 50, outline="#8a7bff")
        # linha de scanner subindo/descendo
        y = (cy - 42) + (self._scan / 100.0) * 82
        c.create_line(cx - 24, y, cx + 24, y, fill="#49e3a5", width=2)
        c.create_oval(cx - 26, y - 2, cx - 22, y + 2, fill="#49e3a5", outline="")
        c.create_oval(cx + 22, y - 2, cx + 26, y + 2, fill="#49e3a5", outline="")
        self._scan += self._scandir * 5
        if self._scan >= 100 or self._scan <= 0:
            self._scandir *= -1
            self._scan = max(0, min(100, self._scan))
        # anel giratorio multicolorido (azul->roxo->rosa)
        for k in range(14):
            ang = self._angle + k * (360 / 14)
            r1, r2 = 62, 76
            x1 = cx + r1 * math.cos(math.radians(ang)); y1 = cy + r1 * math.sin(math.radians(ang))
            x2 = cx + r2 * math.cos(math.radians(ang)); y2 = cy + r2 * math.sin(math.radians(ang))
            t = k / 14.0
            col = _hex((int(75 + 110 * t), int(90 - 40 * t), int(230 - 100 * t)))
            c.create_line(x1, y1, x2, y2, fill=col, width=4, capstyle="round")
        self._angle = (self._angle + 9) % 360
        self.after(55, self._animate)

    def _next_phrase(self):
        if not getattr(self, "_loading", False):
            return
        txt = random.choice(PHRASES)
        ic = random.choice(ICONS)
        self._lphrase.config(text=f'{ic}  "{txt}"')
        self._phrase_job = self.after(2600, self._next_phrase)

    def _hide_loader(self):
        if not getattr(self, "_overlay", None):
            return
        elapsed = (time.time() - getattr(self, "_loader_t0", 0)) * 1000
        remaining = int(max(0, 2000 - elapsed))
        if remaining > 0:
            self._hide_job = self.after(remaining, self._really_hide)
        else:
            self._really_hide()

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
            ov.destroy()
            self._overlay = None
            self._cv = None

    # ---------- modo manual ----------
    def _manual(self):
        win = tk.Toplevel(self); win.title("Modo manual"); win.geometry("680x260")
        win.configure(bg=CARD)
        try:
            win.attributes("-alpha", 0.98)
        except tk.TclError:
            pass
        ttk.Label(win, text="Cole o nome do pacote ou do arquivo "
                  "(ex.: Realme_C63_RMX3939_EX_15_C.13_..._SPD.zip):",
                  style="Card.TLabel").pack(anchor="w", padx=10, pady=(10, 4))
        e = ttk.Entry(win); e.pack(fill="x", padx=10)
        out = tk.Listbox(win, bg=FIELD, fg=TXT, bd=0, highlightthickness=1,
                         highlightbackground=BORDER, selectbackground=ACC_DL,
                         selectforeground="#ffffff", font=("Consolas", 9))
        out.pack(fill="both", expand=True, padx=10, pady=8)

        def gen():
            out.delete(0, "end")
            cs = resolve_package(e.get())
            for c in cs:
                out.insert("end", c)
            if not cs:
                out.insert("end", "Nao consegui montar (preciso de codename RMXxxxx, versao e timestamp).")

        def use():
            s = out.curselection()
            if s and out.get(s[0]).startswith("http"):
                self._set_cands([out.get(i) for i in range(out.size()) if out.get(i).startswith("http")])
                idx = [i for i in range(out.size()) if out.get(i).startswith("http")].index(s[0])
                self.cand.selection_clear(0, "end"); self.cand.selection_set(idx); self._sync_link()
                win.destroy()
        bf = ttk.Frame(win, style="Card.TFrame"); bf.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bf, text="⚙ Gerar link(s)", style="Dl.TButton", command=gen).pack(side="left")
        ttk.Button(bf, text="✔ Usar", style="Copy.TButton", command=use).pack(side="left", padx=8)


if __name__ == "__main__":
    App().mainloop()
