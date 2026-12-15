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
    start = os.path.getsize(enc_path) if os.path.exists(enc_path) else 0
    total = info["size"]
    if start < total:
        r = client.open_download(info["path"] + info["filename"], start)
        t0 = time.time()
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

    # descriptografia AES-ECB em stream
    dec_path = enc_path.rsplit(".enc", 1)[0]
    c = AES.new(info["key"], AES.MODE_ECB)
    enc_size = os.path.getsize(enc_path)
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


if __name__ == "__main__":
    import sys
    m, r = sys.argv[1], sys.argv[2]
    print("latest:", get_latest(m, r)[0])
    print(query(m, r))
