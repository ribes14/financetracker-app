"""The text of a release: what is new, from android/notes.md, and how to install and check that APK, from what check_apk.py found in it."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT = """{news}

## Install / Instalar

**EN** · Download `FinanceTracker.apk` and open it on your phone (Android {android} or later). Android asks you to let your browser install apps. If you already have it, it is installed on top and your data stays: **do not uninstall it first**. If Android says that the developer is not verified and does not let you go on, [Google explains how to allow it](https://support.google.com/android/answer/17588095?hl=en).

**ES** · Descarga `FinanceTracker.apk` y ábrelo en tu móvil (Android {android} o posterior). Android te pide que permitas a tu navegador instalar apps. Si ya la tienes, se instala encima y tus datos se conservan: **no la desinstales antes**. Si Android dice que el desarrollador no está verificado y no te deja seguir, [Google explica cómo permitirlo](https://support.google.com/android/answer/17588095?hl=es).

## Check it / Comprobarla

| | |
|---|---|
| Version / Versión | {version} ({code}) · site / web `{site}` |
| Permissions / Permisos | none / ninguno |
| SHA-256 of the file / del archivo | `{sha256}` |
| SHA-256 of the certificate / del certificado | `{certificate}` |
| Size / Tamaño | {mb} MB |

`sha256sum -c SHA256SUMS.txt` · `apksigner verify --print-certs FinanceTracker.apk`
"""


def notes(about, news):
    version = {29: "10", 30: "11", 31: "12"}[about["android_min"]]
    finger = ":".join(re.findall("..", about["certificate"].upper()))
    return TEXT.format(news=news.strip(), android=version, mb=round(about["size"] / 1e6), **(about | {"certificate": finger}))


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f, open(os.path.join(HERE, "notes.md"), encoding="utf-8") as n:
        print(notes(json.load(f), n.read()), end="")
