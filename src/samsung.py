# -*- coding: utf-8 -*-
"""
Download Firm - modulo Samsung (protocolo FUS).

Reimplementacao independente do protocolo FUS da Samsung (os mesmos endpoints
e constantes que o Smart Switch/Kies usam para interoperar), para baixar e
descriptografar firmware oficial direto dos servidores da Samsung - de graca.

Fluxo:
  1. version.xml  -> versao mais recente para modelo+regiao
  2. GenerateNonce -> nonce criptografado (decripta com AES-CBC/KEY_1)
  3. BinaryInform -> nome do arquivo (.enc4/.enc2), tamanho, caminho, chave
  4. BinaryInitForMass -> libera o download
  5. download no CDN (http) com Range (retomada) + descriptografia AES-ECB

Depende de pycryptodome (import Cryptodome ou Crypto).
"""
import base64
import hashlib
import http.cookiejar
import urllib.request
import xml.etree.ElementTree as ET

try:
    from Cryptodome.Cipher import AES
except Exception:  # pragma: no cover
    from Crypto.Cipher import AES

# UA honesto do app para a API publica de versao; UA de protocolo p/ o FUS.
UA_VER = "DownloadFirm/1.0"
UA_FUS = "Kies2.0_FUS"

# Constantes do protocolo FUS (fatos de interoperabilidade; valores atuais).
KEY_1 = "vicopx7dqu06emacgpnpy8j8zwhduwlh"
KEY_2 = "9u7qab84rpc16gvk"
CLIENT_VERSION = "4.3.23123_1"

FUS = "https://neofussvr.sslcs.cdngc.net/"
CLOUD = "http://cloud-neofussvr.samsungmobile.com/NF_DownloadBinaryForMass.do"
VER_URL = "https://fota-cloud-dn.ospserver.net/firmware/%s/%s/version.xml"


class FUSError(Exception):
    pass


class Cancelled(Exception):
    pass


# ---------------- cripto ----------------
def _pad(d):
    n = 16 - (len(d) % 16)
    return d + bytes([n]) * n


def _unpad(d):
    return d[:-d[-1]]


def _aes_enc(key, data):
    return AES.new(key, AES.MODE_CBC, key[:16]).encrypt(_pad(data))


def _aes_dec_raw(key, data):
    return AES.new(key, AES.MODE_CBC, key[:16]).decrypt(data)


def _derive_key(nonce):
    k = "".join(KEY_1[ord(nonce[i]) % 16] for i in range(16)) + KEY_2
    return k.encode()


def _decrypt_nonce(enc_b64):
    d = _aes_dec_raw(KEY_1.encode(), base64.b64decode(enc_b64))
    return (_unpad(d) if len(d) > 16 else d).decode()


def _get_auth(nonce):
    return base64.b64encode(_aes_enc(_derive_key(nonce), nonce.encode())).decode()


def _logic_check(inp, nonce):
    if len(inp) < 16:
        raise FUSError("logic_check: entrada curta")
    return "".join(inp[ord(c) & 0xF] for c in nonce)


# ---------------- versao ----------------
def normalize_ver(code):
    v = code.split("/")
    if len(v) == 3:
        v.append(v[0])
    if len(v) >= 3 and v[2] == "":
        v[2] = v[0]
    return "/".join(v)


def get_latest(model, region):
    """Retorna (latest_normalizado, [lista de upgrades 'ver' (str)])."""
    url = VER_URL % (region, model)
    req = urllib.request.Request(url, headers={"User-Agent": UA_VER})
    try:
        data = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise FUSError("Modelo ou regiao nao encontrados (403)")
        raise
    root = ET.fromstring(data)
    node = root.find("./firmware/version/latest")
    if node is None or not (node.text or "").strip():
        raise FUSError("Sem firmware mais recente listado")
    others = []
    for v in root.findall("./firmware/version/upgrade/value"):
        if v.text:
            others.append(normalize_ver(v.text))
    return normalize_ver(node.text), others


# ---------------- cliente FUS ----------------
class FUSClient:
    def __init__(self):
        self.nonce = ""
        self.encnonce = ""
        self.auth = ""
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.makereq("NF_DownloadGenerateNonce.do")  # inicializa o nonce

    def _set_nonce(self, enc):
        self.encnonce = enc
        self.nonce = _decrypt_nonce(enc)
        self.auth = _get_auth(self.nonce)

    def makereq(self, path, data=b""):
        authv = ('FUS nonce="%s", signature="%s", nc="", type="", realm="", newauth="1"'
                 % (self.encnonce, self.auth))
        if isinstance(data, str):
            data = data.encode()
        req = urllib.request.Request(FUS + path, data=data,
                                     headers={"Authorization": authv, "User-Agent": UA_FUS})
        resp = self.opener.open(req, timeout=40)
        nonce = resp.headers.get("NONCE")
        if nonce:
            self._set_nonce(nonce)
        return resp.read().decode("utf-8", "replace")

    def open_download(self, file_arg, start=0):
        authv = ('FUS nonce="%s", signature="%s", nc="", type="", realm="", newauth="1"'
                 % (self.encnonce, self.auth))
        headers = {"Authorization": authv, "User-Agent": UA_FUS}
        if start > 0:
            headers["Range"] = "bytes=%d-" % start
        req = urllib.request.Request(CLOUD + "?file=" + file_arg, headers=headers)
        return self.opener.open(req, timeout=60)


