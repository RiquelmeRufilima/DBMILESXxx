from __future__ import annotations

import base64
import json
import re
import secrets
import time
import uuid
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import AIRLINE_UPLOAD_DIR
from ..database import get_db
from ..dependencies import current_user
from ..models import Airline, CalculationField, CalculationType
from ..security import validate_csrf_token
from ..services.formula_engine import FormulaError, evaluate_formula, validate_formula
from ..services.airline_logos import logo_from_name
from ..services.seed import ensure_catalog_airlines
from ..services.storage import blob_delete, blob_get, blob_put, blob_ready
from ..services.uploads import AIRLINE_IMAGE_EXTENSIONS, delete_relative_upload, save_upload_image
from ..web import context, flash, templates, catalog_group, CATALOG_GROUPS

router = APIRouter(prefix="/airlines", tags=["airlines"])

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

CATALOG_CATEGORIES = (
    ("airlines", "Programa de milhas ou companhia aérea"),
    ("systems", "Sistemas"),
    ("consolidators", "Consolidadoras e Operadoras"),
)
_VALID_CATALOG_CATEGORIES = {key for key, _ in CATALOG_CATEGORIES}


# O que o usuário escolhe na tela: separa "Programa de milhas" de
# "Companhia aérea" (as duas ficam na categoria interna "airlines").
CATALOG_KINDS = (
    ("miles", "Programa de milhas", "Smiles, LATAM Pass, TudoAzul, Livelo…"),
    ("airlines", "Companhia aérea", "Tarifa do site da companhia, com ou sem desconto"),
    ("systems", "Sistema", "Sistema de emissão ou busca de tarifas"),
    ("consolidators", "Consolidadora e Operadora", "Hotel DO, Pátria e outras"),
)
_KIND_TO_CATEGORY = {"miles": ("airlines", "miles"), "airlines": ("airlines", "airlines"), "systems": ("systems", None), "consolidators": ("consolidators", None)}


def _catalog_kind(raw: str) -> tuple[str, str | None]:
    value = str(raw or "").strip().lower()
    if value not in _KIND_TO_CATEGORY:
        raise ValueError("Escolha a categoria do cadastro.")
    return _KIND_TO_CATEGORY[value]


def _catalog_category(raw: str) -> str:
    value = str(raw or "airlines").strip().lower()
    if value not in _VALID_CATALOG_CATEGORIES:
        raise ValueError("Selecione uma categoria válida.")
    return value



def _visible_partner_airlines(db: Session, user, *, exclude_id: int | None = None) -> list[Airline]:
    """Show only active partners visible to the current tenant."""
    query = select(Airline).where(Airline.active.is_(True), _visibility(user))
    if exclude_id is not None:
        query = query.where(Airline.id != exclude_id)
    return list(db.scalars(query.order_by(Airline.name.asc())).all())


def _saved_partner_names(airline: Airline) -> list[str]:
    try:
        values = json.loads(str(airline.partner_airlines_json or "[]"))
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return [name.strip() for name in values if isinstance(name, str) and name.strip()][:100]


def _parse_partner_names(form, visible_airlines: list[Airline]) -> list[str]:
    """Normalize selected and manual partners, protecting cross-tenant choices."""
    allowed = {a.name.strip().casefold(): a.name.strip() for a in visible_airlines if a.name.strip()}
    selected = form.getlist("partner_airlines")
    if len(selected) > 100:
        raise ValueError("Selecione no máximo 100 companhias parceiras.")
    names: list[str] = []
    seen: set[str] = set()

    def add_name(value: str) -> None:
        value = " ".join(value.split()).strip()
        if not value:
            return
        if len(value) > 180:
            raise ValueError("Uma companhia parceira excede o limite de 180 caracteres.")
        key = value.casefold()
        if key not in seen:
            if len(names) >= 100:
                raise ValueError("Informe no máximo 100 companhias parceiras.")
            seen.add(key)
            names.append(value)

    for raw in selected:
        key = str(raw).strip().casefold()
        if key not in allowed:
            raise ValueError("Uma parceira selecionada não está disponível para sua empresa.")
        add_name(allowed[key])

    manual = str(form.get("partner_airlines_extra") or "")
    if len(manual) > 18000:
        raise ValueError("A lista de parceiras é muito longa.")
    for value in re.split(r"[,;\n\r]+", manual):
        add_name(value)
    return names


