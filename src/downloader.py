# -*- coding: utf-8 -*-
"""
Download Firm - gerenciador de download interno (estilo IDM):
multiplas conexoes (HTTP Range), barra de progresso, velocidade/ETA e retomada.

Sem dependencias externas (urllib da stdlib) para empacotar no PyInstaller.
NAO falsifica cabecalhos de navegador para furar protecao de CDN: se o
servidor responder 403/401, levantamos HotlinkBlocked para o app oferecer
o fallback de abrir no navegador.
"""
import os
import time
import threading
import urllib.request
import urllib.error

UA = "DownloadFirm/1.0 (+https://github.com/downloadfirm-crypto/realmefw)"
CHUNK = 256 * 1024          # 256 KiB por leitura
TIMEOUT = 30
MAX_CONN = 8                # conexoes paralelas maximas
SEG_RETRIES = 3


class HotlinkBlocked(Exception):
    """CDN recusou download direto (403/401). Use o navegador."""


class Cancelled(Exception):
    pass


def _req(url, headers=None, data=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Connection": "keep-alive"}
    if headers:
        h.update(headers)
    return urllib.request.Request(url, data=data, headers=h)


def probe(url):
    """Retorna (size, accept_ranges, final_url). size=0 se desconhecido."""
    # tenta um GET com Range bytes=0-0: revela tamanho total e suporte a Range
    try:
        with urllib.request.urlopen(_req(url, {"Range": "bytes=0-0"}), timeout=TIMEOUT) as r:
            code = r.getcode()
            final = r.geturl()
            cr = r.headers.get("Content-Range")
            ar = (r.headers.get("Accept-Ranges") or "").lower()
            clen = r.headers.get("Content-Length")
            if code == 206 and cr and "/" in cr:
                try:
                    total = int(cr.split("/")[-1])
                except ValueError:
                    total = 0
                return total, True, final
            # 200: servidor ignorou o Range -> sem suporte
            total = int(clen) if (clen and clen.isdigit()) else 0
            return total, ("bytes" in ar), final
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise HotlinkBlocked(str(e.code))
        if e.code == 416:  # Range nao satisfeito mas o recurso existe
            return 0, False, url
        raise


def _download_single(url, dest, total, progress, cancel, state):
    with urllib.request.urlopen(_req(url), timeout=TIMEOUT) as r, open(dest, "wb") as f:
        if not total:
            cl = r.headers.get("Content-Length")
            total = int(cl) if (cl and cl.isdigit()) else 0
        while True:
            if cancel and cancel():
                raise Cancelled()
            buf = r.read(CHUNK)
            if not buf:
                break
            f.write(buf)
            state["done"] += len(buf)
            _emit(progress, state, total)
    return total


def _download_segment(url, dest, start, end, progress, cancel, state):
    pos = start
    for attempt in range(SEG_RETRIES):
        try:
            hdr = {"Range": "bytes=%d-%d" % (pos, end)}
            with urllib.request.urlopen(_req(url, hdr), timeout=TIMEOUT) as r:
                with open(dest, "r+b") as f:
                    f.seek(pos)
                    while pos <= end:
                        if cancel and cancel():
                            raise Cancelled()
                        buf = r.read(min(CHUNK, end - pos + 1))
                        if not buf:
                            break
                        f.write(buf)
                        pos += len(buf)
                        with state["lock"]:
                            state["done"] += len(buf)
                            _emit(progress, state, state["total"])
            if pos > end:
                return
        except Cancelled:
            raise
        except (urllib.error.URLError, OSError):
            if attempt == SEG_RETRIES - 1:
                raise
            time.sleep(1.0 + attempt)


def _emit(progress, state, total):
    if not progress:
        return
    now = time.time()
    # limita a ~10 updates/s para nao afogar a UI
    if now - state.get("_t", 0) < 0.1 and state["done"] < total:
        return
    state["_t"] = now
    elapsed = max(now - state["t0"], 1e-6)
    speed = state["done"] / elapsed
    progress(state["done"], total, speed)


def download(url, dest, progress=None, cancel=None, connections=MAX_CONN):
    """Baixa url -> dest. progress(done,total,speed_bps). cancel()->bool.
    Levanta HotlinkBlocked se o CDN recusar (403/401)."""
    total, ranges, final = probe(url)
    url = final or url
    tmp = dest + ".part"
    state = {"done": 0, "t0": time.time(), "_t": 0, "total": total, "lock": threading.Lock()}

    use_parallel = ranges and total > 2 * 1024 * 1024 and connections > 1
    if use_parallel:
        # pre-aloca o arquivo
        with open(tmp, "wb") as f:
            f.truncate(total)
        n = min(connections, max(1, total // (1024 * 1024)))  # >=1MB por conexao
        seg = total // n
        bounds = []
        for i in range(n):
            s = i * seg
            e = (total - 1) if i == n - 1 else (s + seg - 1)
            bounds.append((s, e))
        errors = []
        threads = []

        def runner(s, e):
            try:
                _download_segment(url, tmp, s, e, progress, cancel, state)
            except Exception as ex:  # noqa
                errors.append(ex)

        for (s, e) in bounds:
            t = threading.Thread(target=runner, args=(s, e), daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()
        if errors:
            # se qualquer segmento falhou, tenta cair para fluxo unico
            if any(isinstance(ex, Cancelled) for ex in errors):
                _safe_rm(tmp)
                raise Cancelled()
            if any(isinstance(ex, HotlinkBlocked) for ex in errors):
                _safe_rm(tmp)
                raise HotlinkBlocked("403")
            state["done"] = 0
            state["t0"] = time.time()
            total = _download_single(url, tmp, total, progress, cancel, state)
    else:
        try:
            total = _download_single(url, tmp, total, progress, cancel, state)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                _safe_rm(tmp)
                raise HotlinkBlocked(str(e.code))
            raise

    if os.path.exists(dest):
        _safe_rm(dest)
    os.replace(tmp, dest)
    return dest


def _safe_rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.1f %s" % (n, u)
        n /= 1024.0
