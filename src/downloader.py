# -*- coding: utf-8 -*-
"""
Download Firm - gerenciador de download interno (estilo IDM):
multiplas conexoes (HTTP Range), barra de progresso, velocidade/ETA,
RECONEXAO automatica com retomada e VERIFICACAO de tamanho + logs.

Sem dependencias externas (urllib da stdlib) para empacotar no PyInstaller.
NAO falsifica cabecalhos de navegador para furar protecao de CDN: se o
servidor responder 403/401, levantamos HotlinkBlocked para o app oferecer
o fallback de abrir no navegador.
"""
import os
import time
import threading
import datetime
import tempfile
import urllib.request
import urllib.error

UA = "DownloadFirm/1.0 (+https://github.com/downloadfirm-crypto/realmefw)"
CHUNK = 256 * 1024          # 256 KiB por leitura
TIMEOUT = 30
MAX_CONN = 8                # conexoes paralelas maximas
RETRIES = 12                # tentativas de reconexao por conexao
BACKOFF = 2.0               # segundos base entre tentativas (cresce ate 15s)

# arquivo de log (o app pode trocar via set_log_file)
LOG_FILE = os.path.join(tempfile.gettempdir(), "downloadfirm_downloads.log")
_log_lock = threading.Lock()


def set_log_file(path):
    global LOG_FILE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        pass
    LOG_FILE = path


def log(msg):
    line = "%s  %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with _log_lock:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass


class HotlinkBlocked(Exception):
    """CDN recusou download direto (403/401). Use o navegador."""


class Cancelled(Exception):
    pass


class SizeMismatch(Exception):
    """O arquivo terminou com tamanho diferente do esperado."""


def _req(url, headers=None):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    return urllib.request.Request(url, headers=h)


def probe(url):
    """Retorna (size, accept_ranges, final_url). size=0 se desconhecido."""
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
            total = int(clen) if (clen and clen.isdigit()) else 0
            return total, ("bytes" in ar), final
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise HotlinkBlocked(str(e.code))
        if e.code == 416:
            return 0, False, url
        raise


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.1f %s" % (n, u)
        n /= 1024.0


def _fetch_range(url, part, first, last, ranges, on_bytes, cancel):
    """Baixa [first..last] (abs) para o arquivo 'part' no offset (local ao segmento),
    com reconexao e retomada. last=None => ate o fim (tamanho desconhecido).
    Levanta Cancelled/HotlinkBlocked/SizeMismatch/erro apos esgotar as tentativas."""
    seglen = (last - first + 1) if last is not None else None
    attempt = 0
    while True:
        if cancel and cancel():
            raise Cancelled()
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if seglen is not None and have >= seglen:
            return
        # sem suporte a Range e ja temos dados: nao da pra retomar -> recomeca
        if have > 0 and not ranges:
            open(part, "wb").close()
            have = 0
        try:
            hdr = {}
            if ranges:
                rs = first + have
                hdr["Range"] = "bytes=%d-%s" % (rs, "" if last is None else last)
            with urllib.request.urlopen(_req(url, hdr), timeout=TIMEOUT) as r:
                code = r.getcode()
                if ranges and have > 0 and code == 200:
                    # servidor ignorou o Range: reinicia do zero este segmento
                    if first != 0:
                        raise HotlinkBlocked("sem suporte a Range para segmento")
                    open(part, "wb").close(); have = 0
                mode = "r+b" if (os.path.exists(part) and have) else "wb"
                with open(part, mode) as f:
                    f.seek(have)
                    while True:
                        if cancel and cancel():
                            raise Cancelled()
                        want = CHUNK
                        if seglen is not None:
                            left = seglen - f.tell()
                            if left <= 0:
                                break
                            want = min(CHUNK, left)
                        buf = r.read(want)
                        if not buf:
                            break
                        f.write(buf)
                        on_bytes(len(buf))
            cur = os.path.getsize(part)
            if seglen is None:
                return                      # tamanho desconhecido: fim natural = ok
            if cur >= seglen:
                return
            # terminou antes do esperado (conexao caiu): tenta retomar
            raise ConnectionError("fim prematuro: %d/%d bytes" % (cur, seglen))
        except Cancelled:
            raise
        except HotlinkBlocked:
            raise
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise HotlinkBlocked(str(e.code))
            attempt += 1
            log("HTTP %s em %s (tentativa %d/%d)" % (e.code, part, attempt, RETRIES))
        except (urllib.error.URLError, OSError, ConnectionError) as e:
            attempt += 1
            log("erro '%s' em %s (tentativa %d/%d)" % (e, os.path.basename(part), attempt, RETRIES))
        if attempt >= RETRIES:
            raise SizeMismatch("falha ao completar %s apos %d tentativas" % (part, RETRIES))
        time.sleep(min(BACKOFF * attempt, 15.0))


