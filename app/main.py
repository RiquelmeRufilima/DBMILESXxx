from __future__ import annotations

import logging
from time import perf_counter
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session
from mimetypes import guess_type
import mimetypes as _mimetypes

# No Windows o registro às vezes diz que .js é "text/plain"; o navegador então
# recusa carregar módulos (ex.: leitor de PDF do "Preencher por print ou PDF").
_mimetypes.add_type("text/javascript", ".js")
_mimetypes.add_type("text/javascript", ".mjs")
_mimetypes.add_type("application/wasm", ".wasm")

from .config import (
    AIRLINE_IMAGE_DIR,
    AIRLINE_UPLOAD_DIR,
    APP_NAME,
    DATA_DIR,
    DEBUG,
    SECRET_KEY,
    SESSION_COOKIE,
    SESSION_HTTPS_ONLY,
    STATIC_DIR,
    UPLOAD_DIR,
    IS_VERCEL,
    RUN_FULL_STARTUP_MAINTENANCE,
)
from .database import Base, SessionLocal, engine, get_db
from .dependencies import require_user
from .services.private_uploads import clean_upload_path, may_read_upload
from .routers import (
    airlines,
    seo as seo_routes,
    auth,
    tasks,
    cadastros,
    calculations,
    company,
    dashboard,
    notifications,
    panels,
    pdf,
    persons,
    profile,
    requests,
    settings,
    menu_aliases,
    tutorial,
    local_control,
    amadeus,
    tags,
    admin_database,
    reservations,
    performance,
    checkin_cron,
    team_sync,
)
from .services import team_mode
from .services.legacy_migration import migrate_legacy_data
from .services.quote_trip_backfill import backfill_quote_trip_details
from .services.seed import seed_builtin_airlines
from .services.schema_migrations import ensure_runtime_schema
from .services.schema_sync import sync_schema_safely
from .services.user_defaults import ensure_user_defaults
from .services.team_accounts import ensure_company_owners
from .models import Airline, WebUser
from .services.hosted_bootstrap import ensure_hosted_admin
from .services.security_headers import apply_phase2_headers

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if IS_VERCEL:
        # IMPORTANTE:
        # Em Vercel, o cold start não pode ficar criando/migrando/seedando o
        # PostgreSQL. Essas tarefas prendiam a Function antes da primeira
        # resposta e causavam FUNCTION_INVOCATION_TIMEOUT (504).
        #
        # O banco deve ser preparado uma única vez pelo script:
        #   (automático: app/services/schema_sync.py a cada deploy)
        # Cria tabelas/colunas novas do deploy (1 consulta quando já está em dia).
        import os
        if os.getenv("DB_SCHEMA_MANAGED") != "1":
            sync_schema_safely(engine, Base.metadata)
        logger.info("Vercel: inicialização leve concluída; banco não é migrado no cold start.")
        yield
        return

    # Execução local/servidor tradicional: mantém o comportamento anterior.
    Base.metadata.create_all(bind=engine)
    ensure_runtime_schema(engine)
    # Bancos antigos (ex.: SQLite local de meses atrás): depois da migração
    # tradicional (que já põe os valores padrão), cria o que ainda faltar.
    sync_schema_safely(engine, Base.metadata)

    db = SessionLocal()
    try:
        seed_builtin_airlines(db)

        if RUN_FULL_STARTUP_MAINTENANCE:
            migration = migrate_legacy_data(db)
            trip_backfill = backfill_quote_trip_details(db)
            for user in db.query(WebUser).all():
                ensure_user_defaults(db, user)
            owners_fixed = ensure_company_owners(db)
        else:
            migration = {"status": "ignorado"}
            trip_backfill = 0
            owners_fixed = 0

        info = team_mode.describe()
        logger.info("Modo equipe: %s | %s | %s", info.mode, info.title, info.detail)
        logger.info(
            "Inicialização concluída. Migração=%s | viagens=%s | proprietários=%s",
            migration,
            trip_backfill,
            owners_fixed,
        )
    finally:
        db.close()
    yield


app = FastAPI(
    title=f"{APP_NAME} Web V5.10.35",
    description="Sistema web responsivo de cotações aéreas.",
    debug=DEBUG,
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=1400, compresslevel=5)

app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie=SESSION_COOKIE,
    same_site="lax",
    https_only=SESSION_HTTPS_ONLY,
    max_age=60 * 60 * 12,
)

