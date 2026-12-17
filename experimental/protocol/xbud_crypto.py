# -*- coding: utf-8 -*-
"""
xbud_crypto.py —— 小步点报文加解密工具箱

已确认的报文结构
  请求: {"d": AES密文(b64), "h": md5 hex(32), "k": RSA密文(b64,128B), "p": "101", "t": "0"}
  响应: {"r": AES密文(b64), "s": 签名}

已确认的事实
  k 恒为 128 字节 -> RSA-1024
  APK 里有 6 个公钥，其中 [1] 和 [5] 是 1024 位，模数 128B

本模块提供
  enc_aes / dec_aes  (CBC / ECB / GCM 都试)
  enc_rsa            (PKCS1v15 / OAEP)
  build_packet       (组装完整请求体)
  probe              (向服务端发探针，观察错误码，反推算法)
"""
import base64
import hashlib
import json
import os
import sys

from cryptography.hazmat.primitives import hashes, padding as sympad, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asympad, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def load_keys(path="pubkeys_parsed.json"):
    pub = [k for k in json.load(open(path, encoding="utf-8")) if k["match"]]
    out = []
    for k in pub:
        der = base64.b64decode(k["b64"] + "=" * (-len(k["b64"]) % 4))
        key = serialization.load_der_public_key(der)
        out.append((k["idx"], key))
    return out


def enc_rsa(key, data: bytes, scheme="pkcs1v15"):
    if scheme == "pkcs1v15":
        pad = asympad.PKCS1v15()
    elif scheme == "oaep_sha1":
        pad = asympad.OAEP(mgf=asympad.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None)
    elif scheme == "oaep_sha256":
        pad = asympad.OAEP(mgf=asympad.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    else:
        raise ValueError(scheme)
    return key.encrypt(data, pad)


def enc_aes(key: bytes, data: bytes, mode="cbc", iv: bytes = None, pad=True):
    """返回 (密文, iv)"""
    if mode == "ecb":
        cipher = Cipher(algorithms.AES(key), modes.ECB())
        iv_out = b""
    else:
        iv = iv or os.urandom(16)
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
        iv_out = iv

    if pad:
        p = sympad.PKCS7(128).padder()
        data = p.update(data) + p.finalize()

    e = cipher.encryptor()
    ct = e.update(data) + e.finalize()
    return ct, iv_out


def dec_aes(key: bytes, ct: bytes, mode="cbc", iv: bytes = None, unpad=True):
    if mode == "ecb":
        cipher = Cipher(algorithms.AES(key), modes.ECB())
    else:
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    d = cipher.decryptor()
    pt = d.update(ct) + d.finalize()
    if unpad:
        u = sympad.PKCS7(128).unpadder()
        pt = u.update(pt) + u.finalize()
    return pt


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode()


def b64d(s: str) -> bytes:
    return base64.b64decode(s + "=" * (-len(s) % 4))


def build_packet(plain: bytes, pubkey, schemes=("pkcs1v15",), keylens=(16, 32),
                 modes_=("cbc", "ecb"), h_variants=("md5(d+k)",)):
    """
    组装多个候选报文，用于逐个探针。
    返回 [(label, packet_dict), ...]
    """
    out = []
    for kl in keylens:
        aeskey = os.urandom(kl)
        for m in modes_:
            ct, iv = enc_aes(aeskey, plain, mode=m)
            for sc in schemes:
                try:
                    kenc = enc_rsa(pubkey, aeskey, sc)
                except Exception:
                    continue
                k = b64e(kenc)
                d = b64e(ct)
                for hv in h_variants:
                    if hv == "md5(d+k)":
                        h = hashlib.md5((d + k).encode()).hexdigest()
                    elif hv == "md5(k+d)":
                        h = hashlib.md5((k + d).encode()).hexdigest()
                    elif hv == "md5(d)":
                        h = hashlib.md5(d.encode()).hexdigest()
                    elif hv == "zero":
                        h = "0" * 32
                    else:
                        h = hashlib.md5((d + k + hv).encode()).hexdigest()
                    pkt = {"d": d, "h": h, "k": k, "p": "101", "t": "0"}
                    label = f"key{kl*8} {m} rsa={sc} h={hv} iv={'yes' if iv else 'no'}"
                    out.append((label, pkt, aeskey, iv))
    return out


if __name__ == "__main__":
    keys = load_keys()
    print(f"可用公钥: {[k[0] for k in keys]}")
    for idx, key in keys:
        nums = key.public_numbers()
        print(f"  [{idx}] {nums.n.bit_length()} bit  e={nums.e}")
    # 测试：加密 32 字节随机 key
    for idx, key in keys:
        for sc in ("pkcs1v15", "oaep_sha1"):
            try:
                c = enc_rsa(key, os.urandom(32), sc)
                print(f"  [{idx}] {sc:10s} -> {len(c)} bytes  (需要 128)")
            except Exception as e:
                print(f"  [{idx}] {sc:10s} -> 失败 {e}")