def slugify(value: str) -> str:
    text = value.strip().lower()
    replacements = {
        "á": "a", "à": "a", "ã": "a", "â": "a",
        "é": "e", "ê": "e", "í": "i", "ó": "o", "ô": "o", "õ": "o",
        "ú": "u", "ç": "c",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or secrets.token_hex(4)


def _visibility(user):
    if user.company_id:
        return or_(Airline.builtin.is_(True), Airline.owner_company_id == user.company_id)
    return or_(Airline.builtin.is_(True), Airline.owner_user_id == user.id)


def _catalog_logo(airline: Airline) -> str:
    """Logo da Voepass instalada junto ao código, sem afetar personalizadas."""
    name = str(airline.name or "")
    if airline.builtin and any(k in name.casefold() for k in ("voepass", "passaredo")):
        return logo_from_name(name) or "/imagens/voepass.png"
    path = str(airline.logo_path or "").strip()
    if path:
        return path if path.startswith(("/", "https://", "http://")) else "/" + path
    return logo_from_name(name) or ""


def _can_manage(user, airline: Airline) -> bool:
    if airline.builtin:
        return False
    if user.company_id:
        return airline.owner_company_id == user.company_id and user.role in {"admin", "gerente"}
    return airline.owner_user_id == user.id


def _can_edit_logo(user, airline: Airline) -> bool:
    """NOVAS_CIAS_20261221: a logo das companhias padrão também pode ser trocada
    pelo administrador/gerente (cadastros personalizados seguem _can_manage)."""
    if not airline.builtin:
        return _can_manage(user, airline)
    if user.company_id:
        return user.role in {"admin", "gerente"}
    return True


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    value = str(value or "")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _blob_logo_route(blob_url: str) -> str:
    return f"airlines/logo-file/{_b64url_encode(blob_url.encode('utf-8'))}"


def _blob_url_from_logo_path(path: str | None) -> str | None:
    value = str(path or "").strip()
    marker = "airlines/logo-file/"
    if not value.startswith(marker):
        return None
    try:
        return _b64url_decode(value[len(marker):]).decode("utf-8")
    except Exception:
        return None


def _valid_blob_logo_url(blob_url: str) -> bool:
    try:
        parsed = urlparse(str(blob_url or "").strip())
    except Exception:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return host.endswith(".private.blob.vercel-storage.com") or host.endswith(".blob.vercel-storage.com")


def _delete_airline_logo(path: str | None) -> None:
    blob_url = _blob_url_from_logo_path(path)
    if blob_url:
        try:
            blob_delete(blob_url)
        except Exception:
            # A troca/remoção da logo não deve falhar só porque o arquivo antigo
            # já não existe no Blob.
            pass
        return
    delete_relative_upload(path)


async def _save_logo(upload: UploadFile | None, user, *, prefix: str = "airline") -> str | None:
    if upload is None or not getattr(upload, "filename", None):
        return None

    # Em localhost continuamos usando uploads/airlines. No Vercel, se o Blob
    # estiver conectado, a imagem vai para armazenamento persistente.
    if not blob_ready():
        return await save_upload_image(
            upload,
            AIRLINE_UPLOAD_DIR,
            max_bytes=4 * 1024 * 1024,
            allowed_extensions=AIRLINE_IMAGE_EXTENSIONS,
            filename_prefix=prefix,
        )

    filename = str(upload.filename or "").strip()
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext not in AIRLINE_IMAGE_EXTENSIONS:
        allowed = ", ".join(sorted(AIRLINE_IMAGE_EXTENSIONS))
        raise ValueError(f"Formato de imagem não permitido. Use: {allowed}.")

    content = await upload.read()
    if not content:
        raise ValueError("A imagem enviada está vazia.")
    if len(content) > 4 * 1024 * 1024:
        raise ValueError("A imagem deve ter no máximo 4 MB.")

    content_type = str(getattr(upload, "content_type", "") or "").strip().lower()
    if not content_type.startswith("image/"):
        content_type = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".svg": "image/svg+xml",
        }.get(ext, "application/octet-stream")

    if getattr(user, "company_id", None):
        root = f"companies/{int(user.company_id)}/logos/airlines"
    else:
        root = f"users/{int(user.id)}/logos/airlines"
    pathname = f"{root}/{prefix}-{int(time.time())}-{uuid.uuid4().hex[:10]}{ext}"

    try:
        result = blob_put(pathname, content, content_type)
    except Exception as exc:
        raise ValueError(f"Não foi possível salvar a logo no Vercel Blob: {exc}") from exc

    blob_url = str(result.get("url") or result.get("downloadUrl") or "").strip()
    if not blob_url or not _valid_blob_logo_url(blob_url):
        raise ValueError("O Vercel Blob não devolveu uma URL válida para a logo.")
    return _blob_logo_route(blob_url)


