"""Save Signal Desktop's database key in PQM's private .env. Run by hand in the desktop session."""
import json
import os
import re
import subprocess
from hashlib import pbkdf2_hmac

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from dotenv import set_key

from pqm_runtime import ROOT
from signal_desktop import DATABASE, KEY_NAME, connect


def decrypt(encrypted, password):
    """Undo Electron safeStorage on macOS."""
    data = bytes.fromhex(encrypted)
    if not data.startswith(b"v10"):
        raise ValueError("Unknown safeStorage version")
    derived = pbkdf2_hmac("sha1", password, b"saltysalt", 1003, 16)
    cipher = Cipher(algorithms.AES(derived), modes.CBC(b" "*16)).decryptor()
    key = re.fullmatch(rb"([0-9a-f]{64})\x10{16}", cipher.update(data[3:])+cipher.finalize())
    if not key:
        raise ValueError("The Keychain password does not decrypt Signal's key")
    return key[1].decode()


def main():
    os.umask(0o077)
    password = subprocess.run(["/usr/bin/security","find-generic-password","-ws","Signal Safe Storage"],
                              check=True,stdout=subprocess.PIPE).stdout.rstrip(b"\n")
    config = json.loads((DATABASE.parent.parent/"config.json").read_text())
    key = decrypt(config["encryptedKey"],password)
    connect(DATABASE,key).close()
    set_key(ROOT/".env",KEY_NAME,key,quote_mode="never")
    (ROOT/".env").chmod(0o600)
    print("Signal key saved and tested")


if __name__ == "__main__":
    main()