# ---------------- XML requests ----------------
def _msg(params):
    m = ET.Element("FUSMsg")
    hdr = ET.SubElement(m, "FUSHdr")
    ET.SubElement(hdr, "ProtoVer").text = "1.0"
    body = ET.SubElement(m, "FUSBody")
    put = ET.SubElement(body, "Put")
    for tag, val in params.items():
        t = ET.SubElement(put, tag)
        ET.SubElement(t, "Data").text = str(val)
    return ET.tostring(m)


def _inform_xml(fw, model, region, nonce, imei=""):
    params = {
        "ACCESS_MODE": 2, "BINARY_NATURE": 1, "CLIENT_PRODUCT": "Smart Switch",
        "CLIENT_VERSION": CLIENT_VERSION,
        "DEVICE_FW_VERSION": fw, "DEVICE_LOCAL_CODE": region,
        "DEVICE_MODEL_NAME": model, "DEVICE_IMEI_PUSH": imei,
        "LOGIC_CHECK": _logic_check(fw, nonce),
    }
    # regioes multi-CSC exigem codigo de pais/MCC/MNC
    if region == "EUX":
        params.update(DEVICE_AID_CODE=region, DEVICE_CC_CODE="DE", MCC_NUM="262", MNC_NUM="01")
    elif region == "EUY":
        params.update(DEVICE_AID_CODE=region, DEVICE_CC_CODE="RS", MCC_NUM="220", MNC_NUM="01")
    return _msg(params)


def _init_xml(filename, nonce):
    chk = filename.split(".")[0][-16:]
    return _msg({"BINARY_FILE_NAME": filename, "LOGIC_CHECK": _logic_check(chk, nonce)})


def _txt(root, path):
    n = root.find(path)
    return n.text if n is not None else None


# ---------------- consulta ----------------
def query(model, region, fw=None, imei=""):
    """Consulta uma firmware (default: a mais recente). Retorna dict com
    version, filename, size, path, enc_ver e a chave de descriptografia."""
    if not fw:
        fw, _ = get_latest(model, region)
    client = FUSClient()
    resp = client.makereq("NF_DownloadBinaryInform.do",
                          _inform_xml(fw, model, region, client.nonce, imei))
    root = ET.fromstring(resp)
    status = _txt(root, "./FUSBody/Results/Status")
    if status is None or int(status) != 200:
        raise FUSError("BinaryInform status %s (firmware nao encontrada?)" % status)
    filename = _txt(root, "./FUSBody/Put/BINARY_NAME/Data")
    if not filename:
        raise FUSError("Sem pacote de firmware na resposta")
    size = int(_txt(root, "./FUSBody/Put/BINARY_BYTE_SIZE/Data"))
    path = _txt(root, "./FUSBody/Put/MODEL_PATH/Data")
    # chave de descriptografia
    if filename.endswith(".enc2"):
        enc_ver = 2
        key = hashlib.md5(("%s:%s:%s" % (region, model, fw)).encode()).digest()
    else:
        enc_ver = 4
        fwver = _txt(root, "./FUSBody/Results/LATEST_FW_VERSION/Data")
        logicval = _txt(root, "./FUSBody/Put/LOGIC_VALUE_FACTORY/Data")
        key = hashlib.md5(_logic_check(fwver, logicval).encode()).digest()
    return {"version": fw, "filename": filename, "size": size, "path": path,
            "enc_ver": enc_ver, "key": key}


