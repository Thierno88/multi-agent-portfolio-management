"""Download de arquivos grandes em disco (streaming), com nova tentativa simples."""

import time
from pathlib import Path

import requests

from portfolio_agents import config

TIMEOUT = 120
RETRIES = 3


def download(url: str, filename: str | None = None) -> Path:
    """Baixa `url` para cache/downloads/ e devolve o caminho. Quem chama apaga depois."""
    config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = config.DOWNLOAD_DIR / (filename or url.rsplit("/", 1)[-1])
    for attempt in range(1, RETRIES + 1):
        try:
            with requests.get(url, stream=True, timeout=TIMEOUT) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        f.write(chunk)
            return path
        except requests.RequestException:
            path.unlink(missing_ok=True)
            if attempt == RETRIES:
                raise
            time.sleep(5 * attempt)
    raise AssertionError("inalcançável")


def _get(url: str, params: dict) -> requests.Response:
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == RETRIES:
                raise
            time.sleep(5 * attempt)
    raise AssertionError("inalcançável")


def get_json(url: str, params: dict) -> list | dict:
    return _get(url, params).json()


def get_bytes(url: str, params: dict) -> bytes:
    """Corpo da resposta em bytes (ex.: XML de um feed RSS)."""
    return _get(url, params).content
