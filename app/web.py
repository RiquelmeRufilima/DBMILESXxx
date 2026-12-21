from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import object_session

from .models import CompanyTask

from .config import TEMPLATES_DIR
from .security import ensure_csrf_token


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
from .services.realtime import avatar_url
templates.env.globals["avatar_url"] = avatar_url
from .services import seo as _seo  # noqa: E402
templates.env.globals["page_seo"] = _seo.page_seo
templates.env.globals["ga_measurement_id"] = _seo.ga_measurement_id
templates.env.globals["google_site_verification"] = _seo.google_site_verification



ROLE_LABELS = {
    "admin": "Administrador",
    "gerente": "Gerente",
    "membro": "Consultor",
}

THEME_PRESETS = {
    "ocean": {"name":"Oceano","primary":"#26c5e6","secondary":"#2f7cf6","deep":"#082238","soft":"#eaf8ff"},
    "royal": {"name":"Azul Royal","primary":"#4f8cff","secondary":"#6d5dfc","deep":"#101f4a","soft":"#eef2ff"},
    "emerald": {"name":"Esmeralda","primary":"#28d6a0","secondary":"#0fb6b0","deep":"#07352f","soft":"#e9fbf6"},
    "violet": {"name":"Violeta","primary":"#a56cff","secondary":"#6f7cff","deep":"#26183f","soft":"#f4efff"},
    "sunset": {"name":"Pôr do Sol","primary":"#ff9f43","secondary":"#ff5f7a","deep":"#3c2118","soft":"#fff3e9"},
    "graphite": {"name":"Grafite","primary":"#8fa6bc","secondary":"#5f748b","deep":"#1b2632","soft":"#f1f4f7"},
}


def parse_number(value, default: float = 0.0) -> float:
    """Converte números salvos em formatos variados sem derrubar a tela.

    Aceita 1200.5, "1200.50", "1.200,50", "R$ 1.200,50", "1,5" e None.
    Qualquer valor inválido (texto, dict, lista, NaN/infinito) vira ``default``.
    """
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        text = re.sub(r"[^\d,.\-]", "", text)
        if not text or text in {"-", ",", "."}:
            return default
        if "," in text and "." in text:
            # O separador que aparece por último é o decimal.
            if text.rfind(",") > text.rfind("."):
                text = text.replace(".", "").replace(",", ".")
            else:
                text = text.replace(",", "")
        elif "," in text:
            text = text.replace(".", "").replace(",", ".")
        elif text.count(".") > 1:
            text = text.replace(".", "")
        try:
            number = float(text)
        except ValueError:
            return default
    if math.isnan(number) or math.isinf(number):
        return default
    return number


def money(value, currency: str = "BRL") -> str:
    symbols = {"BRL": "R$", "USD": "US$", "EUR": "€", "GBP": "£"}
    currency = str(currency or "BRL").strip().upper() or "BRL"
    number = parse_number(value)
    formatted = f"{number:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{symbols.get(currency, currency)} {formatted}"


def percent_br(value, digits: int = 2) -> str:
    """Percentual no padrão brasileiro: 27,50."""
    number = parse_number(value)
    return f"{number:,.{int(digits)}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def commercial_meta(value) -> dict:
    """Metadados comerciais (entrada Pix, ancoragem, maquininha) sempre como dict.

    O campo ``observations`` também recebe texto livre das observações do PDF;
    nesses casos não existe metadado e a tela não pode quebrar.
    """
    if isinstance(value, dict):
        return value
    if value in (None, ""):
        return {}
    try:
        parsed = json.loads(str(value))
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def commercial_meta_json(value) -> str:
    meta = commercial_meta(value)
    safe = {
        "anchor_value": parse_number(meta.get("anchor_value")),
        "machine_name": str(meta.get("machine_name") or "")[:120],
        "entry_amount": parse_number(meta.get("entry_amount")),
        "payment_options": payment_options(meta),
    }
    return json.dumps(safe, ensure_ascii=False)


PAYMENT_OPTION_MODES = {"cash", "no_interest", "with_interest"}