def download(url, dest, progress=None, cancel=None, connections=MAX_CONN):
    """Baixa url -> dest com reconexao, retomada e verificacao de tamanho.
    progress(done,total,speed_bps). cancel()->bool.
    Levanta HotlinkBlocked se o CDN recusar; SizeMismatch se nao fechar o tamanho."""
    total, ranges, final = probe(url)
    url = final or url
    log("inicio: %s -> %s | total=%s ranges=%s" % (url, dest, total, ranges))
    t0 = time.time()
    state = {"done": 0, "lock": threading.Lock(), "_t": 0}

    def on_bytes(n):
        with state["lock"]:
            state["done"] += n
            if progress:
                now = time.time()
                if now - state["_t"] >= 0.1 or (total and state["done"] >= total):
                    state["_t"] = now
                    sp = state["done"] / max(now - t0, 1e-6)
                    progress(state["done"], total, sp)

    parts = []
    use_parallel = ranges and total > 4 * 1024 * 1024 and connections > 1
    try:
        if use_parallel:
            n = min(connections, max(1, total // (1024 * 1024)))
            seg = total // n
            bounds = [(i * seg, (total - 1) if i == n - 1 else (i * seg + seg - 1)) for i in range(n)]
            parts = [dest + ".part%d" % i for i in range(n)]
            # retoma contagem do que ja existe em cada parte
            for p, (s, e) in zip(parts, bounds):
                if os.path.exists(p):
                    state["done"] += min(os.path.getsize(p), e - s + 1)
            errors = []

            def runner(p, s, e):
                try:
                    _fetch_range(url, p, s, e, True, on_bytes, cancel)
                except Exception as ex:
                    errors.append(ex)
            threads = [threading.Thread(target=runner, args=(p, s, e), daemon=True)
                       for p, (s, e) in zip(parts, bounds)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            if errors:
                for ex in errors:
                    if isinstance(ex, Cancelled):
                        raise Cancelled()
                    if isinstance(ex, HotlinkBlocked):
                        raise HotlinkBlocked("403")
                raise errors[0]
            # verifica cada parte e concatena
            for p, (s, e) in zip(parts, bounds):
                if os.path.getsize(p) != (e - s + 1):
                    raise SizeMismatch("segmento incompleto: %s" % os.path.basename(p))
            tmp = dest + ".part"
            with open(tmp, "wb") as out:
                for p in parts:
                    with open(p, "rb") as f:
                        while True:
                            b = f.read(1 << 20)
                            if not b:
                                break
                            out.write(b)
            for p in parts:
                _safe_rm(p)
            parts = []
        else:
            tmp = dest + ".part"
            if os.path.exists(tmp):
                state["done"] = min(os.path.getsize(tmp), total or os.path.getsize(tmp))
            _fetch_range(url, tmp, 0, (total - 1) if total else None, ranges, on_bytes, cancel)

        # verificacao final de tamanho
        final_size = os.path.getsize(tmp)
        if total and final_size != total:
            log("ERRO tamanho: %d/%d bytes em %s" % (final_size, total, dest))
            raise SizeMismatch("esperado %s, recebido %s" % (human(total), human(final_size)))
        if os.path.exists(dest):
            _safe_rm(dest)
        os.replace(tmp, dest)
        log("concluido: %s (%s)" % (dest, human(final_size)))
        return dest
    except Cancelled:
        log("cancelado: %s" % dest)
        raise
    except HotlinkBlocked as e:
        log("bloqueado (hotlink) %s: %s" % (url, e))
        for p in parts:
            _safe_rm(p)
        _safe_rm(dest + ".part")
        raise
    except Exception as e:
        log("falha: %s (%s)" % (dest, e))
        raise


def _safe_rm(p):
    try:
        os.remove(p)
    except OSError:
        pass