@app.middleware("http")
async def security_and_cache_headers(request, call_next):
    """Cabeçalhos de segurança, tempo no servidor e cache dos estáticos."""
    started = perf_counter()
    response = await call_next(request)
    response.headers.setdefault("Server-Timing", f"app;dur={(perf_counter()-started)*1000:.1f}")
    path = request.url.path
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    if forwarded_proto == "https":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    # Arquivos enviados por usuários (logos, anexos, fotos) nunca executam script,
    # mesmo que alguém envie um SVG/HTML malicioso.
    if path.startswith(("/uploads/", "/imagens/")) or path.lower().endswith(".svg"):
        if not path.lower().endswith(".pdf"):
            headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"

    # Cache: CSS/JS com ?v= mudam de URL a cada versão, então podem ficar 30 dias
    # no navegador. Demais estáticos: 1 dia. Isso acelera muito a navegação.
    # Vercel-CDN-Cache-Control: a CDN do Vercel guarda o arquivo e responde sem
    # chamar a função Python. Economiza execuções/CPU do plano e acelera.
    if path.startswith("/static/") and response.status_code == 200 and path != "/static/sw.js":
        if "v=" in (request.url.query or ""):
            headers["Cache-Control"] = "public, max-age=2592000, immutable"
            headers["Vercel-CDN-Cache-Control"] = "max-age=31536000"
        else:
            headers.setdefault("Cache-Control", "public, max-age=86400")
            headers["Vercel-CDN-Cache-Control"] = "max-age=3600"
    if path.startswith("/imagens/") and response.status_code == 200:
        # Logos das companhias: mudam raramente; ficam na CDN e no navegador.
        headers["Cache-Control"] = "public, max-age=604800"
        headers["Vercel-CDN-Cache-Control"] = "max-age=86400"
    if path.startswith(("/static/", "/imagens/")) or path in {"/robots.txt", "/sitemap.xml", "/llms.txt"}:
        # Arquivo público nunca leva cookie de sessão (com cookie a CDN não guarda).
        if "set-cookie" in headers:
            del headers["set-cookie"]
    if path == "/static/sw.js":
        headers["Service-Worker-Allowed"] = "/"
        headers["Cache-Control"] = "no-cache"
    if not path.startswith(("/static/", "/imagens/")) and "text/html" in headers.get("content-type", ""):
        headers["Cache-Control"] = "private, no-store"
    return apply_phase2_headers(response)


_TEAM_OFFLINE_HTML = """<!doctype html><html lang='pt-BR'><meta charset='utf-8'>
<meta http-equiv='refresh' content='5'><title>DBMILESX - aguardando servidor da equipe</title>
<body style='font-family:Arial;background:#071525;color:#eaf4ff;padding:40px;max-width:720px;margin:auto'>
<h2>O servidor da equipe não respondeu</h2>
<p>Este computador usa o banco da equipe em <b>{server}</b> para que todos vejam o mesmo histórico.</p>
<ol><li>Confira se o computador servidor está ligado e com o DBMILESX aberto.</li>
<li>Confira se este computador está na mesma rede (Wi-Fi/cabo) do escritório.</li>
<li>Se o endereço mudou, rode <b>CONFIGURAR_EQUIPE.bat</b> neste computador.</li></ol>
<p style='color:#9fb6cc'>Esta página tenta de novo sozinha a cada 5 segundos.</p></body></html>"""


# CHAT_REMOVIDO_20261212
# O chat interno foi desligado: ele consultava o servidor a cada 4-5 segundos em
# todas as telas (muitas requisições no Vercel/Neon). As rotas antigas deixam de
# responder; links salvos levam para a tela inicial.
_CHAT_PREFIXES = ("/company/chat", "/company/messages", "/company/ws/", "/chat/")


@app.middleware("http")
async def chat_disabled(request: Request, call_next):
    path = request.url.path
    if path == "/chat" or path.startswith(_CHAT_PREFIXES):
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            return RedirectResponse("/dashboard", status_code=303)
        return JSONResponse({"ok": False, "message": "O chat foi desativado."}, status_code=410, headers={"Cache-Control": "no-store"})
    return await call_next(request)