def payment_options(value) -> list[dict]:
    """FORMAS_PAGAMENTO_20261217: opções de pagamento extras salvas no lucro."""
    raw = commercial_meta(value).get("payment_options") if not isinstance(value, list) else value
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for item in raw[:6]:
        if not isinstance(item, dict):
            continue
        mode = str(item.get("mode") or "")
        if mode not in PAYMENT_OPTION_MODES:
            continue
        try:
            times = int(float(str(item.get("installments") or 1).replace(",", ".")))
        except ValueError:
            times = 1
        times = 1 if mode == "cash" else max(1, min(24, times))
        total = round(max(0.0, parse_number(item.get("total"))), 2)
        if total <= 0:
            continue
        machine = "" if mode == "cash" else " ".join(str(item.get("machine_name") or "").split())[:80]
        out.append({"mode": mode, "installments": times, "total": total, "machine_name": machine})
    return out


def _brl(value: float) -> str:
    return "R$ " + f"{float(value or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def payment_alt_lines(value, sale: float = 0.0) -> list[str]:
    """OUTRA_FORMA_PAGAMENTO_20261221: a 2ª condição de pagamento (tela da mensagem)."""
    alt = commercial_meta(value).get("payment_alt")
    if not isinstance(alt, dict) or alt.get("enabled") is False:
        return []
    sale = max(0.0, parse_number(sale))
    entry = min(sale, max(0.0, parse_number(alt.get("entry_amount"))))
    rest = max(0.0, sale - entry)
    cards = []
    if alt.get("show_free"):
        n = max(2, min(15, int(parse_number(alt.get("free_n")) or 3)))
        cards.append(f"{n}x de {_brl(rest / n)} sem juros")
    if alt.get("show_interest"):
        n = max(2, min(15, int(parse_number(alt.get("interest_n")) or 12)))
        total = parse_number(alt.get("interest_total")) or parse_number(alt.get("interest_total_calc")) or rest
        cards.append(f"{n}x de {_brl(total / n)} com juros (total {_brl(total + entry)})")
    lines = []
    if alt.get("show_cash") and sale > 0:
        lines.append(f"À vista: {_brl(sale)}")
    if entry > 0 and cards:
        lines.extend(f"Entrada de {_brl(entry)} no Pix + {c} no cartão" for c in cards)
    else:
        lines.extend(f"Cartão: {c}" for c in cards)
    return lines


def payment_option_lines(value) -> list[str]:
    lines = []
    for opt in payment_options(value):
        n, total = opt["installments"], opt["total"]
        if opt["mode"] == "cash":
            lines.append(f"À vista no Pix: {_brl(total)}")
        else:
            word = "sem juros" if opt["mode"] == "no_interest" else "com juros"
            lines.append(f"{n}x de {_brl(total / n)} {word}" + (f" (total {_brl(total)})" if n > 1 else ""))
    return lines


def entry_amount(value) -> float:
    return max(0.0, parse_number(commercial_meta(value).get("entry_amount")))


def date_br(value) -> str:
    if not value:
        return "—"
    if isinstance(value, (datetime, date)):
        return value.strftime("%d/%m/%Y")
    text = str(value).strip()
    date_part = text[:10]
    parts = date_part.split("-")
    if len(parts) == 3 and len(parts[0]) == 4:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return text


# Horário de Brasília. O banco grava em UTC (datetime.utcnow). O Brasil não tem
# horário de verão desde 2019, então UTC-3 fixo é exato e não depende do tzdata.
BRT = timezone(timedelta(hours=-3), "BRT")


def to_brt(value):
    """Converte um datetime gravado em UTC (sem fuso) para o horário de Brasília."""
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(BRT)


def brt(value, fmt: str = "%d/%m/%Y %H:%M") -> str:
    """Filtro Jinja: {{ item.created_at|brt('%d/%m %H:%M') }}"""
    if not value:
        return ""
    if isinstance(value, datetime):
        return to_brt(value).strftime(fmt)
    return str(value)


