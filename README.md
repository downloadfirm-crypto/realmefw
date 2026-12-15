# realmefw — catálogos e atualizações do RealmeFW

Repositório **nosso** (planetasistemas) que o app consulta. Serve para:
1. **Atualizar o app** (manifest.json + arquivo no MediaFire/Drive/Release).
2. **Espelhar os catálogos** de firmware, para não dependermos de fontes de
   terceiros — se a fonte original sumir, o app usa a nossa cópia.

## Estrutura
```
manifest.json                 -> versão atual do app + link + SHA-256
catalogs/
  realme_official.csv         -> links oficiais Realme (espelho)
  catalog.json                -> lista de modelos Realme (espelho)
  (xiaomi, motorola... entram aqui nas próximas etapas)
```

## Como o app decide a fonte (resiliência)
Para cada catálogo o app tenta nesta ordem:
1. **este repositório** (nosso espelho) →
2. a **fonte original** (terceiro) →
3. a **cópia local** embutida no `.exe`.

Assim nada quebra se um terceiro sair do ar. Mantenha os arquivos em
`catalogs/` atualizados (um robô/rotina pode reescrevê-los periodicamente).

## Como publicar uma atualização do app
1. Gere o novo `RealmeFW.exe` (PyInstaller).
2. Suba o `.exe` no **MediaFire**, **Google Drive** ou **GitHub Releases** e
   pegue o **link direto** (ou de compartilhamento — o app resolve Drive/MediaFire).
3. Rode:
   ```
   python publicar_update.py 1.4.0 dist\RealmeFW.exe "<link>"
   ```
   Ele calcula o **SHA-256** e escreve o `manifest.json`.
4. `git commit` + `git push` deste repositório.
5. Os apps instalados detectam a nova versão ao abrir, baixam, **conferem o
   SHA-256** e só então instalam. Se o hash não bater, a atualização é
   **recusada** (proteção contra adulteração).

## Segurança (a real)
- **HTTPS** (GitHub raw) no transporte.
- **SHA-256** obrigatório no arquivo: impede update falso/malicioso.
- A URL do manifest fica **ofuscada** dentro do app — isso é só cosmético,
  não é segurança. A proteção de verdade é o hash + HTTPS.