@app.middleware("http")
async def team_client_forward(request: Request, call_next):
    """Modo cliente: 127.0.0.1 deste PC leva ao servidor da equipe (mesmo banco)."""
    if team_mode.client_should_forward(request.url.path, request.headers.get("host", "")):
        import asyncio
        from html import escape as _escape

        if not await asyncio.to_thread(team_mode.server_is_up):
            return HTMLResponse(
                _TEAM_OFFLINE_HTML.format(server=_escape(team_mode.SERVER_URL)),
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        target = team_mode.SERVER_URL + request.url.path
        if request.url.query:
            target += "?" + request.url.query
        return RedirectResponse(target, status_code=307, headers={"Cache-Control": "no-store"})
    return await call_next(request)


if (STATIC_DIR.parents[1] / "public/static/vendor").is_dir():
    app.mount("/static/vendor", StaticFiles(directory=str(STATIC_DIR.parents[1] / "public/static/vendor")), name="vendor")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
@app.get("/uploads/{relative_path:path}", include_in_schema=False)
def protected_upload(relative_path: str, request: Request, db: Session = Depends(get_db)):
    """Entregar uploads apenas após autorização do proprietário/empresa."""
    user = require_user(request, db)
    relative = clean_upload_path(relative_path)
    if relative is None or not may_read_upload(db, user, relative, request.session):
        # Retorna 404 em vez de revelar a existência de arquivos de terceiros.
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    root = UPLOAD_DIR.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    mime = guess_type(str(target))[0] or "application/octet-stream"
    safe_image = mime in {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/svg+xml"}
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline" if safe_image else "attachment",
    }
    if mime == "image/svg+xml":
        headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return FileResponse(target, media_type=mime if safe_image else "application/octet-stream", headers=headers)
if AIRLINE_IMAGE_DIR.exists():
    app.mount("/imagens", StaticFiles(directory=str(AIRLINE_IMAGE_DIR)), name="airline_images")

app.include_router(seo_routes.router)
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(tutorial.router)
app.include_router(calculations.router)
app.include_router(airlines.router)
from .routers import service_tracking
app.include_router(cadastros.router)
app.include_router(service_tracking.router)
app.include_router(company.router)
app.include_router(tags.router)
app.include_router(admin_database.router)
app.include_router(reservations.router)
app.include_router(performance.router)
app.include_router(requests.router)
app.include_router(tasks.router)
app.include_router(notifications.router)
app.include_router(checkin_cron.router)
app.include_router(profile.router)
app.include_router(settings.router)
app.include_router(menu_aliases.router)
app.include_router(panels.router)
app.include_router(pdf.router)
app.include_router(persons.router)
app.include_router(local_control.router)
app.include_router(amadeus.router)
app.include_router(team_sync.router)

# Rotas de emergência ficam por último. Assim, nunca escondem as telas reais
# quando uma rota oficial já existe, mas continuam disponíveis como fallback.
try:
    from .routers import rotas_emergencia as _rotas_emergencia
    app.include_router(_rotas_emergencia.router)
except Exception as exc:
    logger.warning("Rotas de emergência não carregadas: %s", exc)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc):
    import traceback
    from datetime import datetime
    reference = datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")
    try:
        log_dir = DATA_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "server_errors.log").open("a", encoding="utf-8") as handle:
            handle.write(f"\n[{reference}] {request.method} {request.url}\n")
            handle.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except Exception:
        pass
    logger.exception("Erro interno %s em %s", reference, request.url.path)
    return HTMLResponse(
        f"""<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>Erro recuperável</title><body style='font-family:Arial;background:#071525;color:#eaf4ff;padding:40px'><h2>Não foi possível abrir esta tela.</h2><p>O erro foi registrado com o código <b>{reference}</b>.</p><p>Feche e abra o DBMILESX novamente. Se persistir, consulte <code>data/logs/server_errors.log</code>.</p><p><a style='color:#69c7ff' href='/dashboard'>Voltar ao início</a></p></body></html>""",
        status_code=500,
    )


@app.get("/health")
def health():
    # Não toca no banco: serve para confirmar que a Function/FastAPI iniciou.
    return {"status": "ok", "app": APP_NAME, "version": "5.11.0-20261104-voos-login-claro"}


# Região AWS do Neon -> região equivalente do Vercel (funções).
_NEON_TO_VERCEL = {
    "sa-east-1": "gru1", "us-east-1": "iad1", "us-east-2": "cle1", "us-west-2": "pdx1",
    "eu-central-1": "fra1", "eu-west-2": "lhr1", "eu-west-1": "dub1", "ap-southeast-1": "sin1",
    "ap-southeast-2": "syd1", "ap-northeast-1": "hnd1", "ap-south-1": "bom1", "ca-central-1": "yul1",
}