def iso_utc(value) -> str | None:
    """ISO com fuso (+00:00) para o JavaScript converter certo no navegador."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def date_time_br(value, time_value=None) -> str:
    """Exibe data e horário no padrão brasileiro, separados por um traço."""
    if isinstance(value, datetime):
        return to_brt(value).strftime("%d/%m/%Y - %H:%M")
    date_text = "" if value in (None, "") else date_br(value)
    if date_text == "—":
        date_text = ""
    time_text = str(time_value or "").strip()[:5]
    if not time_text and value not in (None, ""):
        raw = str(value).strip().replace("T", " ")
        if len(raw) >= 16 and ":" in raw[10:]:
            time_text = raw[11:16]
    if date_text and time_text:
        return f"{date_text} - {time_text}"
    return date_text or time_text or "—"


templates.env.filters["money"] = money
from .services.travel_data import IATA_CITY_GROUPS, airport_city_label, BR_AIRPORT_CODES, br_airport_utc_offset  # noqa: E402
# Fusos fixos dos aeroportos brasileiros (sem horário de verão) para calcular a duração na tela.
templates.env.globals["br_airport_offsets"] = {code: br_airport_utc_offset(code) for code in sorted(BR_AIRPORT_CODES)}
templates.env.filters["airport_city"] = airport_city_label


_MILES_FIELD_KEYS = {"milhas", "pontos", "milheiro", "milhas_ida", "milhas_volta"}


def catalog_group(airline) -> str:
    """Grupo de exibição do cadastro: miles | airlines | systems | consolidators.

    A categoria salva continua "airlines" para companhias e programas; aqui ela
    é separada em "Programas de milhas" e "Companhias aéreas":
    - padrão do sistema: conforme o organograma (MILES_AIRLINE_SLUGS);
    - personalizada: tem algum tipo de cálculo ativo com campo de milhas/pontos.
    """
    from .services.travel_data import MILES_AIRLINE_SLUGS

    category = str(getattr(airline, "catalog_category", "") or "airlines")
    if getattr(airline, "builtin", False):
        category = "airlines"
    if category != "airlines":
        return category
    if getattr(airline, "builtin", False):
        return "miles" if getattr(airline, "slug", "") in MILES_AIRLINE_SLUGS else "airlines"
    chosen = str(getattr(airline, "catalog_display", "") or "")
    if chosen in {"miles", "airlines"}:
        return chosen
    try:
        for calc_type in getattr(airline, "calculation_types", None) or []:
            if not getattr(calc_type, "active", True) or getattr(calc_type, "legacy_key", None) == "valor_site":
                continue
            if getattr(calc_type, "legacy_key", None):
                return "miles"
            if any(str(getattr(field, "key", "")).lower() in _MILES_FIELD_KEYS for field in getattr(calc_type, "fields", None) or []):
                return "miles"
    except Exception:
        pass
    return "airlines"


CATALOG_GROUPS = (
    ("miles", "Programas de milhas"),
    ("airlines", "Companhias aéreas"),
    ("systems", "Sistemas"),
    ("consolidators", "Consolidadoras e Operadoras"),
)
templates.env.filters["catalog_group"] = catalog_group


def logo_url(path) -> str:
    """Endereço pronto para <img src>: aceita caminho relativo, absoluto ou URL."""
    value = str(path or "").strip()
    if not value:
        return ""
    if value.startswith(("https://", "http://", "data:image/")):
        return value
    return "/" + value.lstrip("/")


templates.env.filters["logo_url"] = logo_url
templates.env.globals["catalog_groups"] = CATALOG_GROUPS
templates.env.globals["iata_city_groups"] = IATA_CITY_GROUPS
templates.env.filters["percent_br"] = percent_br
templates.env.filters["commercial_meta"] = commercial_meta
templates.env.filters["commercial_meta_json"] = commercial_meta_json
templates.env.filters["payment_option_lines"] = payment_option_lines
templates.env.filters["payment_alt_lines"] = payment_alt_lines
templates.env.filters["entry_amount"] = entry_amount
templates.env.filters["date_br"] = date_br
templates.env.filters["date_time_br"] = date_time_br
templates.env.filters["brt"] = brt
templates.env.filters["role_label"] = lambda value: ROLE_LABELS.get(str(value or "membro"), str(value or "Membro").title())
def safe_from_json(value, default=None):
    """Filtro tolerante para bancos antigos ou campos JSON parcialmente corrompidos."""
    fallback = [] if default is None else default
    if value in (None, ""):
        return fallback
    if isinstance(value, (list, dict)):
        return value
    try:
        parsed = json.loads(str(value))
        return parsed if isinstance(parsed, (list, dict)) else fallback
    except Exception:
        return fallback


templates.env.filters["from_json"] = safe_from_json


def company_member_names(user) -> list[str]:
    """Nomes dos usuários ativos da mesma empresa (para selects de responsável).

    Sem empresa, devolve só o próprio usuário. Nunca derruba a página.
    """
    if user is None:
        return []
    own = str(getattr(user, "name", "") or "").strip()
    try:
        from .models import WebUser
        db = object_session(user)
        company_id = getattr(user, "company_id", None)
        if db is None or not company_id:
            return [own] if own else []
        rows = db.scalars(
            select(WebUser.name).where(WebUser.company_id == company_id, WebUser.active.is_(True)).order_by(WebUser.name)
        ).all()
        names = [str(name).strip() for name in rows if str(name or "").strip()]
        if own and own not in names:
            names.insert(0, own)
        return list(dict.fromkeys(names))
    except Exception:
        try:
            object_session(user).rollback()
        except Exception:
            pass
        return [own] if own else []


templates.env.globals["company_member_names"] = company_member_names

# Modo equipe (servidor/cliente/online/isolado): usado para avisar quando este
# computador está com um banco só dele e o histórico não é compartilhado.
from .services import team_mode as _team_mode
templates.env.globals["team_mode_info"] = _team_mode.describe()


def flash(request: Request, message: str, kind: str = "info") -> None:
    # Reatribui a lista (em vez de .append) para a sessão perceber a mudança;
    # com o Starlette novo, mensagens seguidas se perdiam.
    flashes = list(request.session.get("flashes") or [])
    flashes.append({"message": message, "kind": kind})
    request.session["flashes"] = flashes[-8:]


def context(request: Request, *, user=None, **kwargs) -> dict:
    flashes = request.session.pop("flashes", [])
    preference = None
    profile = None
    if user is not None:
        # Relacionamentos opcionais podem não existir ainda em bancos antigos/Neon
        # durante um deploy. O layout nunca deve derrubar a aplicação por isso.
        db = object_session(user)
        try:
            preference = getattr(user, "preference", None)
        except Exception:
            if db is not None:
                db.rollback()
        try:
            profile = getattr(user, "profile", None)
        except Exception:
            if db is not None:
                db.rollback()
    # Sininho: só a CONTAGEM de não lidas, feita no banco. Antes todas as
    # notificações do usuário eram carregadas em toda página só para contar.
    # Atualizações automáticas de cotação pertencem ao chat e não entram.
    unread_count = 0
    if user is not None:
        try:
            from .models import Notification
            db = object_session(user)
            if db is not None:
                title = func.lower(func.trim(Notification.title))
                unread_count = int(db.scalar(
                    select(func.count(Notification.id)).where(
                        Notification.user_id == user.id,
                        Notification.read.is_(False),
                        func.lower(func.coalesce(Notification.kind, "")) != "quote",
                        ~title.like("atualização de cotação%"),
                        ~title.like("atualizacao de cotacao%"),
                    )
                ) or 0)
        except Exception:
            if db is not None:
                db.rollback()
            unread_count = 0

    pending_task_count = 0
    if user is not None:
        try:
            db = object_session(user)
            if db is not None:
                task_scope = (
                    CompanyTask.company_id == user.company_id
                    if user.company_id
                    else CompanyTask.created_by_user_id == user.id
                )
                pending_task_count = int(
                    db.scalar(
                        select(func.count(CompanyTask.id)).where(
                            task_scope,
                            CompanyTask.status == "pendente",
                        )
                    )
                    or 0
                )
        except Exception:
            # Mantém as demais páginas funcionando mesmo em banco antigo
            # antes da criação/migração da tabela de tarefas.
            pending_task_count = 0

    preset_key = getattr(preference, "theme_preset", "ocean") if preference else "ocean"
    preset = THEME_PRESETS.get(preset_key, THEME_PRESETS["ocean"])
    accent = getattr(preference, "accent_color", None) or preset["primary"]
    try:
        preference_settings = json.loads(getattr(preference, "settings_json", "{}") or "{}") if preference else {}
        if not isinstance(preference_settings, dict):
            preference_settings = {}
    except Exception:
        preference_settings = {}
    theme = {
        "mode": getattr(preference, "theme_mode", "dark") if preference else "dark",
        "preset": preset_key,
        "primary": accent,
        "secondary": preset["secondary"],
        "background_style": getattr(preference, "background_style", "gradient") if preference else "gradient",
        "compact_mode": bool(getattr(preference, "compact_mode", False)) if preference else False,
        "deep": preset.get("deep", "#082238"),
        "soft": preset.get("soft", "#eaf8ff"),
    }

    return {
        "request": request,
        "user": user,
        "profile": profile,
        "preference": preference,
        "theme": theme,
        "theme_presets": THEME_PRESETS,
        "preference_settings": preference_settings,
        "unread_count": unread_count,
        "pending_task_count": pending_task_count,
        "csrf_token": ensure_csrf_token(request.session),
        "flashes": flashes,
        **kwargs,
    }
def format_money(value, currency: str = "BRL") -> str:
    """Compatibilidade: mesmo formato brasileiro do filtro ``money``."""
    return money(value, currency or "BRL")