def _parse_fields(raw: str) -> list[dict]:
    try:
        fields = json.loads(raw or "[]")
    except json.JSONDecodeError as exc:
        raise ValueError("A lista de campos está inválida.") from exc
    if not isinstance(fields, list):
        raise ValueError("Os campos enviados são inválidos.")

    clean: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(fields):
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        label = str(item.get("label") or "").strip()
        field_type = str(item.get("field_type") or "number").strip()
        if not key or not label:
            continue
        if not _IDENTIFIER.match(key):
            raise ValueError(f"A chave '{key}' não é válida. Use letras, números e _; não comece com número.")
        if key in seen:
            raise ValueError(f"A chave '{key}' foi repetida.")
        if key in {"passageiros", "bebes", "bagagens"}:
            raise ValueError(f"A chave '{key}' é reservada pelo sistema.")
        seen.add(key)
        clean.append(
            {
                "key": key,
                "label": label,
                "field_type": field_type if field_type in {"number", "integer", "percent", "text", "select", "miles", "money"} else "number",
                "default_value": str(item.get("default_value") or "0"),
                "required": bool(item.get("required")),
                "min_value": item.get("min_value"),
                "max_value": item.get("max_value"),
                "step": item.get("step"),
                "help_text": str(item.get("help_text") or "").strip() or None,
                "options": item.get("options") if isinstance(item.get("options"), list) else None,
                "order_index": index,
            }
        )
    return clean


def _add_fields(db: Session, calc_type: CalculationType, fields: list[dict]) -> None:
    for item in fields:
        db.add(
            CalculationField(
                calculation_type_id=calc_type.id,
                key=item["key"],
                label=item["label"],
                field_type=item["field_type"],
                default_value=item["default_value"],
                required=item["required"],
                min_value=float(item["min_value"]) if item["min_value"] not in {None, ""} else None,
                max_value=float(item["max_value"]) if item["max_value"] not in {None, ""} else None,
                step=float(item["step"]) if item["step"] not in {None, ""} else None,
                help_text=item["help_text"],
                options_json=json.dumps(item["options"], ensure_ascii=False) if item["options"] else None,
                order_index=item["order_index"],
            )
        )


