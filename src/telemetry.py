# -*- coding: utf-8 -*-
"""
Download Firm - relatorio de erros.

- Sempre salva o relatorio localmente (logs/errors/).
- Se houver um token configurado (secret TELEMETRY_TOKEN injetado no build, ou
  a variavel de ambiente DOWNLOADFIRM_TELEMETRY_TOKEN), envia automaticamente
  uma issue ao GitHub para analise futura.
- Dados pessoais (nome de usuario do Windows / caminho do perfil) sao removidos
  antes de qualquer envio.
"""
import os
import re
import sys
import json
import platform
import datetime
import urllib.request

import updater

REPO = "downloadfirm-crypto/realmefw"

# token OFUSCADO injetado no build quando existir o secret (vazio = sem envio).
_TOKEN_OBF = ""


def _appdir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _token():
    t = os.environ.get("DOWNLOADFIRM_TELEMETRY_TOKEN", "").strip()
    if t:
        return t
    if _TOKEN_OBF:
        try:
            return updater.deobfuscate(_TOKEN_OBF)
        except Exception:
            return ""
    return ""


def scrub(text):
    """Remove nome de usuario / caminho do perfil antes de enviar."""
    if not text:
        return text
    out = text
    home = os.path.expanduser("~")
    if home:
        out = out.replace(home, "<user>")
    user = os.path.basename(home)
    if user:
        out = out.replace(user, "<user>")
    out = re.sub(r"(?i)([A-Z]:\\Users\\)[^\\/]+", r"\1<user>", out)
    out = re.sub(r"(?i)(/Users/)[^/]+", r"\1<user>", out)
    return out


def _tail_log(n=150):
    try:
        import downloader
        with open(downloader.LOG_FILE, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except Exception:
        return ""


def _save_local(rec):
    try:
        d = os.path.join(_appdir(), "logs", "errors")
        os.makedirs(d, exist_ok=True)
        fn = "%s_%s.json" % (datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), rec["code"])
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def report(code, title, detail=""):
    """Salva o relatorio e tenta envia-lo. Retorna o numero da issue ou None."""
    rec = {
        "code": code, "title": title,
        "detail": scrub(detail or ""),
        "app": updater.APP_VERSION,
        "os": platform.platform(),
        "when": datetime.datetime.now().isoformat(timespec="seconds"),
        "log": scrub(_tail_log()),
    }
    _save_local(rec)
    tok = _token()
    if not tok:
        return None
    body = ("**%s - %s**\n\nApp: `%s`\nSO: `%s`\nQuando: %s\n\n%s\n\n```\n%s\n```"
            % (code, title, rec["app"], rec["os"], rec["when"], rec["detail"], rec["log"]))
    payload = json.dumps({
        "title": "[auto] %s %s (v%s)" % (code, title, rec["app"]),
        "body": body,
        "labels": ["auto-report", code],
    }).encode()
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/issues" % REPO, data=payload,
        headers={"Authorization": "token %s" % tok,
                 "User-Agent": "DownloadFirm/1.0",
                 "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("number")
    except Exception:
        return None
