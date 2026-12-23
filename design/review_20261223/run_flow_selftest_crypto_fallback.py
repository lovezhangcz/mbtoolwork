# -*- coding: utf-8 -*-
"""在缺少 PyCryptodome 时，用本机 cryptography 运行 selftest_flow。

仅提供测试进程内的 Crypto.Cipher.AES 兼容接口，不修改上位机协议代码。
"""
from pathlib import Path
import runpy
import sys
import types

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


ROOT = Path(__file__).resolve().parents[2]
PCTOOL = ROOT / "PcTool"
sys.path.insert(0, str(PCTOOL))


def encrypt(key, iv, data):
    ctx = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return ctx.update(data) + ctx.finalize()


# NIST SP 800-38A F.2.5：先验证本测试所用的 AES-256-CBC 路径。
assert encrypt(
    bytes.fromhex("603deb1015ca71be2b73aef0857d7781"
                  "1f352c073b6108d72d9810a30914dff4"),
    bytes.fromhex("000102030405060708090a0b0c0d0e0f"),
    bytes.fromhex("6bc1bee22e409f96e93d7e117393172a"),
).hex() == "f58c4c04d6e5f1ba779eabfb5f7bfbd6"


class _AesContext:
    def __init__(self, key, iv):
        self.key = key
        self.iv = iv

    def encrypt(self, data):
        return encrypt(self.key, self.iv, data)


class _AesModule(types.ModuleType):
    MODE_CBC = 2

    @staticmethod
    def new(key, mode, iv):
        if mode != _AesModule.MODE_CBC or len(iv) != 16:
            raise ValueError("测试兼容接口仅支持 AES-CBC 和 16 字节 IV")
        return _AesContext(key, iv)


crypto = types.ModuleType("Crypto")
cipher = types.ModuleType("Crypto.Cipher")
aes = _AesModule("Crypto.Cipher.AES")
cipher.AES = aes
crypto.Cipher = cipher
sys.modules.update({
    "Crypto": crypto,
    "Crypto.Cipher": cipher,
    "Crypto.Cipher.AES": aes,
})

sys.argv = [str(PCTOOL / "selftest_flow.py")]
runpy.run_path(str(PCTOOL / "selftest_flow.py"), run_name="__main__")
