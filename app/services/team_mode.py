"""Modo equipe: um único banco para todos os computadores da empresa.

Por que existe
--------------
Antes, cada computador abria o DBMILESX em http://127.0.0.1:8000 com o seu
PRÓPRIO arquivo SQLite (ex.: dbmilesx_web-ISIVIAGENS01.db). Cada um só via as
cotações feitas nele mesmo, e os históricos se separavam.

Modos (variável DBMILESX_MODO_EQUIPE no .env)
---------------------------------------------
- servidor : este computador guarda o banco da equipe e atende os outros pela
             rede do escritório (http://NOME-DO-PC:8000).
- cliente  : este computador NÃO usa banco próprio. Tudo o que for aberto em
             http://127.0.0.1:8000 é levado para o servidor da equipe
             (DBMILESX_SERVIDOR_EQUIPE). Atalhos antigos continuam funcionando.
- online   : usa DATABASE_URL (Neon/PostgreSQL). Detectado sozinho.
- isolado  : banco só deste computador (comportamento antigo). O sistema mostra
             um aviso, porque o histórico NÃO é compartilhado.
"""
from __future__ import annotations

import os
import socket
import threading
import time
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from ..config import APP_PORT, DATABASE_URL, IS_VERCEL

VALID_MODES = {"servidor", "cliente", "online", "isolado"}


def _clean_server_url(raw: str) -> str:
    value = (raw or "").strip().strip('"').rstrip("/")
    if not value:
        return ""
    if "://" not in value:
        value = "http://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    port = f":{parsed.port}" if parsed.port else (f":{APP_PORT}" if parsed.scheme == "http" else "")
    return f"{parsed.scheme}://{parsed.hostname}{port}"


def _detect_mode() -> str:
    if IS_VERCEL or not DATABASE_URL.startswith("sqlite"):
        return "online"
    raw = os.getenv("DBMILESX_MODO_EQUIPE", "").strip().lower()
    if raw in VALID_MODES and raw != "online":
        if raw == "cliente" and not _clean_server_url(os.getenv("DBMILESX_SERVIDOR_EQUIPE", "")):
            return "isolado"
        return raw
    return "isolado"


MODE = _detect_mode()
SERVER_URL = _clean_server_url(os.getenv("DBMILESX_SERVIDOR_EQUIPE", "")) if MODE == "cliente" else ""
COMPUTER_NAME = (os.getenv("COMPUTERNAME") or socket.gethostname() or "este-computador").upper()


def team_address() -> str:
    """Endereço que os colegas usam para abrir o servidor desta máquina."""
    return f"http://{COMPUTER_NAME}:{APP_PORT}"


def lan_addresses() -> list[str]:
    """IPs da rede local deste PC (alternativa ao nome, se a rede não resolver)."""
    found: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
        probe.close()
        if not ip.startswith("127.") and ip not in found:
            found.insert(0, ip)
    except OSError:
        pass
    return [f"http://{ip}:{APP_PORT}" for ip in found]


@dataclass(frozen=True)
class ModeInfo:
    mode: str
    shared: bool
    title: str
    detail: str


def describe() -> ModeInfo:
    if MODE == "online":
        return ModeInfo(MODE, True, "Banco online compartilhado", "Todos os computadores e o site usam o mesmo banco.")
    if MODE == "servidor":
        return ModeInfo(MODE, True, f"Servidor da equipe ({COMPUTER_NAME})", f"Os colegas abrem {team_address()}.")
    if MODE == "cliente":
        return ModeInfo(MODE, True, "Conectado ao servidor da equipe", f"Usando {SERVER_URL}.")
    return ModeInfo(
        MODE,
        False,
        "Banco só deste computador",
        "As cotações feitas aqui não aparecem para a equipe. Rode CONFIGURAR_EQUIPE.bat.",
    )


# ---------------------------------------------------------------------------
# Cliente: saber se o servidor da equipe está no ar (com cache curto)
# ---------------------------------------------------------------------------
_probe_lock = threading.Lock()
_probe_state: dict[str, float | bool] = {"ok": False, "checked": 0.0}


def server_is_up(max_age: float = 4.0) -> bool:
    if not SERVER_URL:
        return False
    now = time.monotonic()
    with _probe_lock:
        if now - float(_probe_state["checked"]) < max_age:
            return bool(_probe_state["ok"])
    ok = False
    try:
        with urllib.request.urlopen(f"{SERVER_URL}/health", timeout=2.5) as response:
            ok = response.status == 200
    except Exception:
        ok = False
    with _probe_lock:
        _probe_state.update(ok=ok, checked=time.monotonic())
    return ok


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

# Ficam neste computador mesmo no modo cliente:
#  /health          -> os atalhos .vbs/.bat testam se o servidor local abriu;
#  /controle-local  -> painel mestre, só funciona no próprio PC;
#  /equipe/status   -> diagnóstico do modo equipe deste PC.
CLIENT_LOCAL_PATHS = ("/health", "/controle-local", "/equipe/status", "/static/")


def client_should_forward(path: str, host_header: str) -> bool:
    if MODE != "cliente" or not SERVER_URL:
        return False
    host = (host_header or "").rsplit(":", 1)[0].strip().lower()
    if host.startswith("[") and "]" in host_header:
        host = host_header.split("]")[0] + "]"
    if host not in LOOPBACK_HOSTS:
        return False
    return not any(path == p or path.startswith(p if p.endswith("/") else p + "/") for p in CLIENT_LOCAL_PATHS)
