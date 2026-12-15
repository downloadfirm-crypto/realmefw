#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera o manifest.json de uma nova versao do RealmeFW.

Uso:
  python publicar_update.py <versao> <arquivo_local.exe> "<link_direto>"

Ex.:
  python publicar_update.py 1.4.0 dist\\RealmeFW.exe "https://www.mediafire.com/file/abc/RealmeFW.exe/file"

Ele calcula o SHA-256, monta github_repo/manifest.json e lembra os passos.
O app so instala a atualizacao se o SHA-256 bater (seguranca real).
"""
import hashlib, json, os, sys


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if len(sys.argv) < 4:
        print(__doc__); return
    version, local, url = sys.argv[1], sys.argv[2], sys.argv[3]
    if not os.path.exists(local):
        print("Arquivo nao encontrado:", local); return
    digest = sha256(local)
    man = {
        "version": version,
        "filename": os.path.basename(local),
        "type": "replace",
        "url": url,
        "sha256": digest,
        "notes": "Atualizacao v%s" % version,
    }
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "github_repo", "manifest.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print("SHA-256:", digest)
    print("manifest.json atualizado:", out)
    print("\nAgora:")
    print("  1) suba o %s no MediaFire/Drive/GitHub Releases (ja fez: %s)" % (man["filename"], url))
    print("  2) de commit/push do github_repo/ no repositorio planetasistemas/realmefw")
    print("  3) os apps instalados vao detectar a v%s automaticamente." % version)


if __name__ == "__main__":
    main()