@router.get("")
def airline_list(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    ensure_catalog_airlines(db)
    airlines = db.scalars(
        select(Airline)
        .where(Airline.active.is_(True), _visibility(user))
        .options(selectinload(Airline.calculation_types))
        .order_by(Airline.builtin.desc(), Airline.name)
    ).all()
    # Programas de milhas primeiro, depois companhias aéreas, sistemas e consolidadoras.
    group_order = {key: index for index, (key, _label) in enumerate(CATALOG_GROUPS)}
    airlines = sorted(airlines, key=lambda item: (group_order.get(catalog_group(item), 9), not item.builtin, (item.name or "").lower()))
    return templates.TemplateResponse(request, "airlines/list.html", context(request, user=user, airlines=airlines, catalog_categories=CATALOG_CATEGORIES, catalog_kinds=CATALOG_KINDS, catalog_logo_urls={item.id: _catalog_logo(item) for item in airlines}))


MILES_MODEL = {
    "calculation_name": "Milhas + taxas",
    "description": "Milhas multiplicadas pelo valor do milheiro, mais as taxas de embarque.",
    "formula": "(milhas / 1000 * milheiro) + taxa",
    "fields": [
        {"key": "milhas", "label": "Milhas", "field_type": "number", "default_value": "0", "required": True, "min_value": 0, "max_value": None, "step": 1, "help_text": "Quantidade total de milhas da emissão", "options": None},
        {"key": "milheiro", "label": "Valor do milheiro (R$)", "field_type": "number", "default_value": "0", "required": True, "min_value": 0, "max_value": None, "step": 0.01, "help_text": "Preço de 1.000 milhas", "options": None},
        {"key": "taxa", "label": "Taxas (R$)", "field_type": "number", "default_value": "0", "required": False, "min_value": 0, "max_value": None, "step": 0.01, "help_text": "Taxas de embarque", "options": None},
    ],
}
TARIFF_MODEL = {
    "calculation_name": "Tarifa com desconto",
    "description": "Retira da tarifa informada o percentual de desconto definido.",
    "formula": "tarifa - (tarifa * desconto_percentual / 100)",
    "fields": [
        {"key": "tarifa", "label": "Tarifa informada", "field_type": "number", "default_value": "0", "required": True, "min_value": 0, "max_value": None, "step": 0.01, "help_text": None, "options": None},
        {"key": "desconto_percentual", "label": "Desconto da tarifa (%)", "field_type": "percent", "default_value": "0", "required": False, "min_value": 0, "max_value": 100, "step": 0.01, "help_text": None, "options": None},
    ],
}


def _builder_page(request: Request, db: Session, user, *, draft: dict | None = None, error: str = "", status_code: int = 200):
    draft = draft or {}
    kind = draft.get("catalog_kind") or str(request.query_params.get("tipo") or "miles")
    if kind not in _KIND_TO_CATEGORY:
        kind = "miles"
    return templates.TemplateResponse(
        request,
        "airlines/form.html",
        context(
            request,
            user=user,
            catalog_kinds=CATALOG_KINDS,
            partner_airlines=_visible_partner_airlines(db, user),
            draft=draft,
            selected_kind=kind,
            builder_models={"miles": MILES_MODEL, "tariff": TARIFF_MODEL},
            form_error=error,
        ),
        status_code=status_code,
    )


@router.get("/new")
def new_airline_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if user.company_id and user.role not in {"admin", "gerente"}:
        flash(request, "Somente administradores e gerentes podem criar cadastros para a empresa.", "error")
        return RedirectResponse("/airlines", status_code=303)
    return _builder_page(request, db, user)


@router.post("/formula-preview")
async def formula_preview(request: Request, db: Session = Depends(get_db)):
    """Teste instantâneo da fórmula na tela de criação (não salva nada)."""
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "Sessão expirada."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Dados inválidos."}, status_code=400)
    try:
        fields = _parse_fields(json.dumps(body.get("fields") or []))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)})
    formula = str(body.get("formula") or "").strip()[:2000]
    allowed = {item["key"] for item in fields} | {"passageiros", "bebes", "bagagens"}
    valid, message = validate_formula(formula, allowed)
    if not valid:
        return JSONResponse({"ok": False, "error": message})
    raw_values = body.get("values") if isinstance(body.get("values"), dict) else {}
    values = {"passageiros": raw_values.get("passageiros") or 1, "bebes": 0, "bagagens": 0}
    for item in fields:
        values[item["key"]] = raw_values.get(item["key"], item["default_value"]) or 0
    try:
        result = evaluate_formula(formula, values)
    except (FormulaError, ZeroDivisionError, OverflowError, ValueError) as exc:
        return JSONResponse({"ok": False, "error": str(exc) or "Não foi possível calcular."})
    return JSONResponse({"ok": True, "result": round(float(result), 2)})


