"""Sincronização do histórico entre os membros da empresa.

- GET /api/equipe/versao : "impressão digital" dos dados de cotações da
  empresa. O navegador consulta a cada poucos segundos; quando muda, mostra
  "a equipe atualizou o histórico" com botão para atualizar a tela.
- GET /equipe/status     : página simples dizendo em que modo este computador
  está (servidor / cliente / online / isolado) e o endereço para a equipe.
"""
from __future__ import annotations

import hashlib
import os
import logging
from sqlalchemy import text
from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models import AcceptedQuote, QuoteActivity, QuoteCommercial, QuoteGroup, WebQuote, WebUser
from ..services import team_mode

router = APIRouter(tags=["equipe"])


def _company_fingerprint(db: Session, user: WebUser) -> tuple[str, dict]:
    if user.company_id:
        group_scope = QuoteGroup.company_id == user.company_id
        quote_scope = WebQuote.company_id == user.company_id
        accepted_scope = AcceptedQuote.company_id == user.company_id
        activity_scope = QuoteActivity.company_id == user.company_id
    else:
        group_scope = QuoteGroup.user_id == user.id
        quote_scope = WebQuote.user_id == user.id
        accepted_scope = AcceptedQuote.user_id == user.id
        activity_scope = QuoteActivity.group_id.in_(select(QuoteGroup.id).where(QuoteGroup.user_id == user.id))

    groups = db.execute(select(func.count(QuoteGroup.id), func.max(QuoteGroup.updated_at)).where(group_scope)).one()
    quotes = db.execute(select(func.count(WebQuote.id), func.max(WebQuote.created_at)).where(quote_scope)).one()
    commercial = db.scalar(
        select(func.max(QuoteCommercial.updated_at))
        .join(WebQuote, WebQuote.id == QuoteCommercial.quote_id)
        .where(quote_scope)
    )
    accepted = db.execute(
        select(func.count(AcceptedQuote.group_id), func.max(AcceptedQuote.updated_at)).where(accepted_scope)
    ).one()
    last_activity = db.execute(
        select(QuoteActivity.id, QuoteActivity.actor_user_id)
        .where(activity_scope)
        .order_by(QuoteActivity.id.desc())
        .limit(1)
    ).first()

    raw = "|".join(
        str(part)
        for part in (*groups, *quotes, commercial, *accepted, last_activity[0] if last_activity else 0)
    )
    version = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    details = {
        "grupos": int(groups[0] or 0),
        "cotacoes": int(quotes[0] or 0),
        "lancadas": int(accepted[0] or 0),
        "ultimo_autor_id": int(last_activity[1]) if last_activity else None,
        "atividade_id": int(last_activity[0]) if last_activity else 0,
    }
    return version, details


@router.get("/api/equipe/versao", include_in_schema=False)
def team_data_version(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False}, status_code=401, headers={"Cache-Control": "no-store"})
    if user.company_id and os.getenv("DB_FAST_SYNC") == "1" and db.get_bind().dialect.name == "postgresql":
        try:
            rev = db.scalar(text("SELECT revision FROM public.dbm_versions WHERE company_id=:company"),
                            {"company": user.company_id})
            return JSONResponse({"ok": True, "v": f"r{rev or 0}"}, headers={"Cache-Control": "no-store"})
        except Exception:
            db.rollback()
            logging.getLogger(__name__).exception("Falha na versão rápida da equipe")
    version, details = _company_fingerprint(db, user)
    author_name = None
    if details["ultimo_autor_id"] and details["ultimo_autor_id"] != user.id:
        author = db.get(WebUser, details["ultimo_autor_id"])
        author_name = (author.name or "").split(" ")[0] if author else None
    info = team_mode.describe()
    return JSONResponse(
        {
            "ok": True,
            "v": version,
            "grupos": details["grupos"],
            "cotacoes": details["cotacoes"],
            "ultimo_autor": author_name,
            "atividade": details["atividade_id"],
            "minha": details["ultimo_autor_id"] == user.id,
            "modo": info.mode,
            "compartilhado": info.shared,
        },
        headers={"Cache-Control": "no-store"},
    )


def _is_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


@router.get("/equipe/status", include_in_schema=False)
def team_status_page(request: Request, db: Session = Depends(get_db)):
    if not _is_loopback(request) and current_user(request, db) is None:
        return HTMLResponse("Faça login para ver esta página.", status_code=401)
    info = team_mode.describe()
    rows = [
        ("Computador", team_mode.COMPUTER_NAME),
        ("Modo", info.mode.upper()),
        ("Situação", info.title),
        ("Detalhe", info.detail),
    ]
    if team_mode.MODE == "servidor":
        rows.append(("Endereço para a equipe", team_mode.team_address()))
        for addr in team_mode.lan_addresses():
            rows.append(("Alternativa por IP", addr))
    if team_mode.MODE == "cliente":
        rows.append(("Servidor no ar?", "Sim" if team_mode.server_is_up(0) else "NÃO respondeu"))
    color = "#1f9d55" if info.shared else "#d97706"
    table = "".join(f"<tr><th>{escape(k)}</th><td>{escape(str(v))}</td></tr>" for k, v in rows)
    html = f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>DBMILESX - Equipe</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<body style="font-family:Arial,sans-serif;background:#071525;color:#eaf4ff;padding:32px;max-width:760px;margin:auto">
<h2 style="margin-top:0">DBMILESX &middot; Modo equipe</h2>
<p style="display:inline-block;padding:6px 12px;border-radius:999px;background:{color};color:#fff;font-weight:bold">{escape(info.title)}</p>
<table style="border-collapse:collapse;width:100%;margin-top:12px">{table}</table>
<style>th,td{{text-align:left;padding:10px;border-bottom:1px solid #22384f}}th{{color:#9fb6cc;width:220px}}</style>
<p style="margin-top:24px"><a style="color:#69c7ff" href="/dashboard">Abrir o DBMILESX</a></p>
</body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