# ---------------- download + decrypt ----------------
def download_decrypt(model, region, out_dir, fw=None, progress=None, cancel=None, info=None, imei=""):
    """Baixa e descriptografa. progress(done,total,speed,phase). cancel()->bool.
    Retorna o caminho do arquivo .zip descriptografado."""
    import os
    import time
    info = info or query(model, region, fw, imei)
    client = FUSClient()
    # reconsulta neste client para alinhar nonce da sessao de download
    resp = client.makereq("NF_DownloadBinaryInform.do",
                           _inform_xml(info["version"], model, region, client.nonce, imei))
    ET.fromstring(resp)  # valida
    client.makereq("NF_DownloadBinaryInitForMass.do", _init_xml(info["filename"], client.nonce))

    enc_path = os.path.join(out_dir, info["filename"])
    total = info["size"]
    file_arg = info["path"] + info["filename"]
    # baixa com reconexao/retomada ate bater o tamanho exato
    t0 = time.time()
    attempt = 0
    while True:
        if cancel and cancel():
            raise Cancelled()
        start = os.path.getsize(enc_path) if os.path.exists(enc_path) else 0
        if start >= total:
            break
        try:
            r = client.open_download(file_arg, start)
            done = start
            with open(enc_path, "ab" if start else "wb") as f:
                while True:
                    if cancel and cancel():
                        raise Cancelled()
                    buf = r.read(0x10000)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    if progress:
                        sp = done / max(time.time() - t0, 1e-6)
                        progress(done, total, sp, "download")
        except Cancelled:
            raise
        except Exception as e:
            attempt += 1
            try:
                from downloader import log as _dlog
                _dlog("samsung download erro '%s' (tentativa %d/8)" % (e, attempt))
            except Exception:
                pass
            if attempt >= 8:
                raise FUSError("falha ao baixar apos varias tentativas: %s" % e)
            time.sleep(min(2.0 * attempt, 15.0))
            # reconstroi a sessao FUS para retomar
            client = FUSClient()
            client.makereq("NF_DownloadBinaryInform.do",
                           _inform_xml(info["version"], model, region, client.nonce, imei))
            client.makereq("NF_DownloadBinaryInitForMass.do", _init_xml(info["filename"], client.nonce))
            continue
        # terminou a leitura: so sai quando o tamanho bate
        if os.path.getsize(enc_path) >= total:
            break
        attempt += 1
        if attempt >= 8:
            raise FUSError("download terminou incompleto: %d/%d bytes"
                           % (os.path.getsize(enc_path), total))
        time.sleep(2.0)

    enc_size = os.path.getsize(enc_path)
    if enc_size != total:
        raise FUSError("tamanho incorreto: %d/%d bytes" % (enc_size, total))

    # descriptografia AES-ECB em stream
    dec_path = enc_path.rsplit(".enc", 1)[0]
    c = AES.new(info["key"], AES.MODE_ECB)
    if enc_size % 16 != 0:
        raise FUSError("tamanho invalido para descriptografia")
    t0 = time.time()
    done = 0
    with open(enc_path, "rb") as inf, open(dec_path, "wb") as outf:
        while True:
            if cancel and cancel():
                raise Cancelled()
            block = inf.read(4096)
            if not block:
                break
            dec = c.decrypt(block)
            done += len(block)
            if done >= enc_size:          # ultimo bloco: remove padding
                dec = _unpad(dec)
            outf.write(dec)
            if progress:
                sp = done / max(time.time() - t0, 1e-6)
                progress(done, enc_size, sp, "decrypt")
    try:
        os.remove(enc_path)
    except OSError:
        pass
    return dec_path


