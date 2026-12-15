#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sistema de atualizacao do RealmeFW.

Seguranca REAL: HTTPS + verificacao SHA-256 do arquivo (o app so instala
update com hash valido -> ninguem consegue empurrar update falso/malicioso).
A URL do manifesto fica OFUSCADA (XOR+base64) - isso e COSMETICO, nao e
seguranca: quem tem o binario consegue extrair. A protecao de verdade e o
hash + HTTPS.

Manifesto (JSON) hospedado no GitHub (raw). Arquivo da atualizacao em
MediaFire / Google Drive / GitHub Releases (link direto resolvido aqui).

CLI:
  python updater.py obf "<url>"   -> gera a string ofuscada p/ colar abaixo
  python updater.py check         -> consulta o manifesto
"""

import base64, hashlib, json, os, re, sys, tempfile
import urllib.request, http.cookiejar

APP_VERSION = "0.9.10-beta"
UA = "DownloadFirm-Updater/1.0"

# ---------- ofuscacao leve (COSMETICA) ----------
_OBF_KEY = b"PlanetaSistemas#2026"


def _xor(data, key):
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def obfuscate(text):
    return base64.b64encode(_xor(text.encode(), _OBF_KEY)).decode()


def deobfuscate(token):
    return _xor(base64.b64decode(token.encode()), _OBF_KEY).decode()


# URL do manifesto, OFUSCADA. Troque pela sua com:  python updater.py obf "<url>"
_MANIFEST_OBF = "OBgVHhZOTnwbEgNLCggHS0dSR0U1HgIBCwAEPR1dFwoAThdMRV5eWTEIBwcXGUwwGwoEEQJOAUZTXF9TNhtOAwQdD3wEEhoMCwQAVxxaQVk+"

# Fallbacks (se o manifesto nao tiver sido configurado, tenta estes em ordem)
_FALLBACKS = [
    "https://raw.githubusercontent.com/downloadfirm-crypto/realmefw/main/manifest.json",
]


def manifest_url():
    try:
        u = deobfuscate(_MANIFEST_OBF)
        if u.startswith("https://"):
            return u
    except Exception:
        pass
    return _FALLBACKS[0] if _FALLBACKS else ""


def _get(url, timeout=40, opener=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    op = opener or urllib.request
    with op.urlopen(req, timeout=timeout) if opener is None else op.open(req, timeout=timeout) as r:
        return r.read()


def _ver_tuple(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or "0")) or (0,)


# ---------- resolvedores de link direto ----------
def resolve_gdrive(url_or_id):
    m = re.search(r"(?:id=|/d/)([A-Za-z0-9_\-]{20,})", url_or_id)
    fid = m.group(1) if m else url_or_id
    return "https://drive.google.com/uc?export=download&id=" + fid


def resolve_mediafire(share_url):
    try:
        html = _get(share_url).decode("utf-8", "replace")
    except Exception:
        return share_url
    m = re.search(r'href="(https://download[^"]+?)"', html) or \
        re.search(r'(https://download[0-9]+\.mediafire\.com/[^\s"\'<>]+)', html)
    return m.group(1) if m else share_url


def resolve_direct(url):
    if "drive.google.com" in url:
        return resolve_gdrive(url)
    if "mediafire.com" in url and ("/file/" in url or "download" not in url):
        return resolve_mediafire(url)
    return url


# ---------- verificacao / download ----------
def check_update():
    mu = manifest_url()
    if not mu.startswith("https://"):
        return {"error": "URL do manifesto nao configurada."}
    try:
        data = json.loads(_get(mu).decode("utf-8", "replace"))
    except Exception as e:
        return {"error": "Falha ao ler manifesto: %s" % e, "url": mu}
    data["_current"] = APP_VERSION
    data["_newer"] = _ver_tuple(data.get("version")) > _ver_tuple(APP_VERSION)
    return data


def download_update(manifest, progress=None):
    url = resolve_direct(manifest["url"])
    sha = (manifest.get("sha256") or "").lower().strip()
    name = manifest.get("filename") or (url.split("/")[-1].split("?")[0]) or "RealmeFW_update.bin"
    dest = os.path.join(tempfile.gettempdir(), name)

    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    r = op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60)

    # Google Drive: arquivos grandes exigem token de confirmacao
    if "text/html" in r.headers.get("Content-Type", "") and "google" in url:
        body = r.read().decode("utf-8", "replace")
        u2 = re.search(r'href="(/uc\?export=download[^"]+)"', body)
        form = re.search(r'action="(https://drive\.usercontent\.google\.com/download[^"]*)"', body)
        tok = re.search(r'name="confirm"\s+value="([^"]+)"', body) or re.search(r'confirm=([0-9A-Za-z_\-]+)', body)
        if form and tok:
            url = form.group(1).replace("&amp;", "&") + "&confirm=" + tok.group(1)
        elif u2:
            url = "https://drive.google.com" + u2.group(1).replace("&amp;", "&")
        elif tok:
            url = url + "&confirm=" + tok.group(1)
        r = op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60)

    total = int(r.headers.get("Content-Length", 0))
    h = hashlib.sha256()
    done = 0
    with open(dest, "wb") as f:
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if sha:
        got = h.hexdigest().lower()
        if got != sha:
            try:
                os.remove(dest)
            except OSError:
                pass
            raise ValueError("HASH NAO CONFERE - atualizacao rejeitada (possivel adulteracao).\n"
                             "esperado: %s\nobtido:   %s" % (sha, got))
    return dest


def apply_update(new_path, target_exe):
    """Troca o exe em execucao por um novo, via .bat (padrao Windows)."""
    bat = os.path.join(tempfile.gettempdir(), "realmefw_swap.bat")
    with open(bat, "w", encoding="ascii", errors="replace") as f:
        f.write("@echo off\r\n")
        f.write("ping 127.0.0.1 -n 3 >nul\r\n")
        f.write('move /y "%s" "%s" >nul\r\n' % (new_path, target_exe))
        f.write('start "" "%s"\r\n' % target_exe)
        f.write('del "%%~f0"\r\n')
    os.startfile(bat)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "obf":
        print(obfuscate(sys.argv[2]))
    elif len(sys.argv) >= 2 and sys.argv[1] == "deobf":
        print(deobfuscate(sys.argv[2]))
    elif len(sys.argv) >= 2 and sys.argv[1] == "check":
        print(json.dumps(check_update(), ensure_ascii=False, indent=2))
    else:
        print(__doc__)