@app.get("/health/db")
def health_db():
    """Testa o Neon/PostgreSQL sem expor credenciais e mede a latência.

    Mostra a região do servidor (Vercel) e a do banco (Neon) para conferir se
    estão próximas: cada consulta atravessa essa distância.
    """
    import os
    import re as _re
    import time as _time
    from urllib.parse import urlparse
    try:
        from sqlalchemy import text
        timings = []
        with engine.connect() as conn:
            for _ in range(3):
                started = _time.perf_counter()
                conn.execute(text("SELECT 1"))
                timings.append((_time.perf_counter() - started) * 1000)
        host = urlparse(str(engine.url.render_as_string(hide_password=True)).replace("postgresql+psycopg", "postgresql")).hostname or ""
        match = _re.search(r"\.([a-z]{2}-[a-z]+-\d)\.", host)
        db_region = match.group(1) if match else ""
        server_region = os.getenv("VERCEL_REGION", "")
        ideal = _NEON_TO_VERCEL.get(db_region, "")
        return {
            "status": "ok",
            "database": "connected",
            "latencia_consulta_ms": round(min(timings), 1),
            "regiao_servidor_vercel": server_region or "local",
            "regiao_banco_neon": db_region or "desconhecida",
            "regiao_vercel_ideal": ideal or "—",
            "mesma_regiao": bool(ideal and server_region == ideal),
            "pooler_neon": "-pooler" in host,
        }
    except Exception:
        logger.exception("Falha no teste do banco hospedado")
        return JSONResponse(
            {
                "status": "error",
                "database": "unavailable",
            },
            status_code=503,
        )


@app.get("/cotacoes")
def redirect_cotacoes_root():
    return RedirectResponse("/cadastros/cotacoes", status_code=303)


@app.get("/cotacoes-feitas")
def redirect_cotacoes_feitas_root():
    return RedirectResponse("/cadastros/cotacoes-feitas", status_code=303)


@app.get("/fluxo-calculo")
def redirect_fluxo_calculo_root():
    return RedirectResponse("/cadastros/fluxo-calculo", status_code=303)


@app.get("/voos")
def redirect_voos_root():
    return RedirectResponse("/cadastros/voos", status_code=303)


@app.get("/financeiro")
def redirect_financeiro_root():
    return RedirectResponse("/cadastros/financeiro", status_code=303)


@app.get("/vendas")
def redirect_vendas_root():
    return RedirectResponse("/cadastros/financeiro/vendas", status_code=303)


@app.get("/fluxo-caixa")
def redirect_fluxo_caixa_root():
    return RedirectResponse("/cadastros/financeiro/fluxo-caixa", status_code=303)


# Compatibilidade dos novos menus: aceita URLs antigas, curtas e alternativas.
@app.get("/financeiro/vendas")
@app.get("/financeiro/vendas-lancadas")
@app.get("/vendas-lancadas")
def redirect_financeiro_vendas_alias():
    return RedirectResponse("/cadastros/financeiro/vendas", status_code=303)


@app.get("/financeiro/fluxo-caixa")
@app.get("/financeiro/fluxo-de-caixa")
@app.get("/fluxo-de-caixa")
def redirect_financeiro_fluxo_alias():
    return RedirectResponse("/cadastros/financeiro/fluxo-caixa", status_code=303)


@app.get("/financeiro/formas-pagamento")
@app.get("/financeiro/formas-de-pagamento")
@app.get("/financeiro/pagamentos")
@app.get("/financeiro/meios-pagamento")
@app.get("/formas-pagamento")
@app.get("/formas-de-pagamento")
def redirect_financeiro_pagamentos_alias():
    return RedirectResponse("/cadastros/financeiro/formas-pagamento", status_code=303)


@app.get("/cadastros/vendas-lancadas")
def redirect_cadastros_vendas_alias():
    return RedirectResponse("/cadastros/financeiro/vendas", status_code=303)


@app.get("/cadastros/fluxo-caixa")
@app.get("/cadastros/fluxo-de-caixa")
def redirect_cadastros_fluxo_caixa_alias():
    return RedirectResponse("/cadastros/financeiro/fluxo-caixa", status_code=303)


@app.get("/cadastros/formas-pagamento")
@app.get("/cadastros/formas-de-pagamento")
def redirect_cadastros_formas_alias():
    return RedirectResponse("/cadastros/financeiro/formas-pagamento", status_code=303)


@app.get("/configuracoes")
@app.get("/configuracoes/estilos-formatacao")
@app.get("/configuracoes/estilos-de-formatacao")
@app.get("/settings/appearance")
@app.get("/settings/notifications")
def redirect_settings_aliases():
    return RedirectResponse("/settings", status_code=303)


# V5.9.0 - proteção extra: se algum botão antigo chamar uma URL parecida,
# redireciona para a tela correta em vez de mostrar {"detail":"Not Found"}.
@app.get("/configuracoes/aparencia")
@app.get("/configuracoes/tema")
@app.get("/configuracoes/visual")
@app.get("/configuracoes/styles")
@app.get("/configuracoes/formatting")
@app.get("/settings/visual")
@app.get("/settings/configuracao")
def redirect_more_settings_aliases():
    return RedirectResponse("/settings", status_code=303)