# ---------------- catalogo de modelos e regioes (para pre-selecao) ----------------
# Lista curada dos modelos mais comuns (2019-2025). Nao e exaustiva: a UI permite
# digitar qualquer codigo SM-xxxx que nao esteja aqui.
SAMSUNG_MODELS = [
    # Galaxy S
    ("SM-S938B", "Galaxy S25 Ultra"), ("SM-S931B", "Galaxy S25"), ("SM-S936B", "Galaxy S25+"),
    ("SM-S928B", "Galaxy S24 Ultra"), ("SM-S921B", "Galaxy S24"), ("SM-S926B", "Galaxy S24+"),
    ("SM-S918B", "Galaxy S23 Ultra"), ("SM-S911B", "Galaxy S23"), ("SM-S916B", "Galaxy S23+"),
    ("SM-S901B", "Galaxy S22"), ("SM-S906B", "Galaxy S22+"), ("SM-S908B", "Galaxy S22 Ultra"),
    ("SM-G991B", "Galaxy S21"), ("SM-G996B", "Galaxy S21+"), ("SM-G998B", "Galaxy S21 Ultra"),
    ("SM-G990B", "Galaxy S21 FE"), ("SM-G980F", "Galaxy S20"), ("SM-G985F", "Galaxy S20+"),
    ("SM-G988B", "Galaxy S20 Ultra"), ("SM-G781B", "Galaxy S20 FE"),
    ("SM-G973F", "Galaxy S10"), ("SM-G975F", "Galaxy S10+"), ("SM-G970F", "Galaxy S10e"),
    # Galaxy Note
    ("SM-N981B", "Galaxy Note20"), ("SM-N986B", "Galaxy Note20 Ultra"),
    ("SM-N970F", "Galaxy Note10"), ("SM-N975F", "Galaxy Note10+"),
    # Galaxy Z (dobraveis)
    ("SM-F956B", "Galaxy Z Fold6"), ("SM-F741B", "Galaxy Z Flip6"),
    ("SM-F946B", "Galaxy Z Fold5"), ("SM-F731B", "Galaxy Z Flip5"),
    ("SM-F936B", "Galaxy Z Fold4"), ("SM-F721B", "Galaxy Z Flip4"),
    # Galaxy A
    ("SM-A566B", "Galaxy A56"), ("SM-A556B", "Galaxy A55"), ("SM-A546B", "Galaxy A54"),
    ("SM-A536B", "Galaxy A53"), ("SM-A528B", "Galaxy A52s"), ("SM-A525F", "Galaxy A52"),
    ("SM-A515F", "Galaxy A51"), ("SM-A505F", "Galaxy A50"),
    ("SM-A366B", "Galaxy A36"), ("SM-A356B", "Galaxy A35"), ("SM-A346B", "Galaxy A34"),
    ("SM-A336B", "Galaxy A33"), ("SM-A326B", "Galaxy A32"), ("SM-A325F", "Galaxy A32 4G"),
    ("SM-A256B", "Galaxy A25"), ("SM-A245M", "Galaxy A24"), ("SM-A235F", "Galaxy A23"),
    ("SM-A236B", "Galaxy A23 5G"), ("SM-A226B", "Galaxy A22 5G"), ("SM-A225F", "Galaxy A22"),
    ("SM-A165M", "Galaxy A16"), ("SM-A155M", "Galaxy A15"), ("SM-A156B", "Galaxy A15 5G"),
    ("SM-A146B", "Galaxy A14 5G"), ("SM-A145M", "Galaxy A14"), ("SM-A135M", "Galaxy A13"),
    ("SM-A127M", "Galaxy A12 Nacho"), ("SM-A125F", "Galaxy A12"), ("SM-A115M", "Galaxy A11"),
    ("SM-A057M", "Galaxy A05s"), ("SM-A055M", "Galaxy A05"), ("SM-A045M", "Galaxy A04"),
    ("SM-A047M", "Galaxy A04s"), ("SM-A032M", "Galaxy A03 Core"), ("SM-A035M", "Galaxy A03"),
    # Galaxy M / F
    ("SM-M556B", "Galaxy M55"), ("SM-M346B", "Galaxy M34"), ("SM-M336B", "Galaxy M33"),
    ("SM-M236B", "Galaxy M23"), ("SM-M215F", "Galaxy M21"), ("SM-M145M", "Galaxy M14"),
    ("SM-M127F", "Galaxy M12"), ("SM-F415F", "Galaxy F41"),
    # Galaxy Tab
    ("SM-X710", "Galaxy Tab S9"), ("SM-X716B", "Galaxy Tab S9 5G"), ("SM-X810", "Galaxy Tab S9+"),
    ("SM-X210", "Galaxy Tab A9+"), ("SM-X115", "Galaxy Tab A9 LTE"),
    ("SM-T575", "Galaxy Tab Active3"), ("SM-P610", "Galaxy Tab S6 Lite"),
    # Galaxy XCover
    ("SM-G525F", "Galaxy XCover 5"), ("SM-G736B", "Galaxy XCover 6 Pro"),
]

# Codigos CSC (regiao) mais usados -> pais. A UI tambem aceita digitar outro.
SAMSUNG_CSC = [
    ("ZTO", "Brasil"), ("ZTA", "Brasil (Claro)"), ("ZVV", "Brasil (Vivo)"),
    ("BVO", "Brasil (Oi)"), ("BTU", "Reino Unido / Global"), ("XAA", "EUA (desbloqueado)"),
    ("XEF", "Franca"), ("XEO", "Polonia / Europa"), ("DBT", "Alemanha"),
    ("EUX", "Europa (multi-CSC)"), ("EUY", "Europa (Balcas)"), ("ITV", "Italia"),
    ("PHE", "Espanha"), ("XEH", "Hungria"), ("NEE", "Nordicos"), ("TPH", "Portugal"),
    ("ARO", "Argentina"), ("CHO", "Chile"), ("COO", "Colombia"), ("UPO", "Peru"),
    ("TCE", "Mexico (Telcel)"), ("TMM", "Mexico"), ("INS", "India"), ("INU", "India"),
    ("TGY", "Hong Kong"), ("TEL", "Australia"), ("MID", "Oriente Medio"),
    ("XSG", "Emirados Arabes"), ("KSA", "Arabia Saudita"), ("XFA", "Africa do Sul"),
    ("SER", "Russia"), ("CAC", "Canada"), ("BRI", "Brasil (TIM)"), ("XME", "Malasia"),
]


def samsung_devices():
    return [{"name": "%s  -  %s" % (name, code), "model": code} for code, name in SAMSUNG_MODELS]


if __name__ == "__main__":
    import sys
    m, r = sys.argv[1], sys.argv[2]
    print("latest:", get_latest(m, r)[0])
    print(query(m, r))