@router.post("/new")
async def create_airline(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if user.company_id and user.role not in {"admin", "gerente"}:
        flash(request, "Você não tem permissão para criar cadastros.", "error")
        return RedirectResponse("/airlines", status_code=303)

    form = await request.form()
    draft = {key: str(form.get(key) or "") for key in ("name", "color", "catalog_kind", "market_scope", "calculation_name", "apply_mode", "description", "formula", "fields_json")}

    def fail(message: str):
        # Mostra o erro mantendo tudo o que foi preenchido (antes a tela voltava vazia).
        return _builder_page(request, db, user, draft=draft, error=message, status_code=400)

    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        return fail("Sua sessão expirou. Confira os dados e clique em salvar novamente.")

    name = " ".join(str(form.get("name") or "").split())[:180]
    if len(name) < 2:
        return fail("Informe o nome do cadastro (mínimo 2 letras).")
    try:
        if form.get("catalog_kind"):
            catalog_category, catalog_display = _catalog_kind(form.get("catalog_kind"))
        else:
            catalog_category, catalog_display = _catalog_category(form.get("catalog_category")), None
    except ValueError as exc:
        return fail(str(exc))
    calc_name = str(form.get("calculation_name") or "").strip()[:120] or "Cálculo padrão"
    apply_mode = str(form.get("apply_mode") or "total")
    color = str(form.get("color") or "#24b7d3")
    market_scope = str(form.get("market_scope") or "both").strip().lower()
    if market_scope not in {"national", "international", "both"}:
        market_scope = "both"
    try:
        partner_names = _parse_partner_names(form, _visible_partner_airlines(db, user))
    except ValueError as exc:
        return fail(str(exc))
    try:
        fields = _parse_fields(str(form.get("fields_json") or "[]"))
    except ValueError as exc:
        return fail(str(exc))

    model = MILES_MODEL if catalog_display == "miles" else TARIFF_MODEL
    formula = str(form.get("formula") or "").strip() or model["formula"]
    if not fields:
        fields = [dict(item, order_index=index) for index, item in enumerate(model["fields"])]

    allowed_variables = {item["key"] for item in fields} | {"passageiros", "bebes", "bagagens"}
    valid, message = validate_formula(formula, allowed_variables)
    if not valid:
        return fail(f"Fórmula inválida: {message}")

    duplicate = db.scalar(
        select(Airline.id).where(Airline.active.is_(True), _visibility(user), Airline.name.ilike(name)).limit(1)
    )
    if duplicate:
        return fail(f"Já existe um cadastro chamado '{name}'. Use outro nome ou edite o existente.")

    upload = form.get("logo")
    try:
        logo_path = await _save_logo(upload if getattr(upload, "filename", None) else None, user)
    except ValueError as exc:
        return fail(f"{exc} O cadastro não foi salvo; escolha outra imagem ou remova a logo.")

    airline = Airline(
        owner_company_id=user.company_id,
        owner_user_id=None if user.company_id else user.id,
        name=name,
        slug=f"{slugify(name)}-{secrets.token_hex(3)}",
        logo_path=logo_path,
        color=color if re.match(r"^#[0-9A-Fa-f]{6}$", color) else "#24b7d3",
        engine_type="formula",
        catalog_category=catalog_category,
        catalog_display=catalog_display,
        market_scope=market_scope,
        partner_airlines_json=json.dumps(partner_names, ensure_ascii=False),
        active=True,
        builtin=False,
    )
    db.add(airline)
    db.flush()

    calc_type = CalculationType(
        airline_id=airline.id,
        name=calc_name,
        slug=f"{slugify(calc_name)}-{secrets.token_hex(2)}",
        description=str(form.get("description") or "").strip() or None,
        formula=formula,
        apply_mode="per_passenger" if apply_mode == "per_passenger" else "total",
        active=True,
        is_default=True,
    )
    db.add(calc_type)
    db.flush()
    _add_fields(db, calc_type, fields)
    db.commit()

    label = dict((key, label) for key, label, _hint in CATALOG_KINDS).get(str(form.get("catalog_kind") or ""), "Cadastro")
    flash(request, f"{label} '{name}' criado com sucesso. Ele já aparece no catálogo e na calculadora.", "success")
    return RedirectResponse(f"/airlines/{airline.id}", status_code=303)


@router.get("/logo-file/{blob_ref}")
def serve_private_airline_logo(blob_ref: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return Response(status_code=401)

    try:
        blob_url = _b64url_decode(blob_ref).decode("utf-8")
    except Exception:
        return Response(status_code=404)
    if not _valid_blob_logo_url(blob_url):
        return Response(status_code=404)

    stored_path = _blob_logo_route(blob_url)
    airline = db.scalar(select(Airline).where(Airline.logo_path == stored_path, _visibility(user)))
    if airline is None:
        return Response(status_code=404)

    try:
        content, content_type = blob_get(blob_url)
    except Exception:
        return Response(status_code=404)

    return Response(
        content=content,
        media_type=content_type or "image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/{airline_id}")
def manage_airline(airline_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.scalar(
        select(Airline)
        .where(Airline.id == airline_id, _visibility(user))
        .options(selectinload(Airline.calculation_types).selectinload(CalculationType.fields))
    )
    if airline is None:
        flash(request, "Companhia não encontrada.", "error")
        return RedirectResponse("/airlines", status_code=303)
    partner_airlines = _visible_partner_airlines(db, user, exclude_id=airline.id)
    saved_names = _saved_partner_names(airline)
    available_names = {partner.name.strip().casefold() for partner in partner_airlines}
    selected_partner_names = [name for name in saved_names if name.casefold() in available_names]
    manual_partner_names = [name for name in saved_names if name.casefold() not in available_names]
    return templates.TemplateResponse(request, "airlines/manage.html",
        context(
            request, user=user, airline=airline, can_manage=_can_manage(user, airline),
            catalog_categories=CATALOG_CATEGORIES, catalog_kinds=CATALOG_KINDS,
            catalog_logo_url=_catalog_logo(airline),
            partner_airlines=partner_airlines,
            selected_partner_names=selected_partner_names,
            manual_partner_names=manual_partner_names,
        ),
    )


@router.post("/sync-catalog")
async def sync_builtin_catalog(request: Request, db: Session = Depends(get_db)):
    """NOVAS_CIAS_20261221: no site (Vercel) o catálogo padrão não é atualizado no
    cold start. O administrador atualiza aqui: cria as companhias padrão que
    faltam e reativa as do catálogo, sem mexer em logos e cálculos já editados."""
    from ..services.seed import seed_builtin_airlines
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/airlines", status_code=303)
    if user.company_id and user.role not in {"admin", "gerente"}:
        flash(request, "Só o administrador ou gerente pode atualizar o catálogo.", "error")
        return RedirectResponse("/airlines", status_code=303)
    before = db.scalar(select(func.count(Airline.id)).where(Airline.builtin.is_(True))) or 0
    seed_builtin_airlines(db)
    from ..services.travel_data import AIRLINE_OPTIONS
    catalog_slugs = {str(item.get("slug") or "") for item in AIRLINE_OPTIONS}
    for airline in db.scalars(select(Airline).where(Airline.builtin.is_(True), Airline.active.is_(False))).all():
        if airline.slug in catalog_slugs:
            airline.active = True
    db.commit()
    after = db.scalar(select(func.count(Airline.id)).where(Airline.builtin.is_(True))) or 0
    flash(request, f"Catálogo atualizado: {max(0, after - before)} companhia(s) nova(s).", "success")
    return RedirectResponse("/airlines", status_code=303)


@router.post("/{airline_id}/rename")
async def rename_catalog_item(airline_id: int, request: Request, db: Session = Depends(get_db)):
    """Renomeia apenas cadastros personalizados do próprio usuário/empresa."""
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_manage(user, airline):
        flash(request, "Você não tem permissão para renomear este cadastro.", "error")
        return RedirectResponse("/airlines", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Atualize a página e tente novamente.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    name = " ".join(str(form.get("name") or "").split()).strip()
    if not 2 <= len(name) <= 180:
        flash(request, "O nome deve ter de 2 a 180 caracteres.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    # Evita nomes duplicados na mesma empresa ou entre itens do mesmo usuário.
    others = db.scalars(
        select(Airline).where(Airline.id != airline_id, Airline.active.is_(True), _visibility(user))
    ).all()
    if any(item.name.strip().casefold() == name.casefold() for item in others):
        flash(request, "Já existe um cadastro com esse nome.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    airline.name = name
    # Não alterar slug ou IDs: fórmulas e histórico continuam vinculados.
    db.commit()
    flash(request, "Nome atualizado com sucesso.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


@router.post("/{airline_id}/types/{type_id}/rename-tab")
async def rename_calculation_tab(airline_id: int, type_id: int, request: Request, db: Session = Depends(get_db)):
    """ABAS_POR_CATEGORIA_20261221: renomeia a aba (tipo de cálculo) de sistema/consolidadora."""
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "Faça login novamente."}, status_code=401)
    airline = db.get(Airline, airline_id)
    calc_type = db.get(CalculationType, type_id)
    if airline is None or calc_type is None or calc_type.airline_id != airline.id:
        return JSONResponse({"ok": False, "error": "Aba não encontrada."}, status_code=404)
    if not _can_manage(user, airline):
        return JSONResponse({"ok": False, "error": "Só o administrador ou gerente da empresa pode renomear esta aba."}, status_code=403)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "error": "Sessão expirada. Atualize a página e tente novamente."}, status_code=400)
    name = " ".join(str(form.get("name") or "").split()).strip()
    if not 2 <= len(name) <= 120:
        return JSONResponse({"ok": False, "error": "O nome deve ter de 2 a 120 caracteres."}, status_code=400)
    calc_type.name = name  # slug e ID não mudam: histórico continua ligado
    db.commit()
    return JSONResponse({"ok": True, "name": name})


@router.post("/{airline_id}/profile")
async def update_airline_profile(airline_id: int, request: Request, db: Session = Depends(get_db)):
    """Persist the operation scope and partner choices for custom airlines."""
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_manage(user, airline):
        flash(request, "Você não tem permissão para alterar esta companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Atualize a página e tente novamente.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    market_scope = str(form.get("market_scope") or "").strip().lower()
    if market_scope not in {"national", "international", "both"}:
        flash(request, "Selecione uma atuação válida.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    try:
        partners = _parse_partner_names(
            form, _visible_partner_airlines(db, user, exclude_id=airline.id)
        )
    except ValueError as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    airline.market_scope = market_scope
    airline.partner_airlines_json = json.dumps(partners, ensure_ascii=False)
    db.commit()
    flash(request, "Operação salva com sucesso.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


@router.post("/{airline_id}/category")
async def update_catalog_category(airline_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_manage(user, airline):
        flash(request, "A categoria das companhias originais não pode ser alterada.", "error")
        return RedirectResponse("/airlines", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Atualize a página e tente novamente.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    try:
        if form.get("catalog_kind"):
            category, display = _catalog_kind(form.get("catalog_kind"))
        else:
            category, display = _catalog_category(form.get("catalog_category")), None
    except ValueError as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    airline.catalog_category = category
    airline.catalog_display = display
    db.commit()
    flash(request, "Categoria atualizada com sucesso.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


@router.post("/{airline_id}/logo")
async def update_airline_logo(airline_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_edit_logo(user, airline):
        flash(request, "Só o administrador ou gerente pode trocar a logo dessa companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    upload = form.get("logo")
    try:
        logo_path = await _save_logo(upload if getattr(upload, "filename", None) else None, user, prefix=f"airline-{airline.id}")
    except ValueError as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)
    if not logo_path:
        flash(request, "Selecione uma imagem.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    old_path = airline.logo_path
    airline.logo_path = logo_path
    db.commit()
    _delete_airline_logo(old_path)
    flash(request, "Logo da companhia atualizada e salva.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


@router.post("/{airline_id}/logo/remove")
async def remove_airline_logo(airline_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_edit_logo(user, airline):
        flash(request, "Só o administrador ou gerente pode trocar a logo dessa companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    old_path = airline.logo_path
    airline.logo_path = None
    db.commit()
    _delete_airline_logo(old_path)
    flash(request, "Logo removida.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


@router.post("/{airline_id}/types")
async def add_calculation_type(airline_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    airline = db.get(Airline, airline_id)
    if airline is None or not _can_manage(user, airline):
        flash(request, "Você não pode alterar essa companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    name = str(form.get("calculation_name") or "").strip()
    formula = str(form.get("formula") or "").strip()
    apply_mode = str(form.get("apply_mode") or "total")
    try:
        fields = _parse_fields(str(form.get("fields_json") or "[]"))
    except ValueError as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    if not name or not formula or not fields:
        flash(request, "Informe o nome, a fórmula e ao menos um campo.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    allowed_variables = {item["key"] for item in fields} | {"passageiros", "bebes", "bagagens"}
    valid, message = validate_formula(formula, allowed_variables)
    if not valid:
        flash(request, f"Fórmula inválida: {message}", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    calc_type = CalculationType(
        airline_id=airline.id,
        name=name,
        slug=f"{slugify(name)}-{secrets.token_hex(2)}",
        description=str(form.get("description") or "").strip() or None,
        formula=formula,
        apply_mode="per_passenger" if apply_mode == "per_passenger" else "total",
        active=True,
        is_default=False,
    )
    db.add(calc_type)
    db.flush()
    _add_fields(db, calc_type, fields)
    db.commit()
    flash(request, "Novo tipo de cálculo criado.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)


# Editor de programas customizados anteriormente ausente do roteador ativo.
def _field_to_payload(field: CalculationField) -> dict:
    options = None
    if field.options_json:
        try:
            parsed = json.loads(field.options_json)
            if isinstance(parsed, list):
                options = parsed
        except Exception:
            options = None
    return {
        "key": field.key,
        "label": field.label,
        "field_type": field.field_type,
        "default_value": field.default_value or "0",
        "required": bool(field.required),
        "min_value": field.min_value,
        "max_value": field.max_value,
        "step": field.step,
        "help_text": field.help_text or "",
        "options": options,
    }




@router.get("/{airline_id}/types/{type_id}/edit")
def edit_calculation_type_page(airline_id: int, type_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    airline = db.scalar(
        select(Airline)
        .where(Airline.id == airline_id, _visibility(user))
        .options(selectinload(Airline.calculation_types).selectinload(CalculationType.fields))
    )
    if airline is None or not _can_manage(user, airline):
        flash(request, "Você não pode alterar essa companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    calc_type = next((item for item in airline.calculation_types if item.id == type_id and item.active), None)
    if calc_type is None or calc_type.legacy_key:
        flash(request, "Essa lógica não pode ser editada.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    initial_fields = [_field_to_payload(field) for field in calc_type.fields]
    return templates.TemplateResponse(
        request,
        "airlines/type_edit.html",
        context(
            request,
            user=user,
            airline=airline,
            calc_type=calc_type,
            initial_fields=initial_fields,
            formula_value=calc_type.formula or "(milhas * milheiro) + taxa",
            converting_legacy=False,
        ),
    )


@router.post("/{airline_id}/types/{type_id}/edit")
async def update_calculation_type(airline_id: int, type_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    airline = db.scalar(
        select(Airline)
        .where(Airline.id == airline_id, _visibility(user))
        .options(selectinload(Airline.calculation_types).selectinload(CalculationType.fields))
    )
    if airline is None or not _can_manage(user, airline):
        flash(request, "Você não pode alterar essa companhia.", "error")
        return RedirectResponse("/airlines", status_code=303)

    calc_type = next((item for item in airline.calculation_types if item.id == type_id and item.active), None)
    if calc_type is None or calc_type.legacy_key:
        flash(request, "Essa lógica não pode ser editada.", "error")
        return RedirectResponse(f"/airlines/{airline_id}", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Tente novamente.", "error")
        return RedirectResponse(f"/airlines/{airline_id}/types/{type_id}/edit", status_code=303)

    name = str(form.get("calculation_name") or "").strip()
    formula = str(form.get("formula") or "").strip()
    apply_mode = str(form.get("apply_mode") or "total")
    description = str(form.get("description") or "").strip() or None

    try:
        fields = _parse_fields(str(form.get("fields_json") or "[]"))
    except ValueError as exc:
        flash(request, str(exc), "error")
        return RedirectResponse(f"/airlines/{airline_id}/types/{type_id}/edit", status_code=303)

    if not name or not formula or not fields:
        flash(request, "Informe o nome, a fórmula e ao menos um campo.", "error")
        return RedirectResponse(f"/airlines/{airline_id}/types/{type_id}/edit", status_code=303)

    allowed_variables = {item["key"] for item in fields} | {"passageiros", "bebes", "bagagens"}
    valid, message = validate_formula(formula, allowed_variables)
    if not valid:
        flash(request, f"Fórmula inválida: {message}", "error")
        return RedirectResponse(f"/airlines/{airline_id}/types/{type_id}/edit", status_code=303)

    calc_type.name = name
    calc_type.description = description
    calc_type.formula = formula
    calc_type.apply_mode = "per_passenger" if apply_mode == "per_passenger" else "total"

    for old_field in list(calc_type.fields):
        db.delete(old_field)
    db.flush()
    _add_fields(db, calc_type, fields)
    db.commit()

    flash(request, "Lógica de cálculo atualizada com sucesso.", "success")
    return RedirectResponse(f"/airlines/{airline_id}", status_code=303)



