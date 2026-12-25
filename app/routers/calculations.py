from __future__ import annotations

import functools
import json
import logging
import re
import unicodedata
import uuid
from datetime import datetime, timedelta
from typing import Any
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import FormData
from sqlalchemy import delete, desc, func, inspect, or_, select
from sqlalchemy.orm import Session, selectinload

from ..services.airline_logos import logo_from_name
from ..database import get_db, engine
from ..dependencies import current_user
from ..models import (
    Airline,
    AcceptedQuote,
    FlightRegistry,
    CalculationField,
    CalculationType,
    QuoteCommercial,
    QuoteActivity,
    QuoteGroup,
    QuoteGroupTripDetail,
    QuoteOptionIndex,
    QuoteRequest,
    Person,
    QuoteTripDetail,
    WebQuote,
    WebUser,
    UserPreference,
)
from ..security import validate_csrf_token
from ..services.calculator import CalculationResult, calculate
from ..services.flight_itinerary import normalize_itinerary
from ..services.tags import delete_links_for_targets, list_tags, tags_for_targets, targets_matching_tag_text, targets_with_all_tags
from ..services.travel_data import BR_AIRPORTS, br_airport_utc_offset
from ..services.schema_migrations import ensure_runtime_schema
from ..services.quote_activity import record_quote_activity, publish_quote_activity
from ..web import context, flash, templates

# VALOR_CHEIO_E_CALCULADO_20261217: a tela confere se o servidor já tem esta versão.
templates.env.globals["VALOR_MANUAL_OK"] = True

router = APIRouter(prefix="/calculations", tags=["calculations"])
logger = logging.getLogger(__name__)
_ACTIVITY_TABLE_AVAILABLE: bool | None = None


# Campos que devem aparecer na tela de cálculo quando o banco veio de uma versão
# anterior e os campos da companhia ainda não foram criados em web_calculation_fields.
DEFAULT_FIELD_DEFINITIONS: dict[str, list[dict[str, Any]]] = {
    "latam_milhas": [
        {"key": "milhas", "label": "Milhas necessárias por passageiro", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa", "label": "Taxa de embarque por passageiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "140", "min_value": 0, "step": 1},
    ],
    "gol_smiles": [
        {"key": "milhas", "label": "Milhas Smiles necessárias", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa", "label": "Taxa de embarque", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
    "gol_desagio": [
        {"key": "valor_gol", "label": "Valor cheio da passagem", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "desagio", "label": "Percentual de deságio", "field_type": "percent", "default_value": "0", "min_value": 0, "max_value": 100, "step": 1},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
    "valor_site": [
        {"key": "valor_site", "label": "Valor cheio (site)", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "desconto_site", "label": "Desconto (%)", "field_type": "percent", "default_value": "0", "min_value": 0, "max_value": 100, "step": 1},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "0", "min_value": 0, "step": 1},
    ],
    "azul_pontos": [
        {"key": "milhas", "label": "Pontos/Milhas totais em milheiros", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa", "label": "Taxa de embarque", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
    "azul_pontos_dinheiro": [
        {"key": "milhas", "label": "Pontos/Milhas totais em milheiros", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "valor_dinheiro", "label": "Valor em dinheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "desconto_taxa", "label": "Desconto no valor em dinheiro (%)", "field_type": "percent", "default_value": "10", "min_value": 0, "max_value": 100, "step": 1},
        {"key": "taxas_impostos", "label": "Taxas e impostos", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa_resgate_por_pax_trecho", "label": "Taxa de resgate por pax/trecho", "field_type": "money", "default_value": "60", "min_value": 0, "step": 1},
        {"key": "numero_trechos", "label": "Número de trechos", "field_type": "integer", "default_value": "1", "min_value": 1, "max_value": 20, "step": 1},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
    "american_milhas": [
        {"key": "milhas", "label": "Milhas AAdvantage necessárias", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa", "label": "Taxa de embarque", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "rota_american", "label": "Tipo de rota", "field_type": "select", "default_value": "Brasil ↔ EUA", "options_json": json.dumps(["Brasil ↔ EUA", "EUA / Canadá / Caribe / México", "América do Sul ↔ EUA", "EUA ↔ Panamá / Colômbia / Peru / Equador"], ensure_ascii=False)},
    ],
    "azulpelomundo_pontos": [
        {"key": "milhas", "label": "Pontos/Milhas totais em milheiros", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa", "label": "Taxa de embarque", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
    "azulpelomundo_pontos_dinheiro": [
        {"key": "milhas", "label": "Pontos/Milhas totais em milheiros", "field_type": "miles", "default_value": "0", "min_value": 0, "step": 0.001},
        {"key": "milheiro", "label": "Valor do milheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "valor_dinheiro", "label": "Valor em dinheiro", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "desconto_taxa", "label": "Desconto no valor em dinheiro (%)", "field_type": "percent", "default_value": "10", "min_value": 0, "max_value": 100, "step": 1},
        {"key": "taxas_impostos", "label": "Taxas e impostos", "field_type": "money", "default_value": "0", "min_value": 0, "step": 0.01},
        {"key": "taxa_resgate_por_pax_trecho", "label": "Taxa de resgate por pax/trecho", "field_type": "money", "default_value": "60", "min_value": 0, "step": 1},
        {"key": "numero_trechos", "label": "Número de trechos", "field_type": "integer", "default_value": "1", "min_value": 1, "max_value": 20, "step": 1},
        {"key": "bagagem_unitaria", "label": "Bagagem adicional por unidade", "field_type": "money", "default_value": "175", "min_value": 0, "step": 1},
    ],
}

FORMULA_RESERVED_NAMES = {"passageiros", "bebes", "bagagens", "min", "max", "round", "abs"}


def _field_label(key: str) -> str:
    labels = {
        "milhas": "Milhas/Pontos",
        "milheiro": "Valor do milheiro",
        "taxa": "Taxa",
        "desconto": "Desconto TAVI (%)",
        "juros": "Juros (%)",
        "taxa_adicional": "Taxa adicional",
        "desconto_taxa": "Desconto da taxa (%)",
        "valor_dinheiro": "Valor em dinheiro",
        "taxa_resgate": "Taxa de resgate",
        "taxa_resgate_por_pax_trecho": "Taxa de resgate por pax/trecho",
        "numero_trechos": "Número de trechos",
    }
    return labels.get(key, key.replace("_", " ").title())


def _default_field_definitions(calc_type: CalculationType) -> list[dict[str, Any]]:
    if calc_type.legacy_key and calc_type.legacy_key in DEFAULT_FIELD_DEFINITIONS:
        return DEFAULT_FIELD_DEFINITIONS[calc_type.legacy_key]

    formula = calc_type.formula or "(milhas * milheiro) + taxa"
    keys = []
    for key in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", formula):
        if key not in FORMULA_RESERVED_NAMES and key not in keys:
            keys.append(key)
    if not keys:
        keys = ["milhas", "milheiro", "taxa"]
    return [
        {
            "key": key,
            "label": _field_label(key),
            "field_type": ("percent" if key in {"desconto", "juros", "desconto_taxa"} else ("integer" if key in {"numero_trechos"} else ("miles" if key == "milhas" else ("money" if key in {"milheiro", "taxa", "bagagem_unitaria", "valor_gol", "valor_dinheiro", "taxas_impostos", "taxa_resgate_por_pax_trecho"} else "number")))),
            "default_value": "1" if key == "numero_trechos" else "0",
            "min_value": 0,
            "max_value": 100 if key in {"desconto", "juros", "desconto_taxa"} else None,
            "step": 1 if key == "numero_trechos" else 0.01,
        }
        for key in keys
    ]


def _as_field_spec(definition: dict[str, Any], index: int) -> SimpleNamespace:
    return SimpleNamespace(
        key=definition.get("key"),
        label=definition.get("label") or _field_label(str(definition.get("key") or "campo")),
        field_type=definition.get("field_type") or "number",
        default_value=definition.get("default_value") if definition.get("default_value") is not None else "0",
        required=bool(definition.get("required", False)),
        min_value=definition.get("min_value"),
        max_value=definition.get("max_value"),
        step=definition.get("step"),
        help_text=definition.get("help_text"),
        options_json=definition.get("options_json"),
        order_index=index,
    )


def _effective_calculation_fields(db: Session, calc_type: CalculationType | None) -> list[Any]:
    """Garante que os campos de cálculo apareçam mesmo em bancos V5 antigos.

    Algumas instalações ficaram com a tabela web_calculation_types criada, mas sem
    os registros de web_calculation_fields. Sem isso a tela mostrava o card da
    companhia, porém não exibia os parâmetros para digitar milhas, milheiro, taxa etc.
    """
    if calc_type is None:
        return []
    existing = list(calc_type.fields or [])
    if existing:
        return existing

    created_fields: list[CalculationField] = []
    for index, definition in enumerate(_default_field_definitions(calc_type)):
        field = CalculationField(
            calculation_type_id=calc_type.id,
            key=str(definition.get("key") or f"campo_{index + 1}"),
            label=str(definition.get("label") or _field_label(str(definition.get("key") or f"campo_{index + 1}"))),
            field_type=str(definition.get("field_type") or "number"),
            default_value=str(definition.get("default_value") if definition.get("default_value") is not None else "0"),
            required=bool(definition.get("required", False)),
            min_value=definition.get("min_value"),
            max_value=definition.get("max_value"),
            step=definition.get("step"),
            help_text=definition.get("help_text"),
            options_json=definition.get("options_json"),
            order_index=index,
        )
        db.add(field)
        created_fields.append(field)
    db.flush()
    calc_type.fields = created_fields
    return created_fields or [_as_field_spec(definition, index) for index, definition in enumerate(_default_field_definitions(calc_type))]


def _visible_airlines_query(user):
    if user.company_id:
        return select(Airline).where(
            Airline.active.is_(True),
            or_(Airline.builtin.is_(True), Airline.owner_company_id == user.company_id),
        )
    return select(Airline).where(
        Airline.active.is_(True),
        or_(Airline.builtin.is_(True), Airline.owner_user_id == user.id),
    )


def _quote_allowed(user, quote: WebQuote | None) -> bool:
    return bool(quote and (quote.user_id == user.id or (user.company_id and quote.company_id == user.company_id)))


def _group_allowed(user, group: QuoteGroup | None) -> bool:
    return bool(group and (group.user_id == user.id or (user.company_id and group.company_id == user.company_id)))


def _request_allowed(user, item: QuoteRequest | None) -> bool:
    return bool(item and (item.owner_user_id == user.id or (user.company_id and item.company_id == user.company_id)))


def _person_allowed(user, item: Person | None) -> bool:
    return bool(item and item.active and (item.user_id == user.id or (user.company_id and item.company_id == user.company_id)))


def _safe_json(raw: str | None, default):
    try:
        value = json.loads(raw or "")
        return value
    except Exception:
        return default


@functools.lru_cache(maxsize=8192)
def _normalized_token_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")


def _normalized_token(value: Any) -> str:
    # Memória: os mesmos nomes de chave se repetem em todas as opções do
    # histórico; normalizar cada um só uma vez deixa a página bem mais rápida.
    return _normalized_token_text(str(value or ""))


def _normalize_travel_type(value: Any, *, segments: Any = None, return_date: Any = None) -> str:
    """Aceita nomes antigos/portugueses e devolve o tipo canônico.

    Algumas versões salvaram ``somente ida``, ``ida-volta`` ou valores vazios.
    A normalização evita que os cards Skip e as subcotações desapareçam.
    """
    token = _normalized_token(value)
    aliases = {
        "one_way": "one_way", "oneway": "one_way", "one_way_trip": "one_way",
        "so_ida": "one_way", "somente_ida": "one_way", "ida": "one_way",
        "round_trip": "round_trip", "roundtrip": "round_trip",
        "ida_e_volta": "round_trip", "ida_volta": "round_trip", "ida_mais_volta": "round_trip",
        "multi_city": "multi_city", "multicity": "multi_city", "multitrecho": "multi_city",
        "multi_trecho": "multi_city", "varios_trechos": "multi_city",
    }
    if token in aliases:
        return aliases[token]
    raw_segments = segments
    if isinstance(raw_segments, str):
        raw_segments = _safe_json(raw_segments, [])
    valid_segments = [item for item in (raw_segments or []) if isinstance(item, dict)] if isinstance(raw_segments, list) else []
    if len(valid_segments) > 2:
        return "multi_city"
    if len(valid_segments) == 2:
        first, second = valid_segments
        first_o, first_d = _clean_code(first.get("origin")), _clean_code(first.get("destination"))
        second_o, second_d = _clean_code(second.get("origin")), _clean_code(second.get("destination"))
        if first_o and first_d and first_o == second_d and first_d == second_o:
            return "round_trip"
        return "multi_city"
    if str(return_date or "").strip():
        return "round_trip"
    return "one_way"


def _blank_base() -> dict[str, Any]:
    return {
        "group_id": None,
        "quote_name": "Nova cotação",
        "origin": "",
        "destination": "",
        "passengers": 1,
        "children": 0,
        "babies": 0,
        "bags": 0,
        "travel_type": "round_trip",
        "departure_date": "",
        "return_date": "",
        "flexibility_days": 0,
        "segments": [],
        "client_person_id": None,
        "client_name": "",
        "client_email": "",
        "client_phone": "",
        "notes": "",
        "source_request_id": None,
        "mode": "new_base",
    }


def _stored_group_variants(group: QuoteGroup | None) -> list[dict[str, Any]]:
    """Lê as subcotações salvas sem deixar JSON antigo derrubar a tela."""
    if group is None or group.trip is None:
        return []
    raw = _safe_json(getattr(group.trip, "variants_json", "[]"), [])
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw[:30]):
        if not isinstance(item, dict):
            continue
        key = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(item.get("key") or f"sub-{idx+1}")).strip("-")[:60]
        if not key or key in seen or key == "primary":
            continue
        seen.add(key)
        segments = item.get("segments") if isinstance(item.get("segments"), list) else []
        travel_type = _normalize_travel_type(
            item.get("travel_type"), segments=segments, return_date=item.get("return_date")
        )
        normalized_variant_segments = [dict(seg) for seg in segments if isinstance(seg, dict)][:12] if travel_type == "multi_city" else []
        try:
            variant_passengers = max(1, min(100, int(item.get("passengers") or group.passengers or 1)))
        except (TypeError, ValueError):
            variant_passengers = max(1, min(100, int(group.passengers or 1)))
        try:
            variant_babies = max(0, min(100, int(item.get("babies") if item.get("babies") is not None else (group.babies or 0))))
        except (TypeError, ValueError):
            variant_babies = max(0, min(100, int(group.babies or 0)))
        result.append({
            "key": key,
            "name": str(item.get("name") or f"Subcotação {len(result)+1}").strip()[:120] or f"Subcotação {len(result)+1}",
            "origin": _clean_code(item.get("origin")),
            "destination": _clean_code(item.get("destination")),
            "passengers": variant_passengers,
            "babies": variant_babies,
            "travel_type": travel_type,
            "departure_date": _clean_date_value(item.get("departure_date")),
            "return_date": "" if travel_type == "one_way" else _clean_date_value(item.get("return_date")),
            "flexibility_days": max(0, min(30, int(item.get("flexibility_days") or 0))) if str(item.get("flexibility_days") or "0").lstrip("-").isdigit() else 0,
            "segments": normalized_variant_segments,
        })
    return result


def _group_variant_cards(group: QuoteGroup | None) -> list[dict[str, Any]]:
    if group is None:
        return []
    trip = group.trip
    primary = {
        "key": "primary",
        "name": "Cotação principal",
        "origin": group.origin or "",
        "destination": group.destination or "",
        "passengers": max(1, int(group.passengers or 1)),
        "babies": max(0, int(group.babies or 0)),
        "travel_type": _normalize_travel_type(
            trip.travel_type if trip else "round_trip",
            segments=_safe_json(trip.segments_json, []) if trip else [],
            return_date=trip.return_date if trip else None,
        ),
        "departure_date": trip.departure_date if trip else "",
        "return_date": trip.return_date if trip else "",
        "flexibility_days": max(0, int(getattr(trip, "flexibility_days", 0) or 0)) if trip else 0,
        "segments": _safe_json(trip.segments_json, []) if trip else [],
        "is_primary": True,
    }
    variants = [primary]
    for item in _stored_group_variants(group):
        variant = dict(item)
        variant["is_primary"] = False
        variants.append(variant)
    return variants


def _ensure_group_trip_detail(db: Session, group: QuoteGroup) -> QuoteGroupTripDetail:
    """Garante que grupos antigos também possam receber subcotações.

    O método também normaliza campos nulos deixados por versões anteriores, sem
    alterar cotações ou opções já existentes.
    """
    if group.trip is not None:
        trip = group.trip
        if not getattr(trip, "travel_type", None):
            trip.travel_type = _normalize_travel_type(None)
        if not getattr(trip, "segments_json", None):
            trip.segments_json = "[]"
        if not getattr(trip, "variants_json", None):
            trip.variants_json = "[]"
        if getattr(trip, "flexibility_days", None) is None:
            trip.flexibility_days = 0
        db.flush()
        return trip
    trip = QuoteGroupTripDetail(
        group_id=group.id,
        travel_type="one_way",
        departure_date=None,
        return_date=None,
        segments_json="[]",
        variants_json="[]",
        flexibility_days=0,
    )
    db.add(trip)
    group.trip = trip
    db.flush()
    return trip


def _recover_group_route_from_options(db: Session, user: WebUser, group: QuoteGroup, options: list[WebQuote] | None = None) -> bool:
    """Recupera apenas rotas vazias usando uma opção já calculada.

    Não substitui dados existentes e não remove nenhuma informação. Serve para
    cotações antigas que ficaram com origem/destino em branco.
    """
    current_origin = _required_iata_code(group.origin)
    current_destination = _required_iata_code(group.destination)
    if current_origin and current_destination:
        return False
    candidates = options if options is not None else _load_options(db, user, group.id)
    for quote in candidates:
        origin = _required_iata_code(getattr(quote, "origin", ""))
        destination = _required_iata_code(getattr(quote, "destination", ""))
        if not (origin and destination):
            continue
        if not current_origin:
            group.origin = origin
        if not current_destination:
            group.destination = destination
        trip = _ensure_group_trip_detail(db, group)
        if not trip.travel_type:
            trip.travel_type = "one_way"
        db.flush()
        return True
    return False


def _optional_client_text(value: Any) -> str:
    """Converte campos opcionais ausentes e valores legados 'None' em vazio.

    Evita que um NULL do PostgreSQL vire texto em inputs HTML e que esse texto
    acabe persistido ao salvar uma cotação sem dados de contato.
    """
    if value is None:
        return ""
    cleaned = str(value).strip()
    return "" if cleaned.lower() in {"none", "null", "undefined"} else cleaned


def _base_from_group(group: QuoteGroup, variant_key: str | None = None) -> dict[str, Any]:
    trip = group.trip
    variants = _group_variant_cards(group)
    wanted = str(variant_key or "primary").strip() or "primary"
    selected = next((item for item in variants if item.get("key") == wanted), variants[0] if variants else None)
    selected = selected or {
        "key": "primary", "name": "Cotação principal", "origin": group.origin or "",
        "destination": group.destination or "", "travel_type": "round_trip",
        "departure_date": "", "return_date": "", "flexibility_days": 0, "segments": [], "is_primary": True,
    }
    selected_segments = selected.get("segments") if isinstance(selected.get("segments"), list) else []
    selected_origin = selected.get("origin") or group.origin or ""
    selected_destination = selected.get("destination") or group.destination or ""
    selected_travel_type = _normalize_travel_type(
        selected.get("travel_type"),
        segments=selected_segments,
        return_date=selected.get("return_date"),
    )
    return {
        "group_id": group.id,
        "quote_name": group.quote_name,
        "origin": selected_origin,
        "destination": selected_destination,
        "passengers": max(1, int(selected.get("passengers") if selected.get("passengers") is not None else (group.passengers or 1))),
        "babies": max(0, int(selected.get("babies") if selected.get("babies") is not None else (group.babies or 0))),
        "children": max(0, min(int(getattr(group, "children", 0) or 0), max(1, int(selected.get("passengers") if selected.get("passengers") is not None else (group.passengers or 1))) - 1)),
        "bags": group.bags,
        "travel_type": selected_travel_type,
        "departure_date": selected.get("departure_date") or "",
        "return_date": selected.get("return_date") or "",
        "flexibility_days": max(0, int(selected.get("flexibility_days") or 0)),
        "segments": selected_segments,
        "client_person_id": trip.client_person_id if trip else None,
        "client_name": _optional_client_text(trip.client_name if trip else None),
        "client_email": _optional_client_text(trip.client_email if trip else None),
        "client_phone": _optional_client_text(trip.client_phone if trip else None),
        "notes": (selected.get("notes") if not selected.get("is_primary") and selected.get("notes") is not None else (trip.notes if trip else "")) or "",
        "source_request_id": group.source_request_id,
        "mode": "group",
        "variant_key": selected.get("key") or "primary",
        "variant_name": selected.get("name") or "Cotação principal",
        "is_primary_variant": bool(selected.get("is_primary")),
        "variants": variants,
    }


def _base_from_quote(quote: WebQuote) -> dict[str, Any]:
    trip = quote.trip
    return {
        "group_id": None,
        "quote_name": quote.quote_name,
        "origin": quote.origin or "",
        "destination": quote.destination or "",
        "passengers": quote.passengers,
        "babies": quote.babies,
        "bags": quote.bags,
        "travel_type": _normalize_travel_type(
            trip.travel_type if trip else "round_trip",
            segments=_safe_json(trip.segments_json, []) if trip else [],
            return_date=trip.return_date if trip else None,
        ),
        "departure_date": trip.departure_date if trip else "",
        "return_date": trip.return_date if trip else "",
        "segments": _safe_json(trip.segments_json, []) if trip else [],
        "client_person_id": trip.client_person_id if trip else None,
        "client_name": _optional_client_text(trip.client_name if trip else None),
        "client_email": _optional_client_text(trip.client_email if trip else None),
        "client_phone": _optional_client_text(trip.client_phone if trip else None),
        "notes": (trip.notes if trip else "") or "",
        "source_request_id": None,
        "mode": "from_quote",
    }




# ============================================================
# V5.9.3 - Escopos de cálculo por trecho dentro da mesma cotação
# ============================================================

def _clean_code(value: Any) -> str:
    return str(value or "").strip().upper()


def _iata_code(value: Any) -> str:
    """Normaliza código ou sugestão como ``FOR — Fortaleza`` para ``FOR``."""
    text = _clean_code(value)
    match = re.search(r"\b([A-Z]{3})\b", text)
    if match:
        return match.group(1)
    # Também aceita busca digitada pelo nome exato da cidade/aeroporto.
    lowered = str(value or "").strip().casefold()
    for code, name in BR_AIRPORTS.items():
        if lowered and lowered == str(name).casefold():
            return code
    return text[:80]


def _iata_value_valid(value: Any) -> bool:
    raw = " ".join(str(value or "").strip().split())
    if not raw:
        return True
    upper = raw.upper()
    if re.fullmatch(r"[A-Z]{3}", upper):
        return True
    if re.match(r"^[A-Z]{3}\s*(?:[-—|/]|$)", upper):
        return True
    lowered = raw.casefold()
    return any(lowered == str(name).casefold() for name in BR_AIRPORTS.values())


def _iata_codes(value: Any) -> list[str]:
    """Normaliza um ou vários IATAs separados por vírgula, /, ; ou |."""
    raw = str(value or "").strip()
    if not raw:
        return []
    parts = [part.strip() for part in re.split(r"[,;/|]+", raw) if part.strip()]
    if len(parts) <= 1:
        parts = [raw]
    codes: list[str] = []
    for part in parts:
        if not _iata_value_valid(part):
            return []
        code = _iata_code(part).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code):
            return []
        if code not in codes:
            codes.append(code)
    return codes


def _iata_list_value(value: Any) -> str:
    return ", ".join(_iata_codes(value))


def _required_iata_code(value: Any) -> str:
    """Retorna o primeiro IATA válido. Bases podem ter vários aeroportos."""
    codes = _iata_codes(value)
    return codes[0] if codes else ""


def _route_from_base(base: dict[str, Any]) -> tuple[str, str]:
    """Recupera a rota principal inclusive de bases antigas ou subcotações."""
    origin = _required_iata_code(base.get("origin"))
    destination = _required_iata_code(base.get("destination"))
    raw_segments = base.get("segments") or []
    if isinstance(raw_segments, str):
        raw_segments = _safe_json(raw_segments, [])
    if isinstance(raw_segments, list):
        for segment in raw_segments:
            if not isinstance(segment, dict):
                continue
            seg_origin = _required_iata_code(segment.get("origin"))
            seg_destination = _required_iata_code(segment.get("destination"))
            origin = origin or seg_origin
            destination = destination or seg_destination
            if origin and destination:
                break
    return origin, destination


def _segment_label(origin: str | None, destination: str | None) -> str:
    o = _clean_code(origin) or "?"
    d = _clean_code(destination) or "?"
    return f"{o} → {d}"


def _base_segments(base: dict[str, Any]) -> list[dict[str, Any]]:
    """Monta trechos operacionais a partir da base da cotação.

    Para ida e volta, o usuário informa só origem/destino; aqui o sistema já
    entende que a volta é o inverso da ida. Para multitrecho, usa os segmentos
    digitados no construtor.
    """
    raw_segments_for_type = base.get("segments") or []
    travel_type = _normalize_travel_type(
        base.get("travel_type"), segments=raw_segments_for_type, return_date=base.get("return_date")
    )
    origin, destination = _route_from_base(base)
    dep_date = str(base.get("departure_date") or "")
    ret_date = str(base.get("return_date") or "")
    segments: list[dict[str, Any]] = []

    if travel_type == "multi_city":
        raw_segments = base.get("segments") or []
        if isinstance(raw_segments, str):
            raw_segments = _safe_json(raw_segments, [])
        for idx, seg in enumerate(raw_segments if isinstance(raw_segments, list) else []):
            if not isinstance(seg, dict):
                continue
            o = _iata_list_value(seg.get("origin")) or _clean_code(seg.get("origin"))
            d = _iata_list_value(seg.get("destination")) or _clean_code(seg.get("destination"))
            dt = str(seg.get("date") or "")
            if o or d or dt:
                segments.append({"key": f"segment_{idx+1}", "origin": o, "destination": d, "date": dt, "label": f"Trecho {idx+1} • {_segment_label(o, d)}"})
        return segments

    if origin or destination:
        segments.append({"key": "outbound", "origin": origin, "destination": destination, "date": dep_date, "label": f"Só ida • {_segment_label(origin, destination)}"})
    if travel_type == "round_trip" and (origin or destination):
        segments.append({"key": "return", "origin": destination, "destination": origin, "date": ret_date, "label": f"Só volta • {_segment_label(destination, origin)}"})
    return segments


def _calculation_scopes(base: dict[str, Any]) -> list[dict[str, Any]]:
    segments = _base_segments(base)
    travel_type = _normalize_travel_type(
        base.get("travel_type"), segments=base.get("segments"), return_date=base.get("return_date")
    )
    scopes: list[dict[str, Any]] = []

    def scope_payload(
        key: str,
        label: str,
        hint: str,
        selected_segments: list[dict[str, Any]],
        *,
        departure_date: str = "",
        return_date: str = "",
        requires_skip_airport: bool = False,
        skip_mode: str = "",
        flown_segment: int | None = None,
    ) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "hint": hint,
            "segments": [dict(segment) for segment in selected_segments],
            "departure_date": departure_date or "",
            "return_date": return_date or "",
            "requires_skip_airport": requires_skip_airport,
            "skip_mode": skip_mode,
            "flown_segment": flown_segment,
            "scope_family": "skip" if skip_mode else "standard",
            "available_for": "one_way_and_round_trip" if skip_mode else travel_type,
        }

    if travel_type == "round_trip" and len(segments) >= 2:
        outbound_date = str(segments[0].get("date") or "")
        return_date = str(segments[1].get("date") or "")
        scopes.append(scope_payload(
            "round_trip",
            "Ida e volta",
            f"{_segment_label(segments[0]['origin'], segments[0]['destination'])} + {_segment_label(segments[1]['origin'], segments[1]['destination'])}",
            segments[:2],
            departure_date=outbound_date,
            return_date=return_date,
        ))
        scopes.append(scope_payload(
            "outbound",
            "Só ida",
            _segment_label(segments[0]["origin"], segments[0]["destination"]),
            [segments[0]],
            departure_date=outbound_date,
        ))
        scopes.append(scope_payload(
            "return",
            "Só volta",
            _segment_label(segments[1]["origin"], segments[1]["destination"]),
            [segments[1]],
            return_date=return_date,
        ))
    elif travel_type == "multi_city" and segments:
        scopes.append(scope_payload(
            "multi_city",
            "Todos os trechos",
            f"{len(segments)} trecho(s) na mesma cotação",
            segments,
            departure_date=str(segments[0].get("date") or ""),
            return_date=str(segments[-1].get("date") or "") if len(segments) > 1 else "",
        ))
        for idx, seg in enumerate(segments, start=1):
            scopes.append(scope_payload(
                f"segment_{idx}",
                f"Trecho {idx}",
                _segment_label(seg.get("origin"), seg.get("destination")),
                [seg],
                departure_date=str(seg.get("date") or ""),
            ))
    else:
        segs = segments or [{
            "key": "outbound",
            "origin": _clean_code(base.get("origin")),
            "destination": _clean_code(base.get("destination")),
            "date": str(base.get("departure_date") or ""),
            "label": "Somente ida",
        }]
        scopes.append(scope_payload(
            "one_way",
            "Somente ida",
            _segment_label(segs[0].get("origin"), segs[0].get("destination")),
            [segs[0]],
            departure_date=str(segs[0].get("date") or ""),
        ))

    # V5.10.24 - Skip Normal e Skip Inverso sempre visíveis em Só ida
    # e Ida e volta. Mesmo quando um registro antigo perdeu a rota principal,
    # os cards continuam aparecendo e orientam o usuário a corrigir a base.
    route_origin, route_destination = _route_from_base(base)
    if (not route_origin or not route_destination) and segments:
        route_origin = route_origin or _required_iata_code(segments[0].get("origin"))
        route_destination = route_destination or _required_iata_code(segments[0].get("destination"))
    route_ready = bool(route_origin and route_destination)
    shown_origin = route_origin or "?"
    shown_destination = route_destination or "?"
    base_date = str(base.get("departure_date") or (segments[0].get("date") if segments else "") or "")

    if travel_type in {"one_way", "round_trip"}:
        scopes.append(scope_payload(
            "skip_normal",
            "Skip normal • IDA",
            f"Trecho 1: {shown_origin} → {shown_destination} • Trecho 2: {shown_destination} → ?",
            [
                {"key": "skip_normal_1", "origin": route_origin, "destination": route_destination, "date": base_date, "label": f"Trecho 1 • {shown_origin} → {shown_destination}"},
                {"key": "skip_normal_2", "origin": route_destination, "destination": "", "date": "", "label": f"Trecho 2 • {shown_destination} → ?"},
            ],
            departure_date=base_date,
            requires_skip_airport=True,
            skip_mode="normal",
            flown_segment=1,
        ))
        scopes[-1]["route_ready"] = route_ready
        scopes.append(scope_payload(
            "skip_inverse",
            "Skip inverso • IDA",
            f"Trecho 1: ? → {shown_origin} • Trecho 2: {shown_origin} → {shown_destination}",
            [
                {"key": "skip_inverse_1", "origin": "", "destination": route_origin, "date": "", "label": f"Trecho 1 • ? → {shown_origin}"},
                {"key": "skip_inverse_2", "origin": route_origin, "destination": route_destination, "date": base_date, "label": f"Trecho 2 • {shown_origin} → {shown_destination}"},
            ],
            return_date=base_date,
            requires_skip_airport=True,
            skip_mode="inverse",
            flown_segment=2,
        ))
        scopes[-1]["route_ready"] = route_ready

    # Cada perna real pode ser a parte VOADA de uma emissão Skip. A chave
    # independente evita tratar sempre a ida da cotação como trecho voado.
    leg_choices = []
    if travel_type == "round_trip" and len(segments) >= 2:
        leg_choices.append(("return", segments[1], "VOLTA"))
    elif travel_type == "multi_city":
        leg_choices.extend((f"segment_{index}", segment, f"TRECHO {index}")
                           for index, segment in enumerate(segments, start=1))
    for suffix, leg, direction_label in leg_choices:
        leg_origin = _required_iata_code(leg.get("origin"))
        leg_destination = _required_iata_code(leg.get("destination"))
        leg_date = str(leg.get("date") or "")
        for mode in ("normal", "inverse"):
            key = f"skip_{mode}_{suffix}"
            if mode == "normal":
                parts = [
                    {"key": f"{key}_1", "origin": leg_origin, "destination": leg_destination, "date": leg_date, "label": "Trecho 1 • VOADO"},
                    {"key": f"{key}_2", "origin": leg_destination, "destination": "", "date": "", "label": "Trecho 2 • NÃO VOADO"},
                ]
                flown = 1
            else:
                parts = [
                    {"key": f"{key}_1", "origin": "", "destination": leg_origin, "date": "", "label": "Trecho 1 • NÃO VOADO"},
                    {"key": f"{key}_2", "origin": leg_origin, "destination": leg_destination, "date": leg_date, "label": "Trecho 2 • VOADO"},
                ]
                flown = 2
            scopes.append(scope_payload(
                key, f"Skip {mode == 'inverse' and 'inverso' or 'normal'} • {direction_label}",
                f"{direction_label}: {leg_origin or '?'} → {leg_destination or '?'} (voado)",
                parts, departure_date=leg_date if flown == 1 else "",
                return_date=leg_date if flown == 2 else "",
                requires_skip_airport=True, skip_mode=mode, flown_segment=flown,
            ))
            scopes[-1]["route_ready"] = bool(leg_origin and leg_destination)
            scopes[-1]["skip_direction"] = suffix
    return scopes


def _scope_from_key(base: dict[str, Any], key: str | None) -> dict[str, Any]:
    scopes = _calculation_scopes(base)
    wanted = str(key or "").strip()
    return next((scope for scope in scopes if scope["key"] == wanted), scopes[0] if scopes else {"key": "one_way", "label": "Somente ida", "hint": "", "segments": []})


def _scope_label_from_quote(quote: WebQuote | None) -> str:
    if quote is None:
        return "Cálculo"
    data = _safe_json(getattr(quote, "input_json", None), {})
    scope = data.get("_scope") if isinstance(data, dict) else None
    if isinstance(scope, dict) and scope.get("label"):
        return str(scope.get("label"))
    if quote.trip:
        travel_type = _normalize_travel_type(
            quote.trip.travel_type, segments=quote.trip.segments_json, return_date=quote.trip.return_date
        )
        if travel_type == "multi_city":
            return "Multitrecho"
        if travel_type == "round_trip":
            return "Ida e volta"
        return "Somente ida"
    return "Cálculo"


def _decorate_quote_scope(quote: WebQuote, group: QuoteGroup | None = None, partner_logo_map: dict[str, str] | None = None) -> WebQuote:
    # Defina todos os atributos antes de ler o JSON. Assim, um registro antigo,
    # incompleto ou corrompido nunca derruba o histórico inteiro.
    quote.scope_label = "Cálculo"
    quote.scope_data = {}
    quote.scope_departure_date = ""
    quote.scope_return_date = ""
    quote.fare_brand = ""
    quote.cabin_class = ""
    quote.option_description = ""
    quote.extra_name_saved = ""
    quote.extra_value_saved = ""
    quote.method_label = "Cálculo"
    quote.flight_details = []
    quote.flight_detail_chips = []
    quote.has_flexible_schedule = False
    quote.variant_key = "primary"
    quote.variant_name = "Cotação principal"
    quote.skip_mode = ""
    quote.flown_segment = None
    quote.scope_segments = []
    quote.scope_route_chips = []
    quote.scope_route_items = []
    quote.skip_commission_value = 0.0
    quote.skip_record_value = 0.0
    quote.is_skip_record = False
    quote.has_skip_components = False
    quote.operation_scope = ""
    quote.operation_scope_label = ""
    quote.partner_airline = ""
    quote.partner_airline_logo_path = ""
    quote.segment_partner_airlines = []
    quote.segment_rows = []
    quote.is_combined = False
    quote.combined_components = []
    quote.combined_airlines = []
    quote.combined_logo_items = []
    quote.display_airline_name = quote.airline.name if getattr(quote, "airline", None) else "Companhia"
    quote.combine_scope_key = ""
    quote.combine_eligible = False

    try:
        quote.scope_label = _scope_label_from_quote(quote)
        data = _quote_input_data(quote)
        quote.scope_data = _fallback_scope_data(quote, data, group)
        scope_data = quote.scope_data

        combined_meta = data.get("_combined") if isinstance(data.get("_combined"), dict) else {}
        quote.is_combined = bool(combined_meta)
        quote.combined_components = [
            item for item in (combined_meta.get("components") or [])
            if isinstance(item, dict)
        ][:12]
        quote.combined_airlines = [
            str(item).strip() for item in (combined_meta.get("airlines") or [])
            if str(item).strip()
        ][:12]

        partner_logo_map = partner_logo_map or {}
        quote.combined_logo_items = []
        for component in quote.combined_components[:6]:
            airline_name = str(component.get("airline") or "").strip()
            if not airline_name:
                continue
            logo_path = str(
                component.get("logo_path")
                or component.get("airline_logo_path")
                or partner_logo_map.get(_normalized_token(airline_name), "")
                or logo_from_name(airline_name)
                or ""
            ).strip()
            quote.combined_logo_items.append({
                "name": airline_name,
                "logo_path": logo_path,
                "initial": (airline_name[:1] or "C").upper(),
            })

        if quote.is_combined:
            quote.display_airline_name = str(
                combined_meta.get("display_name")
                or (" + ".join(quote.combined_airlines) if quote.combined_airlines else "Opção combinada")
            ).strip()[:220]
        else:
            quote.display_airline_name = quote.airline.name if quote.airline else "Companhia"

        raw_combine_scope = str(scope_data.get("key") or "").strip().lower()
        label_bucket = _scope_bucket_key(getattr(quote, "scope_label", ""))

        if str(scope_data.get("skip_mode") or ""):
            direction = str(scope_data.get("skip_direction") or "").strip().lower()
            if not direction:
                if raw_combine_scope.endswith("_return"):
                    direction = "return"
                else:
                    found_segment = re.search(r"_segment_(\d+)$", raw_combine_scope)
                    direction = f"segment_{found_segment.group(1)}" if found_segment else "outbound"
            quote.combine_scope_key = direction
        elif raw_combine_scope in {"outbound", "return"}:
            quote.combine_scope_key = raw_combine_scope
        elif re.fullmatch(r"segment_\d+", raw_combine_scope):
            quote.combine_scope_key = raw_combine_scope

        # Compatibilidade com opções já salvas: algumas versões gravaram
        # "one_way" no JSON, mas o card do Histórico é corretamente classificado
        # como SÓ IDA ou SÓ VOLTA pelo label.
        elif label_bucket in {"outbound", "return"}:
            quote.combine_scope_key = label_bucket

        else:
            # Trecho N também pode vir somente no label ou no único segmento.
            label_match = re.search(r"trecho\s*(\d+)", str(getattr(quote, "scope_label", "") or ""), re.I)
            if label_match:
                quote.combine_scope_key = f"segment_{int(label_match.group(1))}"
            else:
                raw_segments_for_combine = scope_data.get("segments") if isinstance(scope_data.get("segments"), list) else []
                if len(raw_segments_for_combine) == 1 and isinstance(raw_segments_for_combine[0], dict):
                    segment_key = str(raw_segments_for_combine[0].get("key") or "").strip().lower()
                    if re.fullmatch(r"segment_\d+", segment_key):
                        quote.combine_scope_key = segment_key
                    else:
                        quote.combine_scope_key = ""
                else:
                    quote.combine_scope_key = ""

        quote.combine_eligible = bool(quote.combine_scope_key and not quote.is_combined)
        variant_data = data.get("_variant") if isinstance(data.get("_variant"), dict) else {}
        quote.variant_key = str(variant_data.get("key") or "primary")
        quote.variant_name = str(variant_data.get("name") or "Cotação principal")
        quote.skip_mode = str(scope_data.get("skip_mode") or "")
        try:
            quote.flown_segment = int(scope_data.get("flown_segment") or 0) or None
        except (TypeError, ValueError):
            quote.flown_segment = None
        if quote.skip_mode and not quote.flown_segment:
            quote.flown_segment = 1 if quote.skip_mode == "normal" else 2
        raw_scope_segments = scope_data.get("segments") if isinstance(scope_data.get("segments"), list) else []
        quote.scope_segments = [dict(item) for item in raw_scope_segments if isinstance(item, dict)]
        quote.scope_route_chips = []
        quote.scope_route_items = []
        for idx, segment in enumerate(quote.scope_segments[:24], start=1):
            origin = _clean_code(segment.get("origin")) or "?"
            destination = _clean_code(segment.get("destination")) or "?"
            label = f"Trecho {idx} • {origin} → {destination}"
            quote.scope_route_chips.append(label)
            status = "neutral"
            if quote.skip_mode:
                status = "flown" if quote.flown_segment == idx else "not_flown"
            elif segment.get("status") in {"flown", "not_flown"}:
                status = str(segment["status"])
            quote.scope_route_items.append({"label": label, "status": status, "segment": idx})

        skip_financial = data.get("_skip_financial") if isinstance(data.get("_skip_financial"), dict) else {}
        try:
            quote.skip_record_value = max(0.0, float(skip_financial.get("value") or quote.total or 0))
        except (TypeError, ValueError):
            quote.skip_record_value = max(0.0, float(quote.total or 0))
        try:
            quote.skip_commission_value = max(0.0, float(skip_financial.get("commission") or 0))
        except (TypeError, ValueError):
            quote.skip_commission_value = 0.0
        quote.is_skip_record = bool(quote.skip_mode)
        quote.has_skip_components = bool(
            quote.is_combined and any(isinstance(seg, dict) and seg.get("status") == "not_flown"
                                      for seg in quote.scope_segments)
        )
        partnership = data.get("_partnership") if isinstance(data.get("_partnership"), dict) else {}
        quote.operation_scope = str(partnership.get("operation_scope") or "").strip().lower()
        quote.operation_scope_label = {"national": "Nacional", "international": "Internacional"}.get(quote.operation_scope, "")
        quote.partner_airline = str(partnership.get("partner_airline") or "").strip()[:180]
        partner_logo_map = partner_logo_map or {}
        quote.partner_airline_logo_path = partner_logo_map.get(_normalized_token(quote.partner_airline), "")
        raw_segment_partners = partnership.get("segment_partners") if isinstance(partnership.get("segment_partners"), list) else []
        quote.segment_partner_airlines = []
        for item in raw_segment_partners[:12]:
            if not isinstance(item, dict):
                continue
            try:
                segment_number = int(item.get("segment") or 0)
            except (TypeError, ValueError):
                continue
            partner_name = str(item.get("partner_airline") or item.get("name") or "").strip()[:180]
            if segment_number < 1 or not partner_name:
                continue
            quote.segment_partner_airlines.append({
                "segment": segment_number,
                "name": partner_name,
                "logo_path": partner_logo_map.get(_normalized_token(partner_name), ""),
            })
        if not quote.segment_partner_airlines and quote.partner_airline:
            quote.segment_partner_airlines = [{
                "segment": 1,
                "name": quote.partner_airline,
                "logo_path": quote.partner_airline_logo_path,
            }]
        trip = getattr(quote, "trip", None)
        quote.scope_departure_date = str(scope_data.get("departure_date") or (trip.departure_date if trip else "") or "")
        quote.scope_return_date = str(scope_data.get("return_date") or (trip.return_date if trip else "") or "")

        # Data principal da opção Skip para exibição direta no Histórico.
        # Prioriza a data do trecho efetivamente voado; depois usa os campos
        # salvos da própria opção. Isso cobre registros antigos e novos.
        quote.skip_display_date = ""
        if quote.skip_mode:
            flown_index = max(0, int(quote.flown_segment or 1) - 1)
            if flown_index < len(quote.scope_segments):
                quote.skip_display_date = str(quote.scope_segments[flown_index].get("date") or "").strip()
            if not quote.skip_display_date:
                quote.skip_display_date = (
                    quote.scope_return_date
                    if int(quote.flown_segment or 1) > 1 and quote.scope_return_date
                    else quote.scope_departure_date
                )
        meta = _quote_meta(quote)
        airline = getattr(quote, "airline", None)
        quote.fare_brand = meta.get("fare_brand") or _default_fare_for_airline(airline.name if airline else "")
        quote.included_bags_per_passenger = _included_bags_for_fare(meta.get("included_bags_per_passenger", ""), quote.fare_brand)
        quote.exact_calculation_type = (quote.calculation_type.name if quote.calculation_type else "Cálculo")
        quote.cabin_class = meta.get("cabin_class") or ""
        quote.option_description = meta.get("description") or ""
        quote.extra_name_saved = meta.get("extra_name") or ""
        quote.extra_value_saved = meta.get("extra_value") if meta.get("extra_value") not in (None, "") else ""
        quote.method_label = "Registro Skip" if quote.skip_mode else _calculation_method_label(quote)
        if quote.is_combined:
            quote.method_label = "Combinação de opções"
            quote.fare_brand = quote.fare_brand or "Combinada"

        quote.flight_details = _quote_flight_details(quote, data, scope_data)
        quote.flight_detail_chips = _flight_detail_chips(quote.flight_details)

        if quote.skip_mode and not quote.skip_display_date and quote.flight_details:
            flown_index = max(0, int(quote.flown_segment or 1) - 1)
            flown_key = ""
            if flown_index < len(quote.scope_segments):
                flown_key = str(quote.scope_segments[flown_index].get("key") or "").strip().lower()
            for detail_index, detail in enumerate(quote.flight_details, start=1):
                if not isinstance(detail, dict):
                    continue
                detail_key = str(detail.get("segment_key") or detail.get("key") or "").strip().lower()
                if (flown_key and detail_key == flown_key) or (not flown_key and detail_index == flown_index + 1):
                    candidate_date = str(detail.get("departure_date") or detail.get("date") or "").strip()
                    if candidate_date:
                        quote.skip_display_date = candidate_date
                        break

        quote.segment_rows = _history_segment_rows(
            quote.scope_segments,
            quote.flight_details,
            quote.scope_departure_date,
            quote.scope_return_date,
            quote.skip_mode,
            quote.flown_segment,
            quote.skip_display_date,
        )
        partner_by_segment = {int(item.get("segment") or 0): item for item in quote.segment_partner_airlines}
        for row in quote.segment_rows:
            partner_info = partner_by_segment.get(int(row.get("segment") or 0))
            row["partner_airline"] = partner_info.get("name") if partner_info else ""
            row["partner_logo_path"] = partner_info.get("logo_path") if partner_info else ""
        if not quote.scope_departure_date and quote.flight_details:
            quote.scope_departure_date = str(quote.flight_details[0].get("departure_date") or "")
        if not quote.scope_return_date and len(quote.scope_segments) > 1:
            last_key = str(quote.scope_segments[-1].get("key") or "")
            quote.scope_return_date = next((
                str(item.get("departure_date") or "") for item in quote.flight_details
                if str(item.get("segment_key") or "") == last_key and item.get("departure_date")
            ), "")

        detail_counts: dict[str, int] = {}
        for detail in quote.flight_details[:20]:
            if isinstance(detail, dict):
                detail_key = str(detail.get("segment_key") or detail.get("label") or "voo")
                detail_counts[detail_key] = detail_counts.get(detail_key, 0) + 1
        quote.has_flexible_schedule = any(count > 1 for count in detail_counts.values())
    except Exception as exc:
        # A cotação continua visível mesmo que apenas os detalhes opcionais
        # estejam inválidos. O erro fica no log para diagnóstico.
        logger.warning("Não foi possível decorar a cotação %s no histórico: %s", getattr(quote, "id", "?"), exc)
    return quote



# ============================================================
# V5.10.6 - metadados visuais da opção (escopo, tarifa, classe e descrição)
# ============================================================

def _quote_input_data(quote: WebQuote | None) -> dict[str, Any]:
    if quote is None:
        return {}
    data = _safe_json(getattr(quote, "input_json", None), {})
    return data if isinstance(data, dict) else {}


def _nested_value(payload: Any, aliases: set[str], *, depth: int = 0) -> Any:
    # Mesmo resultado de antes; os nomes procurados são normalizados uma vez só.
    return _nested_value_normalized(payload, frozenset(_normalized_token(alias) for alias in aliases), depth)


def _nested_value_normalized(payload: Any, normalized_aliases: frozenset, depth: int = 0) -> Any:
    if depth > 5:
        return None
    if isinstance(payload, dict):
        for key, value in payload.items():
            if _normalized_token(key) in normalized_aliases and value not in (None, "", [], {}):
                return value
        for value in payload.values():
            if not isinstance(value, (dict, list)):
                continue
            found = _nested_value_normalized(value, normalized_aliases, depth + 1)
            if found not in (None, "", [], {}):
                return found
    elif isinstance(payload, list):
        for value in payload[:30]:
            if not isinstance(value, (dict, list)):
                continue
            found = _nested_value_normalized(value, normalized_aliases, depth + 1)
            if found not in (None, "", [], {}):
                return found
    return None


def _quote_meta(quote: WebQuote | None) -> dict[str, Any]:
    data = _quote_input_data(quote)
    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
    breakdown = _safe_json(getattr(quote, "breakdown_json", None), {}) if quote is not None else {}
    sources = [meta, data, breakdown]

    def pick(aliases: set[str], default: Any = "") -> Any:
        for source in sources:
            value = _nested_value(source, aliases)
            if value not in (None, "", [], {}):
                return value
        return default

    return {
        "fare_brand": str(pick({"fare_brand", "fare", "tarifa", "nome_tarifa", "familia_tarifaria", "fare_family"})).strip(),
        "cabin_class": str(pick({"cabin_class", "classe_cabine", "classe", "cabine", "booking_class", "classe_voo"})).strip(),
        "description": str(pick({"description", "option_description", "descricao", "observacao", "notes"})).strip(),
        "extra_name": str(pick({"extra_name", "nome_adicional", "adicional_nome"})).strip(),
        "extra_value": pick({"extra_value", "valor_adicional", "adicional_valor"}, ""),
    }


def _fallback_scope_data(quote: WebQuote, data: dict[str, Any], group: QuoteGroup | None = None) -> dict[str, Any]:
    """Reconstrói rota, trechos e datas sem apagar o que já foi salvo.

    A rotina usa, nesta ordem: dados da própria opção, viagem da opção e base da
    cotação/subcotação. Isso corrige opções antigas que ficaram com rota vazia
    depois de uma edição de tarifa ou de um formulário carregado sem JavaScript.
    """
    current = data.get("_scope") if isinstance(data.get("_scope"), dict) else {}
    trip = getattr(quote, "trip", None)
    quote_segments = _safe_json(getattr(trip, "segments_json", None), []) if trip else []
    if not isinstance(quote_segments, list):
        quote_segments = []

    travel_type = _normalize_travel_type(
        getattr(trip, "travel_type", None),
        segments=quote_segments,
        return_date=getattr(trip, "return_date", None),
    )
    fallback_segments = [dict(item) for item in quote_segments if isinstance(item, dict)]

    if not fallback_segments and (getattr(quote, "origin", None) or getattr(quote, "destination", None)):
        fallback_segments = [{
            "key": "outbound",
            "origin": _clean_code(getattr(quote, "origin", "")),
            "destination": _clean_code(getattr(quote, "destination", "")),
            "date": getattr(trip, "departure_date", "") if trip else "",
        }]
        if travel_type == "round_trip":
            fallback_segments.append({
                "key": "return",
                "origin": _clean_code(getattr(quote, "destination", "")),
                "destination": _clean_code(getattr(quote, "origin", "")),
                "date": getattr(trip, "return_date", "") if trip else "",
            })

    current_key = str(current.get("key") or "").strip()
    variant_data = data.get("_variant") if isinstance(data.get("_variant"), dict) else {}
    variant_key = str(variant_data.get("key") or "primary")
    group_scope: dict[str, Any] = {}
    if group is not None:
        try:
            group_base = _base_from_group(group, variant_key)
            wanted_key = current_key or ({"one_way": "one_way", "round_trip": "round_trip", "multi_city": "multi_city"}.get(travel_type, "one_way"))
            group_scope = _scope_from_key(group_base, wanted_key)
            recovered = [dict(item) for item in (group_scope.get("segments") or []) if isinstance(item, dict)]
            if recovered:
                extra_airport = _clean_code(current.get("extra_airport"))
                if wanted_key == "skip_normal" and len(recovered) > 1 and extra_airport:
                    recovered[1]["destination"] = extra_airport
                elif wanted_key == "skip_inverse" and recovered and extra_airport:
                    recovered[0]["origin"] = extra_airport
                if not fallback_segments:
                    fallback_segments = recovered
                else:
                    merged_segments = []
                    for idx in range(max(len(fallback_segments), len(recovered))):
                        own = dict(fallback_segments[idx]) if idx < len(fallback_segments) else {}
                        base_seg = dict(recovered[idx]) if idx < len(recovered) else {}
                        for key in ("key", "origin", "destination", "date", "label"):
                            if own.get(key) in (None, "") and base_seg.get(key) not in (None, ""):
                                own[key] = base_seg.get(key)
                        merged_segments.append(own)
                    fallback_segments = merged_segments
        except Exception as exc:
            logger.warning("Não foi possível recuperar a rota da cotação %s pelo grupo: %s", getattr(quote, "id", "?"), exc)

    label = {"one_way": "Somente ida", "round_trip": "Ida e volta", "multi_city": "Multitrecho"}.get(travel_type, "Cálculo")
    key = {"one_way": "one_way", "round_trip": "round_trip", "multi_city": "multi_city"}.get(travel_type, "one_way")
    fallback = {
        "key": current_key or str(group_scope.get("key") or key),
        "label": str(current.get("label") or group_scope.get("label") or label),
        "segments": fallback_segments,
        "departure_date": str((getattr(trip, "departure_date", "") if trip else "") or group_scope.get("departure_date") or ""),
        "return_date": str((getattr(trip, "return_date", "") if trip else "") or group_scope.get("return_date") or ""),
        "skip_mode": str(current.get("skip_mode") or group_scope.get("skip_mode") or ""),
        "flown_segment": current.get("flown_segment") or group_scope.get("flown_segment"),
    }

    merged = dict(fallback)
    if current:
        merged.update({k: v for k, v in current.items() if v not in (None, "", [], {})})
        current_segments = current.get("segments") if isinstance(current.get("segments"), list) else []
        if current_segments:
            fixed_segments = []
            for idx in range(max(len(current_segments), len(fallback_segments))):
                own = dict(current_segments[idx]) if idx < len(current_segments) and isinstance(current_segments[idx], dict) else {}
                base_seg = dict(fallback_segments[idx]) if idx < len(fallback_segments) else {}
                for field in ("key", "origin", "destination", "date", "label"):
                    if own.get(field) in (None, "") and base_seg.get(field) not in (None, ""):
                        own[field] = base_seg.get(field)
                fixed_segments.append(own)
            merged["segments"] = fixed_segments
        else:
            merged["segments"] = fallback_segments
    merged["departure_date"] = str(current.get("departure_date") or fallback["departure_date"] or "")
    merged["return_date"] = str(current.get("return_date") or fallback["return_date"] or "")
    return merged

def _quote_flight_details(quote: WebQuote, data: dict[str, Any], scope_data: dict[str, Any]) -> list[dict[str, Any]]:
    raw = data.get("_flight_details")
    if raw in (None, "", []):
        raw = _nested_value(data, {"flight_details", "flight_options", "horarios_voo", "possibilidades_voo", "schedule_options"})
    selected_segments = scope_data.get("segments") if isinstance(scope_data.get("segments"), list) else []
    scope_key = str(scope_data.get("key") or "one_way")
    normalized = _normalize_flight_details(raw or [], selected_segments, scope_key)
    if normalized:
        return normalized

    trip = getattr(quote, "trip", None)
    trip_segments = _safe_json(getattr(trip, "segments_json", None), []) if trip else []
    source_segments = selected_segments or (trip_segments if isinstance(trip_segments, list) else [])
    details: list[dict[str, Any]] = []
    for idx, segment in enumerate(source_segments[:24]):
        if not isinstance(segment, dict):
            continue
        key = str(segment.get("key") or ("outbound" if idx == 0 else ("return" if idx == 1 and scope_key == "round_trip" else f"segment_{idx+1}")))
        dep_date = _clean_date_value(segment.get("departure_date") or segment.get("date"))
        dep_time = _clean_time_value(segment.get("departure_time") or segment.get("time") or segment.get("hora_saida"))
        arr_date = _clean_date_value(segment.get("arrival_date") or segment.get("date_arrival") or segment.get("data_chegada"))
        arr_time = _clean_time_value(segment.get("arrival_time") or segment.get("hora_chegada"))
        if not any([dep_date, dep_time, arr_date, arr_time]):
            continue
        details.append({
            "segment_key": key, "label": _flight_segment_label(key, idx),
            "origin": _clean_code(segment.get("origin")), "destination": _clean_code(segment.get("destination")),
            "departure_date": dep_date, "departure_time": dep_time,
            "arrival_date": arr_date, "arrival_time": arr_time,
            # Mesmo formato de _normalize_flight_details: o seletor de horários
            # do histórico lê estes campos e não pode receber chaves ausentes.
            "stops": [], "legs": [], "duration_minutes": None, "wait_minutes": [],
            "preferred": not any(d.get("segment_key") == key for d in details),
            "_source_index": -1,
        })

    if details:
        return details

    dep_date = _clean_date_value(scope_data.get("departure_date") or (getattr(trip, "departure_date", "") if trip else ""))
    ret_date = _clean_date_value(scope_data.get("return_date") or (getattr(trip, "return_date", "") if trip else ""))
    dep_time = _clean_time_value(_nested_value(data, {"departure_time", "hora_embarque", "horario_ida", "hora_saida"}))
    arr_time = _clean_time_value(_nested_value(data, {"arrival_time", "hora_desembarque", "hora_chegada"}))
    if dep_date or dep_time or arr_time:
        details.append({
            "segment_key": "outbound", "label": "Ida",
            "origin": _clean_code(getattr(quote, "origin", "")), "destination": _clean_code(getattr(quote, "destination", "")),
            "departure_date": dep_date, "departure_time": dep_time,
            "arrival_date": dep_date if arr_time else "", "arrival_time": arr_time,
        })
    if ret_date:
        details.append({
            "segment_key": "return", "label": "Volta",
            "origin": _clean_code(getattr(quote, "destination", "")), "destination": _clean_code(getattr(quote, "origin", "")),
            "departure_date": ret_date, "departure_time": "", "arrival_date": "", "arrival_time": "",
        })
    return details


def _format_saved_calculation_value(value: Any, field: CalculationField | Any) -> str:
    """Formata SOMENTE a exibição de valores já salvos na tela de edição.

    Não altera o banco nem o cálculo. Corrige formatos quebrados por versões
    antigas, por exemplo ``2,40747`` / ``2.40747`` -> ``2.407,47``.
    Campos de pontos/milhas (ex.: ``556.500``) ficam intactos.
    """
    raw = str(value if value is not None else "").strip()
    if not raw:
        return raw

    field_type = str(getattr(field, "field_type", "") or "").strip().lower()
    if field_type == "miles" or _field_semantic_type(field) == "miles":
        try:
            return f"{_parse_miles_field(raw):.3f}"
        except (TypeError, ValueError):
            return raw
    if field_type in {"select", "text", "integer", "percent"}:
        return raw

    key = _normalized_token(getattr(field, "key", ""))
    label = _normalized_token(getattr(field, "label", ""))

    # Pontos/milhas são grandezas, não dinheiro. O ponto pode ser parte da
    # forma como o usuário prefere visualizar (ex.: 556.500), então preserva.
    non_money_keys = {
        "milhas", "milha", "pontos", "ponto", "numero_trechos",
        "passageiros", "bebes", "bagagens", "quantidade",
        "desconto", "desconto_taxa", "juros",
    }
    if key in non_money_keys or any(token in label for token in ("milhas", "pontos", "percentual", "porcentagem")):
        return raw

    try:
        step = float(getattr(field, "step", 0) or 0)
    except (TypeError, ValueError):
        step = 0.0

    money_hints = (
        "taxa", "valor", "preco", "custo", "dinheiro", "milheiro",
        "bagagem", "comissao", "tarifa", "adicional", "imposto",
    )
    is_money = (0 < step <= 0.01) or any(token in key or token in label for token in money_hints)
    if not is_money:
        return raw

    compact = raw.replace("R$", "").replace(" ", "")
    if not compact:
        return raw

    sign = "-" if compact.startswith("-") else ""
    unsigned = compact[1:] if sign else compact

    def grouped(integer_digits: str) -> str:
        digits = re.sub(r"\\D", "", str(integer_digits or ""))
        if not digits:
            return "0"
        digits = digits.lstrip("0") or "0"
        parts: list[str] = []
        while len(digits) > 3:
            parts.append(digits[-3:])
            digits = digits[:-3]
        parts.append(digits)
        return ".".join(reversed(parts))

    # Já está correto com separador de milhar e centavos: 2.407,47.
    br_grouped = re.fullmatch(r"(\\d{1,3}(?:\\.\\d{3})*),(\\d{1,2})", unsigned)
    if br_grouped:
        return f"{sign}{br_grouped.group(1)},{br_grouped.group(2)}"

    # Brasileiro sem separador de milhar: 2407,47 -> 2.407,47.
    br_plain = re.fullmatch(r"(\\d+),(\\d{1,2})", unsigned)
    if br_plain:
        return f"{sign}{grouped(br_plain.group(1))},{br_plain.group(2)}"

    # Bug observado: 2,40747 -> 2.407,47.
    broken_comma = re.fullmatch(r"(\\d{1,3}),(\\d{3,})", unsigned)
    if broken_comma:
        digits = broken_comma.group(1) + broken_comma.group(2)
        if len(digits) > 2:
            return f"{sign}{grouped(digits[:-2])},{digits[-2:]}"

    # Outro formato de versões anteriores: 2,407,47.
    if unsigned.count(",") > 1 and re.fullmatch(r"[\\d,]+", unsigned):
        digits = re.sub(r"\\D", "", unsigned)
        if len(digits) > 2:
            return f"{sign}{grouped(digits[:-2])},{digits[-2:]}"

    # Decimal americano: 2407.47 -> 2.407,47.
    american = re.fullmatch(r"(\\d+)\\.(\\d{1,2})", unsigned)
    if american:
        return f"{sign}{grouped(american.group(1))},{american.group(2).ljust(2, '0')}"

    # Bug também pode aparecer como 2.40747 (ponto deslocado e 4+ dígitos
    # depois dele). Junta os dígitos e usa as duas últimas casas como centavos.
    broken_dot = re.fullmatch(r"(\\d{1,3})\\.(\\d{4,})", unsigned)
    if broken_dot:
        digits = broken_dot.group(1) + broken_dot.group(2)
        if len(digits) > 2:
            return f"{sign}{grouped(digits[:-2])},{digits[-2:]}"

    return raw


def _parse_amount(value: Any, *, field_name: str = "valor") -> float:
    """Converte valores monetários digitados com ponto ou vírgula."""
    text = str(value or "").strip().replace("R$", "").replace(" ", "")
    if not text:
        return 0.0
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        parsed = float(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido") from exc
    if parsed < 0:
        raise ValueError(f"{field_name} não pode ser negativo")
    return round(parsed, 2)


def _field_semantic_type(field: CalculationField | Any) -> str:
    """Resolve o tipo financeiro real do campo, inclusive cadastros antigos."""
    explicit = str(getattr(field, "field_type", "") or "").strip().lower()
    if explicit in {"miles", "integer", "percent", "text", "select"}:
        return explicit
    key = _normalized_token(getattr(field, "key", ""))
    label = _normalized_token(getattr(field, "label", ""))
    combined = f"{key} {label}"
    # Campos de quantidade de pontos/milhas (ex.: "Pontos/Milhas totais em
    # milheiros" da Azul) são SEMPRE milhas com 3 casas, mesmo que o cadastro
    # antigo no banco esteja como "money"/"number". "milheiro" no rótulo não
    # transforma o campo em dinheiro; só valor/taxa/preço/custo/dinheiro.
    money_words = ("valor", "taxa", "preco", "custo", "dinheiro", "imposto", "comissao", "tarifa")
    is_points_quantity = (
        key in {"milhas", "milha", "pontos", "ponto", "avios"}
        or (any(token in combined for token in ("milha", "ponto", "avios")) and not any(word in label for word in money_words))
    )
    if is_points_quantity:
        return "miles"
    if explicit == "money":
        return explicit
    if any(token in combined for token in (
        "taxa", "valor", "preco", "custo", "dinheiro", "milheiro",
        "bagagem", "comissao", "tarifa", "adicional", "imposto"
    )):
        return "money"
    return explicit or "number"


PONTOS_DINHEIRO_KEYS = {"azul_pontos_dinheiro", "azulpelomundo_pontos_dinheiro"}
# Campos da Azul Pontos + Dinheiro que continuam no cálculo, mas não aparecem na tela.
PONTOS_DINHEIRO_HIDDEN_FIELDS = {"desconto_taxa", "taxa_resgate_por_pax_trecho", "numero_trechos"}


PAGANTE_KEYS = {"valor_site", "gol_desagio"}


def _pagante_calc_type(db: Session, airline: Airline) -> CalculationType | None:
    """Tipo usado na aba Pagante desta companhia (cria se não existir)."""
    types = list(airline.calculation_types or [])
    for key in ("gol_desagio", "valor_site"):
        found = next((t for t in types if t.active and t.legacy_key == key), None)
        if found is not None:
            return found
    slug = f"{airline.slug}-pagante"
    existing = next((t for t in types if t.slug == slug), None)
    if existing is not None:
        existing.active = True
        db.flush()
        return existing
    calc_type = CalculationType(
        name="Pagante", slug=slug, legacy_key="valor_site", active=True, is_default=False,
        description="Valor cheio da companhia menos o desconto (%) informado.",
        formula="(milhas * milheiro) + taxa", apply_mode="total",
    )
    for index, (key, label, field_type, default) in enumerate((
        ("valor_site", "Valor cheio na companhia", "money", "0"),
        ("desconto_site", "Desconto (%)", "percent", "0"),
        ("bagagem_unitaria", "Bagagem adicional por unidade", "money", "0"),
    )):
        calc_type.fields.append(CalculationField(key=key, label=label, field_type=field_type, default_value=default, required=False, order_index=index))
    airline.calculation_types.append(calc_type)
    db.flush()
    return calc_type


def _parse_money_field(value: Any, *, field_name: str = "valor") -> float:
    """Valor monetário estrito: aceita padrão BR/US e no máximo 2 casas decimais."""
    raw = str(value or "").strip().replace("R$", "").replace(" ", "")
    if not raw:
        return 0.0
    if raw.startswith("-"):
        raise ValueError(f"{field_name} não pode ser negativo")
    if not re.fullmatch(r"[0-9.,]+", raw):
        raise ValueError(f"{field_name} inválido")

    normalized = raw
    if "," in raw and "." in raw:
        # 1.341,96 ou 1,341.96
        if raw.rfind(",") > raw.rfind("."):
            decimal = raw.rsplit(",", 1)[1]
            if len(decimal) > 2:
                raise ValueError(f"{field_name} deve ter no máximo 2 casas decimais")
            normalized = raw.replace(".", "").replace(",", ".")
        else:
            decimal = raw.rsplit(".", 1)[1]
            if len(decimal) > 2:
                raise ValueError(f"{field_name} deve ter no máximo 2 casas decimais")
            normalized = raw.replace(",", "")
    elif "," in raw:
        parts = raw.split(",")
        if len(parts) != 2 or len(parts[1]) > 2:
            raise ValueError(f"{field_name} deve ter no máximo 2 casas decimais")
        normalized = f"{parts[0]}.{parts[1]}"
    elif "." in raw:
        # Padrão BR com agrupamento de milhar: 1.341 ou 1.341.900
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
            normalized = raw.replace(".", "")
        else:
            parts = raw.split(".")
            if len(parts) != 2 or len(parts[1]) > 2:
                raise ValueError(f"{field_name} deve ter no máximo 2 casas decimais")
    try:
        parsed = float(normalized)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido") from exc
    if parsed < 0:
        raise ValueError(f"{field_name} não pode ser negativo")
    return round(parsed, 2)


def _parse_miles_field(value: Any, *, field_name: str = "milhas/pontos") -> float:
    """Normaliza pontos/milhas em milheiros com 3 casas decimais.

    Neste campo ponto e vírgula têm o mesmo significado: separador decimal.
    Exemplos equivalentes: 1, 1.0, 1,00, 1.000 -> 1.000;
    0,5, 0.5, 0,500, 0.500 -> 0.500. Quando houver mais de um
    separador, o último grupo é a parte decimal e os anteriores formam a
    parte inteira (ex.: 1.421.400 -> 1421.400).
    """
    raw = str(value or "").strip().replace(" ", "")
    if not raw:
        return 0.0
    if raw.startswith("-") or not re.fullmatch(r"[0-9.,]+", raw):
        raise ValueError(f"{field_name} inválido")

    parts = re.split(r"[.,]", raw)
    if any(part == "" for part in parts):
        raise ValueError(f"{field_name} inválido")
    if len(parts) == 1:
        normalized = parts[0]
    else:
        decimal = parts[-1]
        if len(decimal) > 3:
            raise ValueError(f"{field_name} deve ter no máximo 3 casas decimais")
        integer = "".join(parts[:-1]) or "0"
        normalized = f"{integer}.{decimal}"
    try:
        parsed = float(normalized)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido") from exc
    if parsed < 0:
        raise ValueError(f"{field_name} não pode ser negativo")
    return round(parsed, 3)



# ============================================================
# V5.10.12 - horários e múltiplas possibilidades de voo por opção
# ============================================================

def _clean_date_value(value: Any) -> str:
    text = str(value or "").strip()[:10]
    if not text:
        return ""
    return _valid_iso_date(text)


@functools.lru_cache(maxsize=4096)
def _valid_iso_date(text: str) -> str:
    # As mesmas datas se repetem em todas as opções do histórico: valida uma vez só.
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return text
    except ValueError:
        return ""


def _clean_time_value(value: Any) -> str:
    text = str(value or "").strip()[:5]
    if not re.fullmatch(r"\d{2}:\d{2}", text):
        return ""
    try:
        hour, minute = (int(part) for part in text.split(":", 1))
    except (TypeError, ValueError):
        return ""
    return text if 0 <= hour <= 23 and 0 <= minute <= 59 else ""


def _flight_segment_label(segment_key: str, index: int = 0) -> str:
    key = str(segment_key or "").strip().lower()
    if key in {"outbound", "one_way", "ida"}:
        return "Ida"
    if key in {"return", "volta"}:
        return "Volta"
    match = re.search(r"(\d+)$", key)
    if match:
        return f"Trecho {match.group(1)}"
    return f"Trecho {index + 1}" if index >= 0 else "Voo"


def _flight_airport_code(value: Any) -> str:
    """Código IATA de 3 letras escolhido na opção; qualquer outra coisa vira vazio."""
    code = _clean_code(value)
    return code if re.fullmatch(r"[A-Z]{3}", code) else ""


def _duration_minutes_value(value: Any) -> int | None:
    """Aceita 472, "7:52", "7h52", "7h 52min", "1h28min" ou "45min"."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        minutes = int(value)
        return minutes if 0 < minutes <= 7 * 24 * 60 else None
    text = str(value).strip().lower().replace(" ", "")
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,3})[:h](\d{1,2})?(?:m|min)?", text)
    if match:
        minutes = int(match.group(1)) * 60 + int(match.group(2) or 0)
    elif re.fullmatch(r"\d{1,4}(?:m|min)", text):
        minutes = int(re.sub(r"\D", "", text))
    elif text.isdigit():
        minutes = int(text)
    else:
        return None
    return minutes if 0 < minutes <= 7 * 24 * 60 else None


def _local_connection_waits(legs: list[dict[str, Any]]) -> list[int | None]:
    """Espera em cada conexão usando horários locais.

    Chegada e nova saída acontecem no MESMO aeroporto, então o fuso não muda
    a conta. Permite mostrar a espera mesmo sem os fusos preenchidos.
    """
    waits: list[int | None] = []
    for index in range(1, len(legs)):
        prev_arrival = str(legs[index - 1].get("arrival") or "")
        departure = str(legs[index].get("departure") or "")
        try:
            minutes = int((datetime.strptime(departure, "%Y-%m-%dT%H:%M") - datetime.strptime(prev_arrival, "%Y-%m-%dT%H:%M")).total_seconds() // 60)
        except ValueError:
            minutes = -1
        waits.append(minutes if minutes >= 0 else None)
    return waits if any(item is not None for item in waits) else []


def _normalize_flight_details(raw: Any, selected_segments: list[dict[str, Any]], scope_key: str) -> list[dict[str, Any]]:
    """Normaliza datas e horários opcionais sem exigir migração de banco.

    Os detalhes ficam dentro de ``WebQuote.input_json``. Assim, instalações
    existentes recebem a função sem alterar tabelas e cada opção calculada pode
    manter diversas possibilidades para o mesmo trecho.
    """
    if isinstance(raw, str):
        items = _safe_json(raw, [])
    else:
        items = raw
    if not isinstance(items, list):
        return []

    segments: list[dict[str, Any]] = []
    for idx, segment in enumerate(selected_segments or []):
        if not isinstance(segment, dict):
            continue
        key = str(segment.get("key") or f"segment_{idx + 1}").strip()
        segments.append({
            "key": key,
            "origin": _clean_code(segment.get("origin")),
            "destination": _clean_code(segment.get("destination")),
            "label": _flight_segment_label(key, idx),
        })

    if not segments:
        fallback_key = "return" if str(scope_key) == "return" else ("outbound" if str(scope_key) in {"outbound", "one_way", "round_trip"} else str(scope_key or "outbound"))
        segments = [{"key": fallback_key, "origin": "", "destination": "", "label": _flight_segment_label(fallback_key, 0)}]

    by_key = {segment["key"]: segment for segment in segments}
    default_key = segments[0]["key"]
    normalized: list[dict[str, Any]] = []

    for source_index, item in enumerate(items[:20]):
        if not isinstance(item, dict):
            continue
        segment_key = str(item.get("segment_key") or item.get("kind") or default_key).strip()
        if segment_key not in by_key:
            segment_key = default_key
        segment = by_key[segment_key]
        # Aeroporto específico escolhido NESTA opção (ex.: cotação SAO → FOR,
        # opção 1 em GRU e opção 2 em VCP). Vazio = usa o da cotação.
        origin_airport = _flight_airport_code(item.get("origin_airport"))
        destination_airport = _flight_airport_code(item.get("destination_airport"))
        origin = origin_airport or segment["origin"]
        destination = destination_airport or segment["destination"]
        departure_date = _clean_date_value(item.get("departure_date") or item.get("date"))
        departure_time = _clean_time_value(item.get("departure_time"))
        arrival_date = _clean_date_value(item.get("arrival_date"))
        arrival_time = _clean_time_value(item.get("arrival_time"))

        # Cada alternativa pertence ao MESMO cálculo e à MESMA companhia.
        # As conexões e horários são metadados; não alteram o preço nem bagagens.
        raw_stops = item.get("stops") if isinstance(item.get("stops"), list) else []
        stops = []
        for raw_stop in raw_stops[:4]:
            code = _clean_code(raw_stop)
            if code and re.fullmatch(r"[A-Z]{3}", code) and code not in (origin, destination) and code not in stops:
                stops.append(code)
        airports = [origin, *stops, destination]
        raw_legs = item.get("legs") if isinstance(item.get("legs"), list) else []
        normalized_legs = []
        valid_times = bool(raw_legs and len(raw_legs) == len(airports) - 1)
        for leg_index in range(len(airports) - 1):
            src = raw_legs[leg_index] if leg_index < len(raw_legs) and isinstance(raw_legs[leg_index], dict) else {}
            dep = str(src.get("departure") or "")[:16]
            arr = str(src.get("arrival") or "")[:16]
            tz_dep = str(src.get("origin_tz") or "")[:6]
            tz_arr = str(src.get("destination_tz") or "")[:6]
            try:
                dep = datetime.strptime(dep, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M") if dep else ""
                arr = datetime.strptime(arr, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M") if arr else ""
            except ValueError:
                dep, arr = "", ""
            if not re.fullmatch(r"[+-](?:0\d|1[0-4]):(?:00|30|45)", tz_dep): tz_dep = ""
            if not re.fullmatch(r"[+-](?:0\d|1[0-4]):(?:00|30|45)", tz_arr): tz_arr = ""
            # Sem fuso informado: aeroportos brasileiros têm fuso fixo (sem horário de verão).
            tz_dep = tz_dep or br_airport_utc_offset(airports[leg_index])
            tz_arr = tz_arr or br_airport_utc_offset(airports[leg_index + 1])
            normalized_legs.append({"origin": airports[leg_index], "destination": airports[leg_index + 1],
                                    "departure": dep, "arrival": arr, "origin_tz": tz_dep, "destination_tz": tz_arr})
            if not dep or not arr or not tz_dep or not tz_arr: valid_times = False
        def utc(schedule_time, offset):
            if not schedule_time or not offset:return None
            dt = datetime.strptime(schedule_time, "%Y-%m-%dT%H:%M")
            sign = 1 if offset[0] == "+" else -1
            minutes = int(offset[1:3]) * 60 + int(offset[4:6])
            return dt - timedelta(minutes=sign * minutes)
        waits = []
        duration = None
        if valid_times:
            for leg_index, leg in enumerate(normalized_legs):
                dep = utc(leg["departure"], leg["origin_tz"])
                arr = utc(leg["arrival"], leg["destination_tz"])
                if arr is None or dep is None or arr < dep: valid_times = False
                if leg_index:
                    prev = normalized_legs[leg_index - 1]
                    prev_arr = utc(prev["arrival"], prev["destination_tz"])
                    wait = int((dep - prev_arr).total_seconds() // 60) if dep and prev_arr else -1
                    waits.append(wait if wait >= 0 else None)
                    if wait < 0:valid_times = False
            if valid_times:
                duration = int((utc(normalized_legs[-1]["arrival"], normalized_legs[-1]["destination_tz"]) -
                                utc(normalized_legs[0]["departure"], normalized_legs[0]["origin_tz"])).total_seconds() // 60)
        if normalized_legs and normalized_legs[0]["departure"]:
            departure_date = normalized_legs[0]["departure"][:10]
            departure_time = normalized_legs[0]["departure"][11:16]
        if normalized_legs and normalized_legs[-1]["arrival"]:
            arrival_date = normalized_legs[-1]["arrival"][:10]
            arrival_time = normalized_legs[-1]["arrival"][11:16]
        manual_duration = _duration_minutes_value(item.get("duration_manual"))
        raw_manual_waits = item.get("stop_waits") if isinstance(item.get("stop_waits"), list) else []
        manual_waits = [_duration_minutes_value(value) for value in raw_manual_waits[:len(stops)]]
        # Nº do voo (ex.: "LA3456" ou "LA3601 / LA4410"): só letras, números, espaço, "/" e "-".
        flight_number = re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 /-]", "", str(item.get("flight_number") or "").upper())).strip()[:40]
        if not any([departure_date, departure_time, arrival_date, arrival_time, stops,
                    origin_airport, destination_airport, manual_duration, flight_number,
                    any(leg.get("departure") or leg.get("arrival") for leg in normalized_legs)]):
            continue
        if not arrival_date and departure_date and arrival_time:
            arrival_date = departure_date
        if duration is None and departure_date and departure_time and arrival_date and arrival_time:
            # Sem trechos detalhados: duração pelo embarque/desembarque do próprio
            # horário, quando os dois aeroportos têm fuso conhecido.
            try:
                start = utc(f"{departure_date}T{departure_time}", br_airport_utc_offset(origin))
                finish = utc(f"{arrival_date}T{arrival_time}", br_airport_utc_offset(destination))
            except ValueError:
                start = finish = None
            if start and finish and finish > start:
                duration = int((finish - start).total_seconds() // 60)
        duration_is_manual = False
        if duration is None and manual_duration:
            duration, duration_is_manual = manual_duration, True
        computed_waits = waits if valid_times else _local_connection_waits(normalized_legs)
        final_waits: list[int | None] = []
        for wait_index in range(len(stops)):
            computed = computed_waits[wait_index] if wait_index < len(computed_waits) else None
            manual = manual_waits[wait_index] if wait_index < len(manual_waits) else None
            final_waits.append(computed if computed is not None else manual)
        if not any(value is not None for value in final_waits):
            final_waits = []

        normalized.append({
            "segment_key": segment_key,
            "kind": "ida" if segment_key in {"outbound", "one_way"} else ("volta" if segment_key == "return" else "trecho"),
            "label": segment["label"],
            "origin": origin,
            "destination": destination,
            "origin_airport": origin_airport,
            "destination_airport": destination_airport,
            "route_origin": segment["origin"],
            "route_destination": segment["destination"],
            "departure_date": departure_date,
            "departure_time": departure_time,
            "arrival_date": arrival_date,
            "arrival_time": arrival_time,
            "stops": stops,
            "legs": normalized_legs,
            "duration_minutes": duration,
            "duration_manual": manual_duration if duration_is_manual else (manual_duration or None),
            "wait_minutes": final_waits,
            "stop_waits": manual_waits,
            # Regra: sem parada cadastrada = voo direto (inclui registros antigos).
            "is_direct": not stops,
            "preferred": bool(item.get("preferred")),
            "_source_index": source_index,
            **({"flight_number": flight_number} if flight_number else {}),
        })
    # Uma única opção destacada por sentido. Cotações antigas usam a primeira.
    seen = set()
    for row in normalized:
        key = row["segment_key"]
        if key not in seen:
            chosen = next((opt for opt in normalized if opt["segment_key"] == key and opt["preferred"]), None)
            if chosen is None:chosen = next(opt for opt in normalized if opt["segment_key"] == key)
            chosen["preferred"] = True
            seen.add(key)
        if row is not next((opt for opt in normalized if opt["segment_key"] == key and opt["preferred"]), None):
            row["preferred"] = False
    return normalized


def _display_short_date(value: Any) -> str:
    text = _clean_date_value(value)
    if not text:
        return ""
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%d/%m")
    except ValueError:
        return text


def _flight_detail_chips(details: Any) -> list[str]:
    if not isinstance(details, list):
        return []
    totals: dict[str, int] = {}
    for item in details:
        if isinstance(item, dict):
            key = str(item.get("segment_key") or item.get("label") or "voo")
            totals[key] = totals.get(key, 0) + 1

    positions: dict[str, int] = {}
    chips: list[str] = []
    for item in details[:20]:
        if not isinstance(item, dict):
            continue
        key = str(item.get("segment_key") or item.get("label") or "voo")
        positions[key] = positions.get(key, 0) + 1
        label = str(item.get("label") or _flight_segment_label(key)).strip() or "Voo"
        if totals.get(key, 0) > 1:
            label = f"{label} {positions[key]}"

        dep_date = _display_short_date(item.get("departure_date"))
        dep_time = _clean_time_value(item.get("departure_time"))
        arr_date = _display_short_date(item.get("arrival_date"))
        arr_time = _clean_time_value(item.get("arrival_time"))
        departure = " - ".join(part for part in [dep_date, dep_time] if part)
        if arr_date and arr_date == dep_date:
            arrival = arr_time
        else:
            arrival = " - ".join(part for part in [arr_date, arr_time] if part)

        schedule = departure
        if arrival:
            schedule = f"{departure} → {arrival}" if departure else f"Chegada {arrival}"
        if item.get("preferred"): label += " ✓"
        if item.get("stops"):
            label += " via " + " / ".join(item["stops"])
        if isinstance(item.get("duration_minutes"), int):
            minutes = item["duration_minutes"]
            label += f" • {minutes // 60}h{minutes % 60:02d}"
        chips.append(f"{label} • {schedule}" if schedule else label)
    return chips


def _display_full_date(value: Any) -> str:
    text = _clean_date_value(value)
    if not text:
        return ""
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return text


def _detail_schedule_text(item: dict[str, Any]) -> str:
    dep_date = _display_full_date(item.get("departure_date"))
    dep_time = _clean_time_value(item.get("departure_time"))
    arr_date = _display_full_date(item.get("arrival_date"))
    arr_time = _clean_time_value(item.get("arrival_time"))
    departure = " - ".join(part for part in [dep_date, dep_time] if part)
    if arr_date and arr_date == dep_date:
        arrival = arr_time
    else:
        arrival = " - ".join(part for part in [arr_date, arr_time] if part)
    if departure and arrival:
        return f"{departure} → {arrival}"
    if departure:
        return departure
    if arrival:
        return f"Chegada {arrival}"
    return ""


def _flight_view(flight: Any, origin: str, destination: str, display_date: str) -> dict[str, Any]:
    """Dados prontos para o bloco visual do voo (direto ou com conexões).

    Sem alternativa salva (cotações antigas) o voo é tratado como DIRETO e
    mostra só origem → destino e a data, sem horários fictícios.
    """
    item = flight if isinstance(flight, dict) else {}
    raw_stops = item.get("stops") if isinstance(item.get("stops"), list) else []
    stops = [str(stop).strip().upper() for stop in raw_stops if str(stop or "").strip()]
    raw_waits = item.get("wait_minutes") if isinstance(item.get("wait_minutes"), list) else []
    waits = [value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None for value in raw_waits]
    waits = (waits + [None] * len(stops))[:len(stops)]
    duration = item.get("duration_minutes")
    if not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0:
        duration = None
    dep_date = _clean_date_value(item.get("departure_date"))
    arr_date = _clean_date_value(item.get("arrival_date"))
    day_offset = 0
    if dep_date and arr_date:
        try:
            day_offset = (datetime.strptime(arr_date, "%Y-%m-%d") - datetime.strptime(dep_date, "%Y-%m-%d")).days
        except ValueError:
            day_offset = 0
    real_origin = _clean_code(item.get("origin")) or origin
    real_destination = _clean_code(item.get("destination")) or destination
    # Cidade de cada parada para a mensagem ("Parada em Roma FCO").
    from ..services.travel_data import airport_city_label
    stop_cities = [str(airport_city_label(code) or "").split(" (")[0].split("/")[0].strip() for code in stops]
    return {
        "origin": real_origin if real_origin != "?" else "",
        "destination": real_destination if real_destination != "?" else "",
        "stops": stops,
        "stop_cities": stop_cities,
        "waits": waits,
        "is_direct": not stops,
        "departure_time": _clean_time_value(item.get("departure_time")),
        "arrival_time": _clean_time_value(item.get("arrival_time")),
        "date": _display_full_date(dep_date) or display_date,
        "day_offset": max(0, min(day_offset, 3)),
        "duration_minutes": duration,
    }


def _history_segment_rows(
    segments: Any,
    details: Any,
    departure_date: str = "",
    return_date: str = "",
    skip_mode: str = "",
    flown_segment: int | None = None,
    skip_date: str = "",
) -> list[dict[str, Any]]:
    raw_segments = segments if isinstance(segments, list) else []
    raw_details = details if isinstance(details, list) else []
    rows: list[dict[str, Any]] = []
    for idx, segment in enumerate(raw_segments[:24], start=1):
        if not isinstance(segment, dict):
            continue
        key = str(segment.get("key") or f"segment_{idx}")
        origin = _clean_code(segment.get("origin")) or "?"
        destination = _clean_code(segment.get("destination")) or "?"
        status = "neutral"
        if skip_mode:
            status = "flown" if int(flown_segment or 0) == idx else "not_flown"
        elif segment.get("status") in {"flown", "not_flown"}:
            status = str(segment["status"])
        key_norm = str(key).strip().lower()
        aliases = {key_norm, f"segment_{idx}", f"trecho_{idx}", str(idx)}
        if idx == 1:
            aliases.update({"outbound", "one_way", "ida", "skip_normal_1", "skip_inverse_1"})
        if idx == 2:
            aliases.update({"return", "volta", "skip_normal_2", "skip_inverse_2"})
        matched = []
        for detail_index, item in enumerate(raw_details, start=1):
            if not isinstance(item, dict):
                continue
            detail_key = str(item.get("segment_key") or item.get("key") or "").strip().lower()
            if detail_key in aliases or (not detail_key and detail_index == idx):
                matched.append(item)
        # Em Skip, horário pertence apenas ao trecho efetivamente utilizado.
        if status == "not_flown":
            matched = []
        schedules = [text for text in (_detail_schedule_text(item) for item in matched) if text]
        fallback_date = _clean_date_value(segment.get("date"))
        if not fallback_date:
            fallback_date = _clean_date_value(departure_date if idx == 1 else return_date)

        # No Skip, a data informada especificamente na opção deve aparecer
        # NA LINHA DO TRECHO VOADO do histórico. Ela tem prioridade sobre
        # a data base da cotação. O trecho não voado mantém sua própria
        # data, quando houver, mas não recebe horários.
        if skip_mode and status == "flown" and _clean_date_value(skip_date):
            fallback_date = _clean_date_value(skip_date)

        display_date = _display_full_date(fallback_date)
        if not schedules and display_date and status != "not_flown":
            schedules = [display_date]
        # Voo exibido no bloco visual: a alternativa destacada (ou a primeira).
        flight = next((item for item in matched if item.get("preferred")), matched[0] if matched else None)
        flight_view = _flight_view(flight, origin, destination, display_date)
        rows.append({
            "flight": flight_view,
            "alternatives": len(matched),
            "segment": idx,
            "key": key,
            "origin": origin,
            "destination": destination,
            "route": f"{origin} → {destination}",
            "status": status,
            "status_label": "VOADO" if status == "flown" else ("NÃO VOADO" if status == "not_flown" else "TRECHO"),
            "display_date": display_date,
            "show_date_chip": bool(display_date) and not any(display_date in str(item) for item in schedules),
            "schedules": schedules,
        })
    if not rows and raw_details:
        for idx, item in enumerate(raw_details[:12], start=1):
            if not isinstance(item, dict):
                continue
            rows.append({
                "flight": _flight_view(item, _clean_code(item.get("origin")) or "?", _clean_code(item.get("destination")) or "?", _display_full_date(item.get("departure_date") or item.get("date"))),
                "alternatives": 1,
                "segment": idx,
                "key": str(item.get("segment_key") or f"segment_{idx}"),
                "origin": _clean_code(item.get("origin")) or "?",
                "destination": _clean_code(item.get("destination")) or "?",
                "route": f"{_clean_code(item.get('origin')) or '?'} → {_clean_code(item.get('destination')) or '?'}",
                "status": "neutral",
                "status_label": "TRECHO",
                "display_date": _display_full_date(item.get("departure_date") or item.get("date")),
                "show_date_chip": False,
                "schedules": [text for text in [_detail_schedule_text(item)] if text],
            })
    return rows


# Franquia padrão de bagagem despachada por família tarifária (por passageiro,
# por trecho). Usada quando a opção foi salva com "A confirmar".
FARE_INCLUDED_BAGS = {
    "light": 0, "sem bagagem": 0, "com bagagem": 1,
    "turbinada": 1, "classic": 1, "flex": 1,
    "standard": 1, "full": 1, "premium business full": 2,
    "azul": 0, "mais azul": 1, "azul super": 2, "business": 3,
}


def _included_bags_for_fare(saved: Any, fare_brand: str | None) -> str:
    value = str(saved if saved is not None else "").strip()
    if value:
        return value
    suggestion = FARE_INCLUDED_BAGS.get(str(fare_brand or "").strip().lower())
    return "" if suggestion is None else str(suggestion)


def _default_fare_for_airline(airline_name: str | None) -> str:
    name = (airline_name or "").lower()
    if "latam" in name:
        return "Standard"
    if "smiles" in name or "gol" in name:
        return "Light"
    if "azul" in name or "tudoazul" in name or "tudo azul" in name:
        return "Azul"
    return "Com bagagem"


def _calculation_method_label(quote: WebQuote | None) -> str:
    if quote is None:
        return "Cálculo"
    airline = (quote.airline.name if quote.airline else "") or ""
    calc = (quote.calculation_type.name if quote.calculation_type else "") or "Cálculo"
    airline_lower = airline.lower()
    calc_lower = calc.lower()
    # Só troca pelo nome do programa quando o cálculo é de milhas/pontos.
    # Deságio, valor do site etc. mostram o próprio tipo de cálculo.
    if not any(word in calc_lower for word in ("milha", "ponto", "smiles", "pass", "aadvantage", "tudoazul", "voeazul")):
        return calc
    if "azul" in airline_lower:
        if "dinheiro" in calc_lower:
            return "Azul Pontos + Dinheiro"
        return "Azul Pontos"
    if "latam" in airline_lower:
        return "LATAM Pass"
    if "smiles" in airline_lower or "gol" in airline_lower:
        return "Smiles"
    return calc


def _scope_bucket_key(label: str | None) -> str:
    text = (label or "").strip().lower()
    if "skip" in text and ("inv" in text or "invers" in text):
        return "skip_inverse"
    if "skip" in text:
        return "skip_normal"
    if text in {"só ida", "so ida", "somente ida", "ida"}:
        return "outbound"
    if text in {"só volta", "so volta", "somente volta", "volta"}:
        return "return"
    if "trecho" in text or "multi" in text:
        return "multi_city"
    if "ida" in text and "volta" in text:
        return "round_trip"
    return "other"


def _scope_bucket_label(key: str) -> str:
    return {
        "outbound": "✈ SÓ IDA • MELHORES PREÇOS",
        "return": "↩ SÓ VOLTA • MELHORES PREÇOS",
        "round_trip": "⇄ IDA E VOLTA • MELHORES PREÇOS",
        "multi_city": "🧭 MULTITRECHO • MELHORES PREÇOS",
        "skip_normal": "⚡ SKIP • OPORTUNIDADES",
        "skip_inverse": "⚡ SKIP INVERSO • OPORTUNIDADES",
    }.get(key, "⭐ OUTRAS OPÇÕES")


def _quote_total_sort_key(quote: WebQuote) -> tuple[float, int]:
    """Ordena opções do menor valor para o maior sem quebrar dados antigos."""
    try:
        total = float(getattr(quote, "total", 0) or 0)
    except (TypeError, ValueError):
        total = float("inf")
    try:
        quote_id = int(getattr(quote, "id", 0) or 0)
    except (TypeError, ValueError):
        quote_id = 0
    return total, quote_id


def _group_options_by_scope(options: list[WebQuote]) -> list[dict[str, Any]]:
    """Agrupa por tipo, mas ordena os blocos pelo menor preço real.

    Assim, independentemente de ser Só ida, Só volta, Ida e volta ou Skip,
    o bloco que contém a opção mais barata aparece primeiro.
    """
    keys = ["outbound", "return", "round_trip", "multi_city", "skip_normal", "skip_inverse", "other"]
    grouped: dict[str, list[WebQuote]] = {key: [] for key in keys}
    for quote in options:
        try:
            bucket = _scope_bucket_key(getattr(quote, "scope_label", ""))
        except Exception:
            bucket = "other"
        grouped[bucket if bucket in grouped else "other"].append(quote)

    result: list[dict[str, Any]] = []
    for key in keys:
        items = grouped.get(key) or []
        if not items:
            continue
        items = sorted(items, key=_quote_total_sort_key)
        min_total = _quote_total_sort_key(items[0])[0]
        result.append({
            "key": key,
            "label": _scope_bucket_label(key),
            "items": items,
            "min_total": min_total,
            "is_cheapest_scope": False,
        })

    if not result and options:
        items = sorted(list(options), key=_quote_total_sort_key)
        result.append({"key": "other", "label": _scope_bucket_label("other"), "items": items,
                       "min_total": _quote_total_sort_key(items[0])[0], "is_cheapest_scope": True})
        return result

    result.sort(key=lambda block: (block.get("min_total", float("inf")), keys.index(block["key"]) if block["key"] in keys else 99))
    if result:
        result[0]["is_cheapest_scope"] = True
    return result


def _group_options_by_variant(options: list[WebQuote], group: QuoteGroup | None = None) -> list[dict[str, Any]]:
    """Separa claramente a cotação principal e cada subcotação.

    Todas as subcotações cadastradas são mantidas no histórico, inclusive quando
    ainda não possuem cálculo. Dentro de cada subcotação, as opções continuam
    agrupadas pelo tipo de trecho e ordenadas do menor valor para o maior.
    """
    cards = _group_variant_cards(group) if group is not None else []
    card_map = {str(item.get("key") or "primary"): item for item in cards}
    order = [str(item.get("key") or "primary") for item in cards]
    labels = {str(item.get("key") or "primary"): str(item.get("name") or "Subcotação") for item in cards}

    if "primary" not in order:
        order.insert(0, "primary")
        labels.setdefault("primary", "Cotação principal")

    grouped: dict[str, list[WebQuote]] = {}
    for quote in options:
        key = str(getattr(quote, "variant_key", "primary") or "primary")
        grouped.setdefault(key, []).append(quote)
        if key not in order:
            order.append(key)
        labels.setdefault(key, str(getattr(quote, "variant_name", "Subcotação") or "Subcotação"))

    result: list[dict[str, Any]] = []
    subquote_number = 0

    for position, key in enumerate(order, start=1):
        items = grouped.get(key) or []
        card = card_map.get(key) or {}

        # Chaves encontradas somente em opções antigas também continuam visíveis.
        if not card and not items:
            continue

        is_primary = key == "primary"
        if not is_primary:
            subquote_number += 1

        first_quote = items[0] if items else None
        travel_type = str(card.get("travel_type") or "one_way")
        travel_type_label = {
            "one_way": "Somente ida",
            "round_trip": "Ida e volta",
            "multi_city": "Multitrecho",
        }.get(travel_type, "Viagem")

        result.append({
            "key": key,
            "label": labels.get(key, "Subcotação"),
            "is_primary": is_primary,
            "position": position,
            "subquote_number": subquote_number if not is_primary else 0,
            "origin": str(card.get("origin") or getattr(first_quote, "origin", "") or ""),
            "destination": str(card.get("destination") or getattr(first_quote, "destination", "") or ""),
            "travel_type": travel_type,
            "travel_type_label": travel_type_label,
            "departure_date": card.get("departure_date") or "",
            "return_date": card.get("return_date") or "",
            "flexibility_days": max(0, int(card.get("flexibility_days") or 0)),
            "passengers": int(card.get("passengers") or (getattr(first_quote, "passengers", 1) if first_quote else 1) or 1),
            "babies": int(card.get("babies") if card.get("babies") is not None else (getattr(first_quote, "babies", 0) if first_quote else 0) or 0),
            "items": items,
            "scope_groups": _group_options_by_scope(items),
        })

    if not result and options:
        result.append({
            "key": "primary",
            "label": "Cotação principal",
            "is_primary": True,
            "position": 1,
            "subquote_number": 0,
            "origin": str(getattr(options[0], "origin", "") or ""),
            "destination": str(getattr(options[0], "destination", "") or ""),
            "travel_type": "one_way",
            "travel_type_label": "Viagem",
            "departure_date": "",
            "return_date": "",
            "flexibility_days": 0,
            "passengers": int(getattr(options[0], "passengers", 1) or 1),
            "babies": int(getattr(options[0], "babies", 0) or 0),
            "items": list(options),
            "scope_groups": _group_options_by_scope(list(options)),
        })

    return result


def _is_priority_national_airline(airline_name: str | None) -> bool:
    token = _normalized_token(airline_name)
    if "azul_pelo_mundo" in token or token == "azulpelomundo":
        return False
    return (
        token == "azul" or token.startswith("azul_linhas")
        or token == "gol" or token.startswith("gol_") or "smiles_gol" in token
        or token == "latam" or token.startswith("latam_")
    )


def _airline_sort_key(airline: Airline) -> tuple[int, str]:
    """Azul, GOL e LATAM ficam fixadas no topo; Azul Pelo Mundo logo depois."""
    token = _normalized_token(getattr(airline, "name", ""))
    if token == "azul" or (token.startswith("azul_linhas") and "mundo" not in token):
        return (0, token)
    if token == "gol" or token.startswith("gol_") or "smiles_gol" in token:
        return (1, token)
    if token == "latam" or token.startswith("latam_"):
        return (2, token)
    if "azul_pelo_mundo" in token or token == "azulpelomundo":
        return (3, token)
    return (10, token)


def _configured_partner_names(airline: Airline | None) -> list[str]:
    if airline is None:
        return []
    try:
        raw = json.loads(str(getattr(airline, "partner_airlines_json", "[]") or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        name = " ".join(str(item or "").split()).strip()[:180]
        key = _normalized_token(name)
        if name and key and key not in seen:
            seen.add(key)
            result.append(name)
    return result[:100]


def _partner_airline_choices(airlines: list[Airline], selected_airline: Airline | None = None) -> list[str]:
    """Todas as companhias visíveis podem ser parceiras, sem limitar por mercado.

    As parceiras configuradas no cadastro da companhia aparecem primeiro. Nomes
    manuais salvos no perfil também são mantidos, mesmo que ainda não tenham um
    cadastro próprio no sistema.
    """
    configured = _configured_partner_names(selected_airline)
    configured_tokens = {_normalized_token(name) for name in configured}
    available = [
        str(item.name or "").strip()
        for item in airlines
        if item.active
        and str(getattr(item, "catalog_category", "airlines") or "airlines") == "airlines"
        and (selected_airline is None or item.id != selected_airline.id)
        and str(item.name or "").strip()
    ]
    all_names = configured + sorted(
        [name for name in available if _normalized_token(name) not in configured_tokens],
        key=_normalized_token,
    )
    result: list[str] = []
    seen: set[str] = set()
    for name in all_names:
        token = _normalized_token(name)
        if token and token not in seen:
            seen.add(token)
            result.append(name)
    return result



def _partner_airline_options(airlines: list[Airline], selected_airline: Airline | None = None) -> list[dict[str, Any]]:
    """Opções prontas para a interface de parceria.

    Importante: esta função devolve APENAS dicionários com strings/inteiros.
    Nenhum objeto SQLAlchemy ``Airline`` é enviado para o JavaScript/template,
    evitando textos como ``<app.models.Airline object at 0x...>``.
    """
    configured = _configured_partner_names(selected_airline)
    by_token: dict[str, dict[str, Any]] = {}

    for airline in airlines:
        if not getattr(airline, "active", True):
            continue
        if str(getattr(airline, "catalog_category", "airlines") or "airlines") != "airlines":
            continue
        if selected_airline is not None and int(getattr(airline, "id", 0) or 0) == int(getattr(selected_airline, "id", 0) or 0):
            continue

        name = " ".join(str(getattr(airline, "name", "") or "").split()).strip()[:180]
        if not name:
            continue

        token = _normalized_token(name)
        if not token:
            continue

        scope = str(getattr(airline, "market_scope", "") or "").strip().lower()
        if scope not in {"national", "international", "both"}:
            scope = str(_airline_operation_profile(airline).get("market_scope") or "both")

        by_token[token] = {
            "id": int(getattr(airline, "id", 0) or 0),
            "name": name,
            "logo_path": str(getattr(airline, "logo_path", "") or ""),
            "color": str(getattr(airline, "color", "") or ""),
            "market_scope": scope,
            "market_label": {
                "national": "Nacional",
                "international": "Internacional",
                "both": "Nacional + internacional",
            }.get(scope, "Nacional + internacional"),
            "catalog_category": str(getattr(airline, "catalog_category", "airlines") or "airlines"),
            "builtin": bool(getattr(airline, "builtin", False)),
            "configured": token in {_normalized_token(item) for item in configured},
        }

    # Parceiras digitadas no cadastro que ainda não possuem companhia criada
    # continuam disponíveis como opção manual.
    for configured_name in configured:
        token = _normalized_token(configured_name)
        if not token or token in by_token:
            if token in by_token:
                by_token[token]["configured"] = True
            continue
        by_token[token] = {
            "id": 0,
            "name": configured_name,
            "logo_path": "",
            "color": "",
            "market_scope": "both",
            "market_label": "Operadora cadastrada",
            "builtin": False,
            "configured": True,
        }

    # Catálogo de companhias (ex.: EuroAtlantic): também podem ser "operado por",
    # mesmo sem estarem cadastradas na empresa.
    from ..services.travel_data import AIRLINE_OPTIONS
    selected_token = _normalized_token(getattr(selected_airline, "name", "") or "") if selected_airline is not None else ""
    for option in AIRLINE_OPTIONS:
        name = str(option.get("name") or "").strip()
        token = _normalized_token(name)
        if not token or token in by_token or token == selected_token:
            continue
        by_token[token] = {
            "id": 0,
            "name": name,
            "logo_path": "",
            "color": "",
            "market_scope": "both",
            "market_label": "Catálogo",
            "builtin": False,
            "configured": False,
        }

    rows = list(by_token.values())
    rows.sort(key=lambda item: (
        0 if item.get("configured") else 1,
        _normalized_token(item.get("name")),
    ))
    return rows


def _team_users(db: Session, user: WebUser) -> list[WebUser]:
    if user.company_id:
        return list(db.scalars(
            select(WebUser)
            .where(WebUser.company_id == user.company_id, WebUser.active.is_(True))
            .order_by(WebUser.name)
        ).all())
    return [user]


def _airline_operation_profile(airline_or_name: Airline | str | None) -> dict[str, Any]:
    airline = airline_or_name if isinstance(airline_or_name, Airline) else None
    airline_name = airline.name if airline is not None else airline_or_name
    token = _normalized_token(airline_name)

    stored_scope = str(getattr(airline, "market_scope", "") or "").strip().lower() if airline is not None else ""
    if stored_scope not in {"national", "international", "both"}:
        # Compatibilidade com bancos antigos que ainda não tinham o campo.
        is_azul_world = "azul_pelo_mundo" in token or token == "azulpelomundo" or ("azul" in token and "mundo" in token)
        is_azul_domestic = not is_azul_world and (token == "azul" or token.startswith("azul_linhas"))
        if is_azul_world:
            stored_scope = "international"
        elif is_azul_domestic:
            stored_scope = "national"
        elif token == "voepass" or token.startswith("voepass_"):
            stored_scope = "national"
        else:
            stored_scope = "both"

    selectable_market = stored_scope == "both"
    fixed_market = stored_scope if stored_scope in {"national", "international"} else ""

    return {
        "token": token,
        "market_scope": stored_scope,
        "selectable_market": selectable_market,
        "fixed_market": fixed_market,
        # Parceria é sempre opcional e pode ser usada tanto em operação
        # nacional quanto internacional.
        "partner_allowed": True,
        "configured_partners": _configured_partner_names(airline),
    }

def _selected_airline_and_type(db: Session, user, airline_id: int | None, type_id: int | None):
    airlines = list(db.scalars(
        _visible_airlines_query(user)
        .options(selectinload(Airline.calculation_types).selectinload(CalculationType.fields))
        .order_by(Airline.builtin.desc(), Airline.name)
    ).all())
    airlines.sort(key=_airline_sort_key)
    selected_airline = next((item for item in airlines if item.id == airline_id), None)
    if selected_airline is None and airlines:
        selected_airline = airlines[0]

    selected_type = None
    if selected_airline:
        selected_type = next((item for item in selected_airline.calculation_types if item.id == type_id and item.active), None)
        if selected_type is None:
            selected_type = next((item for item in selected_airline.calculation_types if item.is_default and item.active), None)
        if selected_type is None:
            selected_type = next((item for item in selected_airline.calculation_types if item.active), None)
    return airlines, selected_airline, selected_type


def _load_options(db: Session, user, group_id: int) -> list[WebQuote]:
    access_filter = WebQuote.company_id == user.company_id if user.company_id else WebQuote.user_id == user.id
    links = db.scalars(
        select(QuoteOptionIndex)
        .where(QuoteOptionIndex.group_id == group_id)
        .order_by(QuoteOptionIndex.position, QuoteOptionIndex.created_at)
    ).all()
    if not links:
        return []
    ids = [link.quote_id for link in links]
    quotes = db.scalars(
        select(WebQuote)
        .where(WebQuote.id.in_(ids), access_filter)
        .options(
            selectinload(WebQuote.airline),
            selectinload(WebQuote.calculation_type),
            selectinload(WebQuote.trip),
            selectinload(WebQuote.commercial),
            selectinload(WebQuote.user),
        )
    ).all()
    group = db.scalar(
        select(QuoteGroup)
        .where(QuoteGroup.id == group_id)
        .options(selectinload(QuoteGroup.trip))
    )
    by_id = {item.id: item for item in quotes}
    partner_airlines = list(db.scalars(_visible_airlines_query(user).where(Airline.active.is_(True))).all())
    partner_logo_map = {
        _normalized_token(item.name): str(item.logo_path or logo_from_name(item.name) or "")
        for item in partner_airlines
        if item.name
    }
    decorated: list[WebQuote] = []
    for item_id in ids:
        quote = by_id.get(item_id)
        if quote is None:
            continue
        decorated.append(_decorate_quote_scope(quote, group, partner_logo_map))
    return decorated

def _load_group_activities(db: Session, group_id: int) -> list[QuoteActivity]:
    """Carrega a linha do tempo sem impedir a abertura do histórico."""
    global _ACTIVITY_TABLE_AVAILABLE
    if _ACTIVITY_TABLE_AVAILABLE is None:
        try:
            _ACTIVITY_TABLE_AVAILABLE = inspect(db.get_bind()).has_table("web_quote_activities")
        except Exception:
            _ACTIVITY_TABLE_AVAILABLE = False
    if not _ACTIVITY_TABLE_AVAILABLE:
        return []
    try:
        return list(db.scalars(
            select(QuoteActivity)
            .where(QuoteActivity.group_id == group_id)
            .options(selectinload(QuoteActivity.actor))
            .order_by(desc(QuoteActivity.created_at))
            .limit(6)
        ).all())
    except Exception as exc:
        logger.warning("Linha do tempo indisponível para o grupo %s: %s", group_id, exc)
        _ACTIVITY_TABLE_AVAILABLE = False
        try:
            db.rollback()
        except Exception:
            pass
        return []


def _group_card(db: Session, user, group: QuoteGroup) -> dict[str, Any]:
    options = sorted(_load_options(db, user, group.id), key=_quote_total_sort_key)
    activities = _load_group_activities(db, group.id)
    try:
        option_groups = _group_options_by_scope(options)
        option_variant_groups = _group_options_by_variant(options, group)
    except Exception as exc:
        logger.exception("Falha ao organizar opções do grupo %s: %s", group.id, exc)
        option_groups = _group_options_by_scope(options)
        option_variant_groups = [{
            "key": "primary",
            "label": "Cotação principal",
            "is_primary": True,
            "items": options,
            "scope_groups": option_groups,
        }] if options else []
    return {
        "group": group,
        "base": _base_from_group(group),
        "options": options,
        "option_groups": option_groups,
        "option_variant_groups": option_variant_groups,
        "variants": _group_variant_cards(group),
        "activities": activities,
        "load_error": False,
    }



def _history_group_cards_batch(
    db: Session,
    user,
    groups: list[QuoteGroup],
) -> dict[int, dict[str, Any]]:
    """Carrega uma página inteira do Histórico com poucas consultas.

    Antes, cada grupo chamava ``_load_options`` separadamente — e a versão
    segura chegava a chamar duas vezes — gerando dezenas de consultas para uma
    única página. Aqui vínculos, opções, companhias parceiras e atividades são
    carregados em lote.
    """
    group_ids = [int(group.id) for group in groups if getattr(group, "id", None)]
    if not group_ids:
        return {}

    access_filter = WebQuote.company_id == user.company_id if user.company_id else WebQuote.user_id == user.id

    links = list(
        db.scalars(
            select(QuoteOptionIndex)
            .where(QuoteOptionIndex.group_id.in_(group_ids))
            .order_by(QuoteOptionIndex.group_id, QuoteOptionIndex.position, QuoteOptionIndex.created_at)
        ).all()
    )
    links_by_group: dict[int, list[QuoteOptionIndex]] = {gid: [] for gid in group_ids}
    quote_ids: list[int] = []
    for link in links:
        links_by_group.setdefault(int(link.group_id), []).append(link)
        quote_ids.append(int(link.quote_id))

    quotes_by_id: dict[int, WebQuote] = {}
    if quote_ids:
        rows = list(
            db.scalars(
                select(WebQuote)
                .where(WebQuote.id.in_(quote_ids), access_filter)
                .options(
                    selectinload(WebQuote.airline),
                    selectinload(WebQuote.calculation_type),
                    selectinload(WebQuote.trip),
                    selectinload(WebQuote.commercial),
                    selectinload(WebQuote.user),
                )
            ).all()
        )
        quotes_by_id = {int(item.id): item for item in rows}

    partner_airlines = list(
        db.scalars(_visible_airlines_query(user).where(Airline.active.is_(True))).all()
    )
    partner_logo_map = {
        _normalized_token(item.name): str(item.logo_path or logo_from_name(item.name) or "")
        for item in partner_airlines
        if item.name
    }

    activities_by_group: dict[int, list[QuoteActivity]] = {gid: [] for gid in group_ids}
    global _ACTIVITY_TABLE_AVAILABLE
    if _ACTIVITY_TABLE_AVAILABLE is None:
        try:
            _ACTIVITY_TABLE_AVAILABLE = inspect(db.get_bind()).has_table("web_quote_activities")
        except Exception:
            _ACTIVITY_TABLE_AVAILABLE = False
    if _ACTIVITY_TABLE_AVAILABLE:
        try:
            activity_rows = list(
                db.scalars(
                    select(QuoteActivity)
                    .where(QuoteActivity.group_id.in_(group_ids))
                    .options(selectinload(QuoteActivity.actor))
                    .order_by(desc(QuoteActivity.created_at))
                    .limit(max(120, len(group_ids) * 12))
                ).all()
            )
            for activity in activity_rows:
                bucket = activities_by_group.setdefault(int(activity.group_id), [])
                if len(bucket) < 6:
                    bucket.append(activity)
        except Exception as exc:
            logger.warning("Linha do tempo em lote indisponível: %s", exc)
            _ACTIVITY_TABLE_AVAILABLE = False
            try:
                db.rollback()
            except Exception:
                pass

    cards: dict[int, dict[str, Any]] = {}
    for group in groups:
        gid = int(group.id)
        try:
            options: list[WebQuote] = []
            for link in links_by_group.get(gid, []):
                quote = quotes_by_id.get(int(link.quote_id))
                if quote is None:
                    continue
                options.append(_decorate_quote_scope(quote, group, partner_logo_map))
            options.sort(key=_quote_total_sort_key)

            option_groups = _group_options_by_scope(options)
            try:
                option_variant_groups = _group_options_by_variant(options, group)
            except Exception as exc:
                logger.warning("Falha ao separar variantes do grupo %s: %s", gid, exc)
                option_variant_groups = [{
                    "key": "primary",
                    "label": "Cotação principal",
                    "is_primary": True,
                    "items": options,
                    "scope_groups": option_groups,
                }] if options else []

            cards[gid] = {
                "group": group,
                "base": _base_from_group(group),
                "options": options,
                "option_groups": option_groups,
                "option_variant_groups": option_variant_groups,
                "variants": _group_variant_cards(group),
                "activities": activities_by_group.get(gid, []),
                "load_error": False,
            }
        except Exception as exc:
            logger.exception("Falha ao montar grupo %s em lote: %s", gid, exc)
            cards[gid] = _safe_history_group_card(db, user, group)
            cards[gid]["load_error"] = True

    return cards


def _safe_history_group_card(db: Session, user, group: QuoteGroup) -> dict[str, Any]:
    """Impede que uma cotação problemática tire o histórico inteiro do ar."""
    options: list[WebQuote] = []
    try:
        return _group_card(db, user, group)
    except Exception as exc:
        try:
            options = sorted(_load_options(db, user, group.id), key=_quote_total_sort_key)
        except Exception:
            options = []
        logger.exception("Falha ao carregar o grupo %s no histórico: %s", getattr(group, "id", "?"), exc)
        try:
            base = _base_from_group(group)
        except Exception:
            base = _blank_base()
            base.update({
                "quote_name": getattr(group, "quote_name", "Cotação"),
                "origin": getattr(group, "origin", "") or "",
                "destination": getattr(group, "destination", "") or "",
                "passengers": int(getattr(group, "passengers", 1) or 1),
            })
        option_groups = _group_options_by_scope(options) if options else []
        option_variant_groups = [{
            "key": "primary", "label": "Cotação principal", "is_primary": True,
            "items": options, "scope_groups": option_groups,
        }] if options else []
        return {
            "group": group, "base": base, "options": options,
            "option_groups": option_groups, "option_variant_groups": option_variant_groups,
            "variants": _group_variant_cards(group),
            "activities": _load_group_activities(db, group.id),
            "load_error": True,
        }



def _saved_extra_fees(meta: dict) -> list[dict[str, str]]:
    """Taxas adicionais salvas (nome + valor). Cotações antigas tinham uma só."""
    fees = meta.get("extra_fees")
    if isinstance(fees, list) and fees:
        return [{"name": str(f.get("name") or ""), "value": "" if f.get("value") is None else str(f.get("value"))} for f in fees if isinstance(f, dict)]
    value = str(meta.get("extra_value") or "").strip()
    name = str(meta.get("extra_name") or "").strip()
    try:
        positive = float(value.replace(",", ".")) > 0 if value else False
    except ValueError:
        positive = False
    return [{"name": name, "value": value}] if (name or positive) else []

@router.get("/new")
def new_calculation(request: Request, db: Session = Depends(get_db)):
    """Abre a calculadora com uma tentativa automática de recuperação.

    Bancos preservados de versões antigas podem estar alguns segundos atrás da
    estrutura atual, especialmente quando o OneDrive ainda está sincronizando.
    A primeira falha aciona a migração compatível e repete a abertura uma vez.
    """
    def int_query(name: str) -> int | None:
        value = request.query_params.get(name)
        if value in (None, ""):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    params = {
        "group_id": int_query("group_id"),
        "airline_id": int_query("airline_id"),
        "type_id": int_query("type_id"),
        "request_id": int_query("request_id"),
        "person_id": int_query("person_id"),
        "edit_id": int_query("edit_id"),
        "clone_id": int_query("clone_id"),
        "edit_base": int_query("edit_base"),
        "calc": int_query("calc"),
        "clean": int_query("clean"),
        "variant_key": request.query_params.get("variant_key"),
        "db": db,
    }
    from ..services.seed import ensure_catalog_airlines
    ensure_catalog_airlines(db)
    try:
        return _new_calculation_impl(request, **params)
    except Exception as first_exc:
        logger.exception("Falha inicial ao abrir a calculadora; tentando reparar o esquema: %s", first_exc)
        try:
            db.rollback()
        except Exception:
            pass
        try:
            ensure_runtime_schema(engine)
            db.expire_all()
            return _new_calculation_impl(request, **params)
        except Exception as second_exc:
            try:
                db.rollback()
            except Exception:
                pass
            reference = datetime.utcnow().strftime("CALC-%Y%m%d-%H%M%S-%f")
            logger.exception("Falha definitiva %s ao abrir a calculadora: %s", reference, second_exc)
            user = current_user(request, db)
            if user is None:
                return RedirectResponse("/login", status_code=303)
            target_group = params.get("group_id") or request.session.get("active_quote_group_id")
            back_url = f"/calculations/group/{target_group}" if target_group else "/calculations/history"
            return templates.TemplateResponse(
                request,
                "calculations/recovery.html",
                context(request, user=user, reference=reference, back_url=back_url),
                status_code=200,
            )


def _new_calculation_impl(
    request: Request,
    group_id: int | None = None,
    airline_id: int | None = None,
    type_id: int | None = None,
    request_id: int | None = None,
    person_id: int | None = None,
    edit_id: int | None = None,
    clone_id: int | None = None,
    edit_base: int | None = None,
    calc: int | None = None,
    clean: int | None = None,
    variant_key: str | None = None,
    db: Session | None = None,
):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    base = _blank_base()
    group = None
    options: list[WebQuote] = []
    edit_option: WebQuote | None = None
    field_values: dict[str, Any] = {}
    option_id = None
    option_bags = 0

    if clean:
        request.session.pop("active_quote_group_id", None)
        return templates.TemplateResponse(request, "calculations/new.html", context(request, user=user, base=base, group=None, options=[], airlines=[], selected_airline=None, selected_type=None, field_values={}, calculation_fields=[], option_id=None, option_bags=0, option_flight_details=[], route_scopes=[], skip_scopes=[], edit_base=True, airport_map=BR_AIRPORTS))

    if group_id is None and not (edit_id or clone_id):
        session_group_id = request.session.get("active_quote_group_id")
        if session_group_id:
            try:
                group_id = int(session_group_id)
            except (TypeError, ValueError):
                group_id = None

    # V5.5.8: fallback de segurança. Se o navegador voltou para a tela de
    # cálculo sem group_id na URL, usa a última cotação principal do usuário
    # apenas quando a página está explicitamente em modo de cálculo.
    if group_id is None and (calc or str(request.query_params.get("calc") or "") in {"1", "true", "sim", "yes"}):
        access_group = QuoteGroup.company_id == user.company_id if user.company_id else QuoteGroup.user_id == user.id
        latest_group = db.scalar(select(QuoteGroup).where(access_group).order_by(desc(QuoteGroup.updated_at), desc(QuoteGroup.id)))
        if latest_group is not None:
            group_id = latest_group.id

    if group_id:
        group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip), selectinload(QuoteGroup.user).selectinload(WebUser.profile), selectinload(QuoteGroup.assigned_user).selectinload(WebUser.profile)))
        if _group_allowed(user, group):
            request.session["active_quote_group_id"] = group.id
            base = _base_from_group(group, variant_key)
            options = _load_options(db, user, group.id)
            if str(variant_key or "primary") in {"", "primary"} and _recover_group_route_from_options(db, user, group, options):
                db.commit()
                base = _base_from_group(group, variant_key)
        else:
            group = None
            request.session.pop("active_quote_group_id", None)

    # V5.5.10: quando a URL traz uma cotação principal existente, o padrão
    # agora é abrir diretamente a tela antiga de cálculo. A tela de editar
    # dados da base só aparece quando o usuário pede explicitamente
    # edit_base=1. Isso corrige Alterar/Duplicar ficando presos na tela de
    # base mesmo depois de a cotação já existir.
    session_force_calc_group = request.session.pop("force_calc_group_id", None)

    if request_id and group is None:
        item = db.get(QuoteRequest, request_id)
        if _request_allowed(user, item):
            base.update(
                {
                    "quote_name": f"Cotação para {item.client_name}",
                    "origin": item.origin,
                    "destination": item.destination,
                    "passengers": max(1, item.adults + item.children),
                    "babies": item.babies,
                    "bags": item.bags,
                    "travel_type": item.travel_type,
                    "departure_date": item.departure_date or "",
                    "return_date": item.return_date or "",
                    "segments": _safe_json(item.segments_json, []),
                    "client_name": item.client_name,
                    "client_email": item.email or "",
                    "client_phone": _optional_client_text(item.phone),
                    "notes": item.notes or "",
                    "source_request_id": item.id,
                    "mode": "request_base",
                }
            )

    if person_id and group is None:
        person = db.get(Person, person_id)
        if _person_allowed(user, person):
            base.update(
                {
                    "quote_name": f"Cotação para {person.name}",
                    "client_person_id": person.id,
                    "client_name": person.name,
                    "client_email": person.email or "",
                    "client_phone": person.phone or person.mobile or "",
                    "mode": "person_base",
                }
            )

    source_quote_id = edit_id or clone_id
    if source_quote_id and group is None:
        source_quote = db.scalar(
            select(WebQuote)
            .where(WebQuote.id == source_quote_id)
            .options(selectinload(WebQuote.trip), selectinload(WebQuote.airline), selectinload(WebQuote.calculation_type))
        )
        if _quote_allowed(user, source_quote):
            # V5.5.10: duplicar cotação antiga também deve se comportar
            # como uma nova criação já salva: cria a cotação principal
            # imediatamente e manda para a tela de cálculo, em vez de ficar
            # parado na tela de base.
            if clone_id:
                cloned_base = _base_from_quote(source_quote)
                new_group = QuoteGroup(
                    user_id=user.id,
                    company_id=user.company_id,
                    quote_name=f"Cópia de {cloned_base['quote_name']}",
                    origin=cloned_base.get("origin") or None,
                    destination=cloned_base.get("destination") or None,
                    passengers=max(1, int(cloned_base.get("passengers") or 1)),
                    babies=max(0, int(cloned_base.get("babies") or 0)),
                    bags=0,
                    source_request_id=cloned_base.get("source_request_id"),
                    assigned_user_id=user.id,
                )
                db.add(new_group)
                db.flush()
                db.add(
                    QuoteGroupTripDetail(
                        group_id=new_group.id,
                        travel_type=cloned_base.get("travel_type") or "round_trip",
                        departure_date=cloned_base.get("departure_date") or None,
                        return_date=cloned_base.get("return_date") or None,
                        segments_json=json.dumps(cloned_base.get("segments") or [], ensure_ascii=False),
                        client_person_id=cloned_base.get("client_person_id") or None,
                        client_name=cloned_base.get("client_name") or None,
                        client_email=cloned_base.get("client_email") or None,
                        client_phone=cloned_base.get("client_phone") or None,
                        notes=cloned_base.get("notes") or None,
                    )
                )
                db.commit()
                request.session["active_quote_group_id"] = new_group.id
                request.session["force_calc_group_id"] = new_group.id
                redirect_url = f"/calculations/new?group_id={new_group.id}&calc=1&mode=calc"
                if source_quote.airline_id:
                    redirect_url += f"&airline_id={source_quote.airline_id}"
                if source_quote.calculation_type_id:
                    redirect_url += f"&type_id={source_quote.calculation_type_id}"
                flash(request, "Cotação duplicada. A base já está salva; escolha a companhia e calcule as opções.", "success")
                return RedirectResponse(redirect_url, status_code=303)

            base = _base_from_quote(source_quote)
            airline_id = airline_id or source_quote.airline_id
            type_id = type_id or source_quote.calculation_type_id
            field_values = _safe_json(source_quote.input_json, {})
            if edit_id:
                owning_link = db.get(QuoteOptionIndex, source_quote.id)
                owning_group = (
                    db.scalar(
                        select(QuoteGroup)
                        .where(QuoteGroup.id == owning_link.group_id)
                        .options(selectinload(QuoteGroup.trip))
                    )
                    if owning_link
                    else None
                )
                if owning_group is not None and _group_allowed(user, owning_group):
                    group = owning_group
                    request.session["active_quote_group_id"] = group.id
                    saved_variant = field_values.get("_variant") if isinstance(field_values.get("_variant"), dict) else {}
                    variant_key = str(saved_variant.get("key") or variant_key or "primary")
                    base = _base_from_group(group, variant_key)
                    options = _load_options(db, user, group.id)
                edit_option = source_quote
                option_id = source_quote.id
                option_bags = max(0, int(source_quote.bags or 0))

    if edit_id and group:
        edit_option = db.scalar(select(WebQuote).where(WebQuote.id == edit_id).options(selectinload(WebQuote.trip)))
        if _quote_allowed(user, edit_option):
            option_id = edit_option.id
            option_bags = max(0, int(edit_option.bags or 0))
            airline_id = airline_id or edit_option.airline_id
            type_id = type_id or edit_option.calculation_type_id
            field_values = _safe_json(edit_option.input_json, {})
            saved_variant = field_values.get("_variant") if isinstance(field_values.get("_variant"), dict) else {}
            variant_key = str(saved_variant.get("key") or variant_key or "primary")
            base = _base_from_group(group, variant_key)

    airlines, selected_airline, selected_type = _selected_airline_and_type(db, user, airline_id, type_id)
    calculation_fields = _effective_calculation_fields(db, selected_type)
    if selected_type is not None and calculation_fields and not selected_type.fields:
        db.commit()

    # Valores usados APENAS para exibição ao editar. O JSON original permanece
    # intacto até o usuário salvar novamente.
    field_display_values: dict[str, str] = {}
    field_semantic_types: dict[str, str] = {
        str(_field.key): _field_semantic_type(_field) for _field in calculation_fields
    }
    for _field in calculation_fields:
        _raw_saved = field_values.get(_field.key, _field.default_value or "0")
        field_display_values[_field.key] = _format_saved_calculation_value(_raw_saved, _field)

    # V5.5.10: comportamento final aprovado.
    # - Grupo existente + calc/mode=calc/session force => tela de cálculo.
    # - Grupo existente sem edit_base explícito => tela de cálculo.
    # - edit_base=1 => tela de alteração dos dados da base.
    # - Sem grupo => nova cotação limpa/base.
    query_edit_base = str(request.query_params.get("edit_base") or "").lower()
    query_calc = str(request.query_params.get("calc") or "").lower()
    query_mode = str(request.query_params.get("mode") or "").lower()
    force_edit_base = query_edit_base in {"1", "true", "sim", "yes"}
    force_calc_mode = bool(calc) or query_calc in {"1", "true", "sim", "yes"} or query_mode in {"calc", "calculo", "calcular"}
    try:
        session_force_calc = group is not None and int(session_force_calc_group or 0) == int(group.id)
    except (TypeError, ValueError):
        session_force_calc = False

    if group is None:
        edit_base_mode = True
    elif force_edit_base:
        # A edição explícita da base sempre vence flags antigas de sessão ou
        # parâmetros de cálculo. Isso garante que “Alterar cotação principal”
        # abra realmente o formulário de dados da cotação.
        edit_base_mode = True
    elif force_calc_mode or session_force_calc:
        edit_base_mode = False
    else:
        edit_base_mode = False

    route_scopes = _calculation_scopes(base) if group else []
    saved_scope = field_values.get("_scope", {}) if isinstance(field_values.get("_scope"), dict) else {}
    selected_scope_key = str(saved_scope.get("key") or "")
    if not selected_scope_key:
        # "Calcular novamente" mantém o mesmo trecho (ida e volta, só ida...).
        wanted_scope = str(request.query_params.get("scope") or "")[:80]
        if any(scope.get("key") == wanted_scope for scope in route_scopes):
            selected_scope_key = wanted_scope
    selected_scope = next((scope for scope in route_scopes if scope.get("key") == selected_scope_key), route_scopes[0] if route_scopes else {})
    option_departure_date = str(saved_scope.get("departure_date") or (edit_option.trip.departure_date if edit_option and edit_option.trip else "") or selected_scope.get("departure_date") or "")
    option_return_date = str(saved_scope.get("return_date") or (edit_option.trip.return_date if edit_option and edit_option.trip else "") or selected_scope.get("return_date") or "")

    partnership_meta = field_values.get("_partnership", {}) if isinstance(field_values.get("_partnership"), dict) else {}
    saved_segment_partners = partnership_meta.get("segment_partners") if isinstance(partnership_meta.get("segment_partners"), list) else []
    saved_partner_by_segment: dict[int, str] = {}
    for item in saved_segment_partners:
        if not isinstance(item, dict):
            continue
        try:
            number = int(item.get("segment") or 0)
        except (TypeError, ValueError):
            continue
        name = str(item.get("partner_airline") or item.get("name") or "").strip()
        if number > 0 and name:
            saved_partner_by_segment[number] = name
    max_partner_segments = max([len(scope.get("segments") or []) for scope in route_scopes] or [1])
    partner_segment_rows = []
    for segment_number in range(1, min(max_partner_segments, 12) + 1):
        segment_data = None
        for scope in ([selected_scope] + route_scopes):
            parts = scope.get("segments") if isinstance(scope, dict) and isinstance(scope.get("segments"), list) else []
            if len(parts) >= segment_number and isinstance(parts[segment_number - 1], dict):
                segment_data = parts[segment_number - 1]
                break
        segment_data = segment_data or {}
        route_label = f"{_clean_code(segment_data.get('origin')) or '?'} → {_clean_code(segment_data.get('destination')) or '?'}"
        partner_segment_rows.append({
            "segment": segment_number,
            "route": route_label,
            "partner_airline": saved_partner_by_segment.get(segment_number, partnership_meta.get("partner_airline", "") if segment_number == 1 else ""),
        })

    return templates.TemplateResponse(
        request,
        "calculations/new.html",
        context(
            request,
            user=user,
            base=base,
            group=group,
            options=options,
            airlines=airlines,
            selected_airline=selected_airline,
            selected_type=selected_type,
            field_values=field_values,
            field_display_values=field_display_values,
            field_semantic_types=field_semantic_types,
            calculation_fields=calculation_fields,
            saved_extra_fees=_saved_extra_fees(field_values.get("_meta") if isinstance(field_values.get("_meta"), dict) else {}),
            bag_unit_field=next((f for f in (calculation_fields or []) if getattr(f, "key", None) == "bagagem_unitaria"), None),
            option_id=option_id,
            option_bags=option_bags,
            option_meta=(field_values.get("_meta", {}) if isinstance(field_values.get("_meta"), dict) else {}),
            route_scopes=route_scopes,
            skip_scopes=[scope for scope in route_scopes if str(scope.get("key") or "").startswith(("skip_normal", "skip_inverse"))],
            selected_scope_key=selected_scope_key,
            option_departure_date=option_departure_date,
            option_return_date=option_return_date,
            option_flight_details=(field_values.get("_flight_details", []) if isinstance(field_values.get("_flight_details"), list) else []),
            selected_variant_key=str(base.get("variant_key") or "primary"),
            selected_variant_name=str(base.get("variant_name") or "Cotação principal"),
            group_variants=(base.get("variants") or (_group_variant_cards(group) if group else [])),
            saved_skip_airport=str(saved_scope.get("extra_airport") or ""),
            saved_skip_origin=str(saved_scope.get("editable_origin") or ""),
            saved_skip_destination=str(saved_scope.get("editable_destination") or saved_scope.get("extra_airport") or ""),
            saved_skip_date=str(saved_scope.get("editable_date") or ""),
            saved_skip_value=str((field_values.get("_skip_financial", {}) if isinstance(field_values.get("_skip_financial"), dict) else {}).get("value") or (edit_option.total if edit_option and selected_scope_key.startswith(("skip_normal", "skip_inverse")) else "")),
            saved_skip_commission=str((field_values.get("_skip_financial", {}) if isinstance(field_values.get("_skip_financial"), dict) else {}).get("commission") or ""),
            operation_profile=_airline_operation_profile(selected_airline),
            partnership_meta=partnership_meta,
            partner_segment_rows=partner_segment_rows,
            partner_airline_choices=_partner_airline_choices(airlines, selected_airline),
            partner_airline_options=_partner_airline_options(airlines, selected_airline),
            national_airlines=[item for item in airlines if _is_priority_national_airline(item.name)],
            other_airlines=[item for item in airlines if not _is_priority_national_airline(item.name)],
            edit_base=edit_base_mode,
            airport_map=BR_AIRPORTS,
        ),
    )


def _sync_primary_options_with_group(db: Session, group: QuoteGroup, trip: QuoteGroupTripDetail) -> int:
    """Mantém as opções da cotação principal alinhadas à base editada.

    Horários, valores, tarifa e classe permanecem intactos. Apenas rota, datas,
    passageiros e cliente da variante principal são atualizados. Subcotações
    continuam independentes.
    """
    links = list(db.scalars(select(QuoteOptionIndex).where(QuoteOptionIndex.group_id == group.id)).all())
    if not links:
        return 0
    option_ids = [item.quote_id for item in links]
    options = list(db.scalars(
        select(WebQuote)
        .where(WebQuote.id.in_(option_ids))
        .options(selectinload(WebQuote.trip))
    ).all())
    base = _base_from_group(group)
    updated = 0
    for quote in options:
        data = _safe_json(quote.input_json, {})
        if not isinstance(data, dict):
            data = {}
        variant = data.get("_variant") if isinstance(data.get("_variant"), dict) else {}
        if str(variant.get("key") or "primary") != "primary":
            continue

        old_scope = data.get("_scope") if isinstance(data.get("_scope"), dict) else {}
        default_scope = {"one_way": "one_way", "round_trip": "round_trip", "multi_city": "multi_city"}.get(trip.travel_type, "one_way")
        scope_key = str(old_scope.get("key") or default_scope)
        try:
            new_scope = _scope_from_key(base, scope_key)
        except Exception:
            new_scope = {
                "key": default_scope,
                "label": "Somente ida" if trip.travel_type == "one_way" else ("Ida e volta" if trip.travel_type == "round_trip" else "Multitrecho"),
                "segments": _safe_json(trip.segments_json, []) if trip.travel_type == "multi_city" else [],
                "departure_date": trip.departure_date or "",
                "return_date": trip.return_date or "",
            }

        # Skip mantém o aeroporto adicional digitado pelo usuário.
        extra_airport = _clean_code(old_scope.get("extra_airport"))
        new_scope = dict(new_scope or {})
        if extra_airport:
            new_scope["extra_airport"] = extra_airport
            segments = [dict(item) for item in (new_scope.get("segments") or []) if isinstance(item, dict)]
            if scope_key.startswith("skip_normal") and len(segments) > 1:
                segments[1]["destination"] = extra_airport
            elif scope_key.startswith("skip_inverse") and segments:
                segments[0]["origin"] = extra_airport
            new_scope["segments"] = segments
        for keep in ("skip_mode", "flown_segment"):
            if old_scope.get(keep) not in (None, ""):
                new_scope[keep] = old_scope.get(keep)
        data["_scope"] = new_scope

        new_segments = [dict(item) for item in (new_scope.get("segments") or []) if isinstance(item, dict)]
        by_key = {str(item.get("key") or ""): item for item in new_segments if item.get("key")}
        details = data.get("_flight_details") if isinstance(data.get("_flight_details"), list) else []
        for idx, detail in enumerate(details):
            if not isinstance(detail, dict):
                continue
            key = str(detail.get("segment_key") or "")
            segment = by_key.get(key) or (new_segments[idx] if idx < len(new_segments) else None)
            if not segment:
                continue
            detail["origin"] = _clean_code(segment.get("origin"))
            detail["destination"] = _clean_code(segment.get("destination"))
            if segment.get("date"):
                detail["departure_date"] = str(segment.get("date"))[:10]
        data["_flight_details"] = details

        quote.quote_name = group.quote_name
        quote.origin = group.origin
        quote.destination = group.destination
        quote.passengers = group.passengers
        quote.babies = group.babies
        quote.input_json = json.dumps(data, ensure_ascii=False)

        option_trip = quote.trip
        if option_trip is not None:
            scope_segments = new_segments
            option_trip.travel_type = (
                "round_trip" if scope_key == "round_trip"
                else ("multi_city" if (scope_key == "multi_city" or scope_key.startswith(("skip_normal", "skip_inverse"))) or len(scope_segments) > 1 else "one_way")
            )
            option_trip.departure_date = str(new_scope.get("departure_date") or trip.departure_date or "")[:20] or None
            option_trip.return_date = str(new_scope.get("return_date") or "")[:20] or None
            option_trip.segments_json = json.dumps(scope_segments, ensure_ascii=False)
            option_trip.client_person_id = trip.client_person_id
            option_trip.client_name = trip.client_name
            option_trip.client_email = trip.client_email
            option_trip.client_phone = trip.client_phone
            option_trip.notes = trip.notes
        updated += 1
    return updated


@router.post("/base/save")
@router.post("/base/save/")
async def save_base(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Tente novamente.", "error")
        return RedirectResponse("/calculations/new?clean=1", status_code=303)

    try:
        group_id = int(form.get("group_id") or 0) or None
        passengers = max(1, int(form.get("passengers") or 1))
        babies = max(0, int(form.get("babies") or 0))
        children = max(0, int(form.get("children") or 0))
        if form.get("adults") not in (None, ""):
            passengers = max(1, int(form.get("adults") or 0) + children)
        children = min(children, max(0, passengers - 1))
        option_id = int(form.get("option_id") or 0) or None
    except ValueError:
        flash(request, "Passageiros ou bebês inválidos.", "error")
        return RedirectResponse("/calculations/new?clean=1", status_code=303)

    travel_type = _normalize_travel_type(
        form.get("travel_type"), segments=form.get("segments_json"), return_date=form.get("return_date")
    )
    try:
        submitted_segments = json.loads(str(form.get("segments_json") or "[]"))
        if not isinstance(submitted_segments, list):
            submitted_segments = []
    except json.JSONDecodeError:
        submitted_segments = []

    normalized_segments: list[dict[str, Any]] = []
    if travel_type == "multi_city":
        for segment in submitted_segments[:12]:
            if not isinstance(segment, dict):
                continue
            segment_origin = _iata_list_value(segment.get("origin"))
            segment_destination = _iata_list_value(segment.get("destination"))
            if not segment_origin or not segment_destination:
                flash(request, "Há um trecho com origem ou destino inválido. Use um ou vários IATAs de 3 letras; códigos manuais também são aceitos.", "error")
                target = f"/calculations/new?group_id={group_id}&edit_base=1" if group_id else "/calculations/new?clean=1"
                return RedirectResponse(target, status_code=303)
            normalized_segments.append({
                "origin": segment_origin,
                "destination": segment_destination,
                "date": _clean_date_value(segment.get("date")),
            })

    if travel_type == "multi_city":
        if len(normalized_segments) < 2:
            flash(request, "Adicione pelo menos dois trechos válidos no multitrecho.", "error")
            target = f"/calculations/new?group_id={group_id}&edit_base=1" if group_id else "/calculations/new?clean=1"
            return RedirectResponse(target, status_code=303)
        # No multitrecho, a rota principal é derivada dos segmentos.
        origin_code = normalized_segments[0]["origin"]
        destination_code = normalized_segments[-1]["destination"]
    else:
        normalized_segments = []
        origin_code = _iata_list_value(form.get("origin"))
        destination_code = _iata_list_value(form.get("destination"))
        if not origin_code or not destination_code:
            flash(request, "Origem e destino são obrigatórios. Você pode informar um ou vários IATAs separados por vírgula, por exemplo GRU, CGH, VCP.", "error")
            target = f"/calculations/new?group_id={group_id}&edit_base=1" if group_id else "/calculations/new?clean=1"
            return RedirectResponse(target, status_code=303)
        if set(_iata_codes(origin_code)) == set(_iata_codes(destination_code)):
            flash(request, "Origem e destino precisam ter aeroportos diferentes.", "error")
            target = f"/calculations/new?group_id={group_id}&edit_base=1" if group_id else "/calculations/new?clean=1"
            return RedirectResponse(target, status_code=303)

    group = db.get(QuoteGroup, group_id) if group_id else None
    if group_id and not _group_allowed(user, group):
        flash(request, "Você não pode alterar essa cotação principal.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    is_new_group = group is None
    old_trip = group.trip if group is not None else None
    old_state = {
        "quote_name": str(group.quote_name or "") if group is not None else "",
        "origin": str(group.origin or "") if group is not None else "",
        "destination": str(group.destination or "") if group is not None else "",
        "passengers": int(group.passengers or 1) if group is not None else 1,
        "babies": int(group.babies or 0) if group is not None else 0,
        "travel_type": str(old_trip.travel_type or "") if old_trip is not None else "",
        "departure_date": str(old_trip.departure_date or "") if old_trip is not None else "",
        "return_date": str(old_trip.return_date or "") if old_trip is not None else "",
        "client_name": str(old_trip.client_name or "") if old_trip is not None else "",
    }

    if group is None:
        group = QuoteGroup(
            user_id=user.id,
            company_id=user.company_id,
            assigned_user_id=user.id,
        )
        db.add(group)
    elif not group.assigned_user_id:
        # Registros antigos sem responsável passam a usar o próprio criador.
        group.assigned_user_id = group.user_id or user.id

    group.quote_name = str(form.get("quote_name") or "Nova cotação").strip()[:180] or "Nova cotação"
    group.origin = origin_code
    group.destination = destination_code
    group.passengers = passengers
    group.children = children
    group.babies = babies
    # Bagagens não fazem parte da base fixa.
    # Elas são alteráveis apenas durante o cálculo de cada companhia/opção.
    group.bags = 0
    group.source_request_id = int(form.get("source_request_id") or 0) or None
    group.updated_at = datetime.utcnow()
    db.flush()

    trip = group.trip or QuoteGroupTripDetail(group_id=group.id)
    if group.trip is None:
        db.add(trip)
    trip.travel_type = travel_type
    trip.departure_date = (normalized_segments[0].get("date") if travel_type == "multi_city" and normalized_segments else str(form.get("departure_date") or "")[:20]) or None
    trip.return_date = (normalized_segments[-1].get("date") if travel_type == "multi_city" and len(normalized_segments) > 1 else (None if travel_type == "one_way" else (str(form.get("return_date") or "")[:20] or None)))
    try:
        trip.flexibility_days = max(0, min(30, int(form.get("flexibility_days") or 0)))
    except (TypeError, ValueError):
        trip.flexibility_days = 0
    trip.segments_json = json.dumps(normalized_segments, ensure_ascii=False)

    client_name_typed = _optional_client_text(form.get("client_name"))[:180]
    try:
        client_person_id = int(form.get("client_person_id") or 0) or None
    except (TypeError, ValueError):
        client_person_id = None
    client_person = db.get(Person, client_person_id) if client_person_id else None
    if client_person is not None and client_person.person_type not in {"cliente", "passageiro"}:
        client_person = None
    if client_name_typed and not _person_allowed(user, client_person):
        flash(request, "Selecione um cliente já cadastrado. Se ele não existir, use o botão Cadastrar cliente.", "error")
        target = f"/calculations/new?group_id={group.id}&edit_base=1" if group.id else "/calculations/new?clean=1"
        return RedirectResponse(target, status_code=303)
    if client_person is not None:
        trip.client_person_id = client_person.id
        trip.client_name = client_person.name
        trip.client_email = (_optional_client_text(form.get("client_email")) or _optional_client_text(client_person.email))[:180] or None
        trip.client_phone = (_optional_client_text(form.get("client_phone")) or _optional_client_text(client_person.phone) or _optional_client_text(client_person.mobile))[:60] or None
    else:
        trip.client_person_id = None
        trip.client_name = None
        trip.client_email = _optional_client_text(form.get("client_email"))[:180] or None
        trip.client_phone = _optional_client_text(form.get("client_phone"))[:60] or None
    trip.notes = str(form.get("notes") or "").strip()[:4000] or None

    if group.source_request_id:
        item = db.get(QuoteRequest, group.source_request_id)
        if _request_allowed(user, item):
            item.read = True

    # Atualiza somente as opções da cotação principal. Subcotações permanecem
    # independentes, mas o histórico da principal passa a refletir a edição.
    _sync_primary_options_with_group(db, group, trip)

    if is_new_group:
        _message, payload = record_quote_activity(
            db, user, group,
            f"Cotação {group.quote_name} criada por {user.name}.",
            event="quote_created",
        )
    else:
        changes: list[str] = []
        old_route = f"{old_state['origin'] or '—'} → {old_state['destination'] or '—'}"
        new_route = f"{group.origin or '—'} → {group.destination or '—'}"
        if old_route != new_route:
            changes.append(f"rota alterada de {old_route} para {new_route}")
        if old_state["quote_name"] != group.quote_name:
            changes.append(f"nome alterado de {old_state['quote_name'] or 'Sem nome'} para {group.quote_name}")
        if old_state["travel_type"] != trip.travel_type:
            changes.append(f"tipo de viagem alterado para {trip.travel_type}")
        if old_state["departure_date"] != str(trip.departure_date or ""):
            changes.append(f"data de ida alterada de {old_state['departure_date'] or 'não informada'} para {trip.departure_date or 'não informada'}")
        if old_state["return_date"] != str(trip.return_date or ""):
            changes.append(f"data de volta alterada de {old_state['return_date'] or 'não informada'} para {trip.return_date or 'não informada'}")
        if old_state["client_name"] != str(trip.client_name or ""):
            changes.append(f"cliente alterado de {old_state['client_name'] or 'não informado'} para {trip.client_name or 'não informado'}")
        if old_state["passengers"] != group.passengers or old_state["babies"] != group.babies:
            changes.append(f"passageiros atualizados para {group.passengers} pagante(s) e {group.babies} bebê(s)")
        audit_text = f"Cotação {group.quote_name}: " + ("; ".join(changes) if changes else "dados confirmados sem alteração de rota ou datas") + "."
        _message, payload = record_quote_activity(
            db, user, group, audit_text, event="quote_base_updated", send_to_chat=False
        )
    db.commit()
    await publish_quote_activity(user.company_id, payload)
    request.session["active_quote_group_id"] = group.id

    # V5.5.6: depois de salvar a base, ir direto para a tela de cálculo
    # da própria cotação, com os dados fixos já carregados. Se houver
    # companhia disponível, a primeira já fica selecionada e o usuário só
    # troca o card da companhia quando quiser calcular outra opção.
    redirect_url = f"/calculations/new?group_id={group.id}&calc=1"
    if option_id:
        link = db.get(QuoteOptionIndex, option_id)
        if link is not None and link.group_id == group.id:
            # A opção já pertence a este grupo: reabre ela com os valores preenchidos.
            redirect_url = f"/calculations/new?edit_id={option_id}&calc=1"
        else:
            # Cotação antiga/legada sem grupo: manda para o mesmo grupo novo,
            # já na companhia certa, sem tentar reabrir a opção antiga
            # (evita ficar voltando pra mesma tela de edição).
            source_option = db.get(WebQuote, option_id)
            if source_option and source_option.airline_id:
                redirect_url += f"&airline_id={source_option.airline_id}"
                if source_option.calculation_type_id:
                    redirect_url += f"&type_id={source_option.calculation_type_id}"
    if "&airline_id=" not in redirect_url and "edit_id=" not in redirect_url:
        airlines, first_airline, _first_type = _selected_airline_and_type(db, user, None, None)
        if first_airline is not None:
            redirect_url += f"&airline_id={first_airline.id}"

    flash(request, "Cotação salva com sucesso. Rota, datas, cliente e opções da cotação principal foram atualizados.", "success")
    return RedirectResponse(redirect_url, status_code=303)


def _sync_variant_passenger_counts(db: Session, group: QuoteGroup, variant_key: str, passengers: int, babies: int) -> int:
    """Atualiza o cadastro de passageiros nas opções já salvas da subcotação.

    Os valores financeiros existentes são preservados. Ao editar/recalcular uma
    opção, a fórmula passa a usar imediatamente a nova quantidade da subcotação.
    """
    links = list(db.scalars(select(QuoteOptionIndex).where(QuoteOptionIndex.group_id == group.id)).all())
    if not links:
        return 0
    quote_ids = [link.quote_id for link in links]
    quotes = list(db.scalars(select(WebQuote).where(WebQuote.id.in_(quote_ids))).all())
    updated = 0
    for quote in quotes:
        data = _quote_input_data(quote)
        variant_data = data.get("_variant") if isinstance(data.get("_variant"), dict) else {}
        if str(variant_data.get("key") or "primary") != variant_key:
            continue
        quote.passengers = passengers
        quote.babies = babies
        variant_data["passengers"] = passengers
        variant_data["babies"] = babies
        data["_variant"] = variant_data
        quote.input_json = json.dumps(data, ensure_ascii=False)
        updated += 1
    return updated


@router.get("/group/{group_id}/variant/new")
def new_group_variant(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    try:
        trip = _ensure_group_trip_detail(db, group)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao preparar subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível preparar a subcotação. Seus dados foram preservados.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    variant = {
        "key": "", "name": f"Subcotação {len(_stored_group_variants(group)) + 1}",
        "origin": group.origin or "", "destination": group.destination or "",
        "passengers": max(1, int(group.passengers or 1)), "babies": max(0, int(group.babies or 0)),
        "travel_type": _normalize_travel_type(
            trip.travel_type, segments=trip.segments_json, return_date=trip.return_date
        ),
        "departure_date": trip.departure_date or "",
        "return_date": trip.return_date or "",
        "flexibility_days": max(0, int(getattr(trip, "flexibility_days", 0) or 0)),
        "segments": _safe_json(trip.segments_json, []),
        "notes": "",
    }
    return templates.TemplateResponse(request, "calculations/variant_form.html", context(request, user=user, group=group, variant=variant, is_new=True, airport_map=BR_AIRPORTS))


@router.get("/group/{group_id}/variant/{variant_key}/edit")
def edit_group_variant(group_id: int, variant_key: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    try:
        _ensure_group_trip_detail(db, group)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao abrir subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível abrir a subcotação. Seus dados foram preservados.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    variant = next((item for item in _stored_group_variants(group) if item.get("key") == variant_key), None)
    if variant is None:
        flash(request, "Subcotação não encontrada.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    return templates.TemplateResponse(request, "calculations/variant_form.html", context(request, user=user, group=group, variant=variant, is_new=False, airport_map=BR_AIRPORTS))


@router.post("/group/{group_id}/variant/save")
async def save_group_variant(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/calculations/group/{group_id}", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    try:
        trip = _ensure_group_trip_detail(db, group)
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao iniciar salvamento da subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível preparar o banco para a subcotação. Nenhum dado foi perdido.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)

    variants = _stored_group_variants(group)
    variant_key = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(form.get("variant_key") or "")).strip("-")[:60]
    existing = next((item for item in variants if item.get("key") == variant_key), None) if variant_key else None
    if not variant_key:
        if len(variants) >= 20:
            flash(request, "Esta cotação já possui o limite de 20 subcotações.", "error")
            return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
        variant_key = f"sub-{uuid.uuid4().hex[:10]}"

    name = str(form.get("variant_name") or "Subcotação").strip()[:120] or "Subcotação"
    try:
        passengers = max(1, min(100, int(form.get("passengers") or group.passengers or 1)))
        babies = max(0, min(100, int(form.get("babies") or 0)))
    except (TypeError, ValueError):
        flash(request, "Informe uma quantidade válida de passageiros e bebês.", "error")
        target = f"/calculations/group/{group.id}/variant/{variant_key}/edit" if existing else f"/calculations/group/{group.id}/variant/new"
        return RedirectResponse(target, status_code=303)
    travel_type = _normalize_travel_type(
        form.get("travel_type"), segments=form.get("segments_json"), return_date=form.get("return_date")
    )
    try:
        raw_segments = json.loads(str(form.get("segments_json") or "[]"))
    except json.JSONDecodeError:
        raw_segments = []
    if not isinstance(raw_segments, list):
        raw_segments = []
    normalized_segments: list[dict[str, Any]] = []
    if travel_type == "multi_city":
        for segment in raw_segments[:24]:
            if not isinstance(segment, dict):
                continue
            segment_origin = _iata_list_value(segment.get("origin"))
            segment_destination = _iata_list_value(segment.get("destination"))
            if not segment_origin or not segment_destination:
                flash(request, "Há um trecho da subcotação com origem ou destino inválido. Use um ou vários IATAs de 3 letras.", "error")
                target = f"/calculations/group/{group.id}/variant/{variant_key}/edit" if existing else f"/calculations/group/{group.id}/variant/new"
                return RedirectResponse(target, status_code=303)
            normalized_segments.append({
                "origin": segment_origin,
                "destination": segment_destination,
                "date": _clean_date_value(segment.get("date")),
            })
    if travel_type == "multi_city":
        if len(normalized_segments) < 2:
            flash(request, "Adicione pelo menos dois trechos válidos na subcotação multitrecho.", "error")
            target = f"/calculations/group/{group.id}/variant/{variant_key}/edit" if existing else f"/calculations/group/{group.id}/variant/new"
            return RedirectResponse(target, status_code=303)
        origin_code = normalized_segments[0]["origin"]
        destination_code = normalized_segments[-1]["destination"]
    else:
        normalized_segments = []
        origin_code = _iata_list_value(form.get("origin"))
        destination_code = _iata_list_value(form.get("destination"))
        if not origin_code or not destination_code:
            flash(request, "Origem e destino da subcotação são obrigatórios. Você pode informar vários IATAs separados por vírgula.", "error")
            target = f"/calculations/group/{group.id}/variant/{variant_key}/edit" if existing else f"/calculations/group/{group.id}/variant/new"
            return RedirectResponse(target, status_code=303)

    payload = {
        "key": variant_key,
        "name": name,
        "origin": origin_code,
        "destination": destination_code,
        "passengers": passengers,
        "babies": babies,
        "travel_type": travel_type,
        "departure_date": _clean_date_value(form.get("departure_date")),
        "return_date": "" if travel_type == "one_way" else _clean_date_value(form.get("return_date")),
        "flexibility_days": max(0, min(30, int(form.get("flexibility_days") or 0))) if str(form.get("flexibility_days") or "0").lstrip("-").isdigit() else 0,
        "segments": normalized_segments,
        "notes": str(form.get("notes") or "").strip()[:4000],
    }
    if existing is None:
        variants.append(payload)
    else:
        variants = [payload if item.get("key") == variant_key else item for item in variants]
    try:
        trip.variants_json = json.dumps(variants, ensure_ascii=False)
        synced_options = _sync_variant_passenger_counts(db, group, variant_key, passengers, babies)
        group.updated_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao salvar subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível salvar a subcotação. O banco foi preservado e nenhuma informação foi perdida.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    message = f"Subcotação salva com {passengers} passageiro(s) pagante(s) e {babies} bebê(s)."
    if synced_options:
        message += f" O cadastro de passageiros foi atualizado em {synced_options} opção(ões) existente(s); os valores antigos foram preservados até você recalcular."
    flash(request, message, "success")
    return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&calc=1", status_code=303)


@router.post("/group/{group_id}/variant/{variant_key}/delete")
async def delete_group_variant(group_id: int, variant_key: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/calculations/group/{group_id}", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group) or variant_key == "primary":
        flash(request, "Subcotação não encontrada.", "error")
        return RedirectResponse(f"/calculations/group/{group_id}", status_code=303)
    try:
        trip = _ensure_group_trip_detail(db, group)
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao preparar exclusão da subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível preparar a exclusão. Seus dados foram preservados.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    variants = _stored_group_variants(group)
    if not any(item.get("key") == variant_key for item in variants):
        flash(request, "Subcotação não encontrada.", "error")
        return RedirectResponse(f"/calculations/group/{group_id}", status_code=303)

    # Exclui também as opções calculadas exclusivamente para esta subcotação.
    for quote in _load_options(db, user, group.id):
        if str(getattr(quote, "variant_key", "primary")) == variant_key:
            link = db.get(QuoteOptionIndex, quote.id)
            if link is not None:
                db.delete(link)
            db.delete(quote)
    try:
        trip.variants_json = json.dumps([item for item in variants if item.get("key") != variant_key], ensure_ascii=False)
        group.updated_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao excluir subcotação do grupo %s: %s", group.id, exc)
        flash(request, "Não foi possível excluir a subcotação. O banco foi preservado.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)
    flash(request, "Subcotação e suas opções foram excluídas.", "success")
    return RedirectResponse(f"/calculations/new?group_id={group.id}&calc=1", status_code=303)


@router.post("/calculate")
async def calculate_route(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Tente novamente.", "error")
        return RedirectResponse("/calculations/new", status_code=303)

    try:
        group_id = int(form.get("group_id") or 0)
        airline_id = int(form.get("airline_id") or 0)
        type_id = int(form.get("calculation_type_id") or 0)
        option_id = int(form.get("option_id") or 0) or None
    except ValueError:
        flash(request, "Cotação, companhia ou tipo de cálculo inválido.", "error")
        return RedirectResponse("/calculations/new", status_code=303)

    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip), selectinload(QuoteGroup.user).selectinload(WebUser.profile), selectinload(QuoteGroup.assigned_user).selectinload(WebUser.profile)))
    if not _group_allowed(user, group):
        flash(request, "Crie ou abra uma cotação principal antes de calcular uma companhia.", "error")
        return RedirectResponse("/calculations/new?clean=1", status_code=303)

    existing_option = db.scalar(
        select(WebQuote)
        .where(WebQuote.id == option_id)
        .options(selectinload(WebQuote.trip))
    ) if option_id else None
    if option_id and not _quote_allowed(user, existing_option):
        flash(request, "Você não pode alterar essa opção.", "error")
        return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)
    existing_input = _quote_input_data(existing_option)
    existing_scope = existing_input.get("_scope") if isinstance(existing_input.get("_scope"), dict) else {}

    variant_key = str(form.get("variant_key") or "primary").strip() or "primary"
    if variant_key == "primary" and _recover_group_route_from_options(db, user, group):
        db.commit()
    base_for_scope = _base_from_group(group, variant_key)
    selected_scope = _scope_from_key(base_for_scope, str(form.get("scope_key") or ""))
    selected_segments = [dict(segment) for segment in (selected_scope.get("segments") or [])]
    scope_key = str(selected_scope.get("key") or "one_way")
    is_skip_record = scope_key.startswith("skip_normal") or scope_key.startswith("skip_inverse")
    option_departure_date = str(form.get("option_departure_date") or "").strip()
    option_return_date = str(form.get("option_return_date") or "").strip()
    dates_touched = str(form.get("option_dates_touched") or "0") == "1"
    if existing_option is not None and not dates_touched:
        option_departure_date = option_departure_date or str(existing_scope.get("departure_date") or "")
        option_return_date = option_return_date or str(existing_scope.get("return_date") or "")
    skip_airport = ""

    if is_skip_record:
        flown_index = max(0, int(selected_scope.get("flown_segment") or 1) - 1)
        flown_leg = selected_segments[flown_index] if len(selected_segments) > flown_index else {}
        route_origin = _required_iata_code(flown_leg.get("origin"))
        route_destination = _required_iata_code(flown_leg.get("destination"))
        if not route_origin or not route_destination:
            flash(request, "Para usar Skip, altere a cotação e informe origem e destino válidos.", "error")
            return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&edit_base=1", status_code=303)

    skip_edit_origin = ""
    skip_edit_destination = ""
    skip_edit_date = ""
    if selected_scope.get("requires_skip_airport"):
        # Somente o trecho NÃO VOADO é editável. O trecho voado permanece
        # exatamente como foi definido na cotação principal.
        skip_edit_origin = _iata_list_value(form.get("skip_edit_origin"))
        skip_edit_destination = _iata_list_value(form.get("skip_edit_destination"))
        skip_edit_date = _clean_date_value(form.get("skip_edit_date"))
        if not skip_edit_origin or not skip_edit_destination:
            flash(request, "Informe origem e destino do trecho não voado do Skip. Você pode usar um ou vários IATAs.", "error")
            return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&calc=1", status_code=303)
        if set(_iata_codes(skip_edit_origin)) == set(_iata_codes(skip_edit_destination)):
            flash(request, "Origem e destino do trecho não voado precisam ser diferentes.", "error")
            return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&calc=1", status_code=303)
        if scope_key.startswith("skip_normal") and len(selected_segments) > 1:
            selected_segments[1]["origin"] = skip_edit_origin
            selected_segments[1]["destination"] = skip_edit_destination
            selected_segments[1]["date"] = skip_edit_date
            selected_segments[1]["label"] = f"Trecho 2 • {skip_edit_origin} → {skip_edit_destination}"
        elif scope_key.startswith("skip_inverse") and selected_segments:
            selected_segments[0]["origin"] = skip_edit_origin
            selected_segments[0]["destination"] = skip_edit_destination
            selected_segments[0]["date"] = skip_edit_date
            selected_segments[0]["label"] = f"Trecho 1 • {skip_edit_origin} → {skip_edit_destination}"
        skip_airport = skip_edit_destination if scope_key.startswith("skip_normal") else skip_edit_origin

    if scope_key == "round_trip":
        if selected_segments:
            selected_segments[0]["date"] = option_departure_date
        if len(selected_segments) > 1:
            selected_segments[-1]["date"] = option_return_date
    elif scope_key == "return":
        selected_date = option_return_date or option_departure_date
        if selected_segments:
            selected_segments[0]["date"] = selected_date
        option_departure_date = ""
        option_return_date = selected_date
    elif scope_key == "multi_city":
        if selected_segments and option_departure_date:
            selected_segments[0]["date"] = option_departure_date
        if len(selected_segments) > 1 and option_return_date:
            selected_segments[-1]["date"] = option_return_date
    elif scope_key.startswith("skip_normal"):
        if selected_segments and option_departure_date:
            selected_segments[0]["date"] = option_departure_date
    elif scope_key.startswith("skip_inverse"):
        if len(selected_segments) > 1 and option_return_date:
            selected_segments[1]["date"] = option_return_date
    else:
        if selected_segments:
            selected_segments[0]["date"] = option_departure_date
        option_return_date = ""

    submitted_flight_details = form.get("flight_details_json") or "[]"
    flight_details = _normalize_flight_details(
        submitted_flight_details,
        selected_segments,
        scope_key,
    )
    details_touched = str(form.get("flight_details_touched") or "0") == "1"
    # Uma edição de tarifa/classe não pode apagar horários já registrados só
    # porque o navegador não executou o JavaScript ou enviou o campo oculto vazio.
    if existing_option is not None and not details_touched and not flight_details:
        previous_details = existing_input.get("_flight_details")
        flight_details = _normalize_flight_details(previous_details or [], selected_segments, scope_key)

    # Quando o usuário informa datas somente nos detalhes de voo, a primeira
    # possibilidade alimenta também a data-resumo da opção. As demais continuam
    # salvas como flexibilidade e aparecem em selos no histórico.
    if scope_key == "return":
        if not option_return_date:
            option_return_date = next((str(item.get("departure_date") or "") for item in flight_details if item.get("segment_key") == "return" and item.get("departure_date")), "")
        if selected_segments and option_return_date:
            selected_segments[0]["date"] = option_return_date
    else:
        if not option_departure_date:
            option_departure_date = next((str(item.get("departure_date") or "") for item in flight_details if item.get("segment_key") != "return" and item.get("departure_date")), "")
        if scope_key == "round_trip" and not option_return_date:
            option_return_date = next((str(item.get("departure_date") or "") for item in flight_details if item.get("segment_key") == "return" and item.get("departure_date")), "")
        if (scope_key == "multi_city" or scope_key.startswith(("skip_normal", "skip_inverse"))) and len(selected_segments) > 1 and not option_return_date:
            last_key = str(selected_segments[-1].get("key") or "")
            option_return_date = next((str(item.get("departure_date") or "") for item in flight_details if item.get("segment_key") == last_key and item.get("departure_date")), "")
        if selected_segments and option_departure_date and (not is_skip_record or int(selected_scope.get("flown_segment") or 1) == 1):
            selected_segments[0]["date"] = option_departure_date
        if (scope_key in {"round_trip", "multi_city"} or is_skip_record) and len(selected_segments) > 1 and option_return_date and (not is_skip_record or int(selected_scope.get("flown_segment") or 1) == 2):
            selected_segments[-1]["date"] = option_return_date

    airline = db.scalar(
        _visible_airlines_query(user)
        .where(Airline.id == airline_id)
        .options(selectinload(Airline.calculation_types).selectinload(CalculationType.fields))
    )
    if airline is None:
        flash(request, "Companhia não encontrada.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}", status_code=303)

    calc_type = next((item for item in airline.calculation_types if item.id == type_id and item.active), None)
    if calc_type is None:
        flash(request, "Tipo de cálculo não encontrado.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}", status_code=303)

    # ABA_PAGANTE_20261217: aba "Pagante" = valor cheio da companhia − desconto (%).
    # Na GOL usa o próprio Deságio; nas demais, o tipo "Valor cheio + desconto"
    # (criado na hora se a companhia ainda não tiver).
    if not is_skip_record and str(form.get("calc_mode") or "").strip() == "pagante":
        pagante = _pagante_calc_type(db, airline)
        if pagante is not None:
            calc_type = pagante
            full_key, pct_key = ("valor_gol", "desagio") if pagante.legacy_key == "gol_desagio" else ("valor_site", "desconto_site")
            items = [(k, v) for k, v in form.multi_items() if not str(k).startswith("field_") or k == "field_bagagem_unitaria"]
            items.append((f"field_{full_key}", str(form.get("pagante_valor_cheio") or "0")))
            items.append((f"field_{pct_key}", str(form.get("pagante_desconto") or "0").replace(",", ".") or "0"))
            if "field_bagagem_unitaria" not in form:
                items.append(("field_bagagem_unitaria", str(form.get("bag_unit_price") or "0")))
            form = FormData(items)

    try:
        extra_fees: list[dict[str, Any]] = []
        extra_value = 0.0
        if not is_skip_record and ("extra_fee_name_1" in form or "extra_fee_value_1" in form):
            # Várias taxas adicionais, cada uma com nome e valor.
            for n in range(1, 21):
                if f"extra_fee_name_{n}" not in form and f"extra_fee_value_{n}" not in form:
                    break
                fee_name = " ".join(str(form.get(f"extra_fee_name_{n}") or "").split())[:80]
                fee_label = f'"{fee_name}"' if fee_name else str(n)
                fee_value = _parse_amount(form.get(f"extra_fee_value_{n}") or 0, field_name=f"valor da taxa {fee_label}")
                if fee_value > 0:
                    extra_fees.append({"name": fee_name or f"Taxa adicional {len(extra_fees) + 1}", "value": round(fee_value, 2)})
            extra_value = round(sum(fee["value"] for fee in extra_fees), 2)
        elif not is_skip_record:
            extra_value = _parse_amount(form.get("extra_value") or 0, field_name="custo adicional")
        skip_value = _parse_amount(form.get("skip_value") or 0, field_name="valor do Skip") if is_skip_record else 0.0
        skip_commission = _parse_amount(form.get("skip_commission") or 0, field_name="comissão") if is_skip_record else 0.0
    except ValueError as exc:
        flash(request, str(exc).capitalize() + ".", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    if is_skip_record and skip_value <= 0:
        flash(request, "Informe o valor da opção Skip.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)
    if is_skip_record and skip_commission > skip_value:
        flash(request, "A comissão não pode ser maior que o valor da opção Skip.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    values: dict[str, Any] = {}
    fields = _effective_calculation_fields(db, calc_type)

    if not is_skip_record:
        for field in fields:
            value = form.get(f"field_{field.key}")
            if field.required and (value is None or str(value).strip() == ""):
                flash(request, f"Preencha o campo: {field.label}.", "error")
                return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)
            raw_value = str(value or field.default_value or "0").strip()
            semantic_type = _field_semantic_type(field)
            try:
                if semantic_type == "money":
                    values[field.key] = str(_parse_money_field(raw_value, field_name=field.label))
                elif semantic_type == "miles":
                    values[field.key] = str(_parse_miles_field(raw_value, field_name=field.label))
                elif semantic_type == "integer":
                    values[field.key] = str(int(float(raw_value.replace(",", "."))))
                else:
                    values[field.key] = raw_value
            except ValueError as exc:
                flash(request, str(exc), "error")
                return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    # AZUL_PD_TRECHOS_20261217: na Azul Pontos + Dinheiro o desconto de 10% e a
    # taxa de resgate por pax/trecho continuam valendo, mas não aparecem na tela;
    # o número de trechos vem da própria opção (ida = 1, ida e volta = 2...).
    if not is_skip_record and calc_type.legacy_key in PONTOS_DINHEIRO_KEYS and not str(form.get("field_numero_trechos") or "").strip():
        legs = len(selected_segments or []) or (2 if scope_key == "round_trip" else 1)
        values["numero_trechos"] = str(max(1, legs))

    # VALOR_CHEIO_E_CALCULADO_20261217: em programas de milhas, o agente pode
    # anotar o valor cheio na companhia (só aparece no resumo interno) e o valor
    # já calculado (se preenchido, é ele que vira o custo da opção).
    manual_values: dict[str, float] = {}
    if not is_skip_record:
        for form_key, label in (("valor_cheio_cia", "valor cheio na companhia"), ("valor_ja_calculado", "valor já calculado")):
            raw_manual = str(form.get(form_key) or "").strip()
            if not raw_manual:
                continue
            try:
                amount = float(_parse_money_field(raw_manual, field_name=label))
            except ValueError as exc:
                flash(request, str(exc), "error")
                return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)
            if amount > 0:
                manual_values[form_key] = round(amount, 2)

    if not is_skip_record and (calc_type.legacy_key == "american_milhas" or (airline.slug == "american" and any(field.key == "rota_american" for field in fields))):
        route_fees = {
            "Brasil ↔ EUA": 100.0,
            "EUA / Canadá / Caribe / México": 90.0,
            "América do Sul ↔ EUA": 95.0,
            "EUA ↔ Panamá / Colômbia / Peru / Equador": 85.0,
        }
        typed_bag_price = str(form.get("bag_unit_price") or "").strip()
        typed_bag_value = None
        if typed_bag_price:
            try:
                typed_bag_value = _parse_money_field(typed_bag_price, field_name="valor da bagagem")
            except ValueError as exc:
                flash(request, str(exc), "error")
                return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)
        values["bagagem_unitaria"] = str(typed_bag_value if typed_bag_value is not None else route_fees.get(values.get("rota_american"), 100.0))

    # Valor da bagagem por unidade para QUALQUER programa (milhas, consolidadora,
    # operadora, sistema). Tipos que já têm o campo bagagem_unitaria usam o
    # próprio campo; os demais usam bag_unit_price do bloco de bagagens.
    has_bag_field = any(field.key == "bagagem_unitaria" for field in fields)
    extra_bag_unit = 0.0
    if not is_skip_record and not has_bag_field and "bagagem_unitaria" not in values:
        raw_bag_price = str(form.get("bag_unit_price") or "").strip()
        if raw_bag_price:
            try:
                extra_bag_unit = float(_parse_money_field(raw_bag_price, field_name="valor da bagagem"))
            except ValueError as exc:
                flash(request, str(exc), "error")
                return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    values["_scope"] = {
        "key": selected_scope.get("key"),
        "label": selected_scope.get("label"),
        "hint": selected_scope.get("hint"),
        "segments": selected_segments,
        "departure_date": option_departure_date,
        "return_date": option_return_date,
        "requires_skip_airport": bool(selected_scope.get("requires_skip_airport")),
        "skip_mode": str(selected_scope.get("skip_mode") or ""),
        "skip_direction": str(selected_scope.get("skip_direction") or ("return" if scope_key.endswith("_return") else (scope_key.rsplit("_", 2)[-2] + "_" + scope_key.rsplit("_", 1)[-1] if re.search(r"_segment_\d+$", scope_key) else "outbound"))),
        "extra_airport": skip_airport,
        "editable_origin": skip_edit_origin,
        "editable_destination": skip_edit_destination,
        "editable_date": skip_edit_date,
        "flown_segment": selected_scope.get("flown_segment"),
    }
    calculation_passengers = max(1, int(base_for_scope.get("passengers") or group.passengers or 1))
    calculation_babies = max(0, int(base_for_scope.get("babies") if base_for_scope.get("babies") is not None else (group.babies or 0)))
    values["_variant"] = {
        "key": str(base_for_scope.get("variant_key") or "primary"),
        "name": str(base_for_scope.get("variant_name") or "Cotação principal"),
        "passengers": calculation_passengers,
        "babies": calculation_babies,
        "flexibility_days": max(0, int(base_for_scope.get("flexibility_days") or 0)),
    }
    values["_flight_details"] = flight_details
    # Opcional: todos os campos por conexão ficam no input_json da própria cotação.
    # Se a versão atual do formulário não enviar os campos (JS desativado),
    # preserva os dados anteriores na edição para evitar apagá-los.
    submitted_itinerary = form.get("itinerary_json")
    if submitted_itinerary is None and existing_option is not None:
        values["_itinerary_v1"] = existing_input.get("_itinerary_v1", {})
    else:
        values["_itinerary_v1"] = normalize_itinerary(submitted_itinerary, selected_segments)
    values["_skip_financial"] = {
        "value": skip_value if is_skip_record else 0.0,
        "commission": skip_commission if is_skip_record else 0.0,
        "record_only": bool(is_skip_record),
    }
    operation_profile = _airline_operation_profile(airline)
    raw_operation_scope = str(form.get("operation_scope") or operation_profile.get("fixed_market") or "national").strip().lower()
    if raw_operation_scope not in {"national", "international"}:
        raw_operation_scope = str(operation_profile.get("fixed_market") or "national")
    visible_partner_airlines = list(db.scalars(_visible_airlines_query(user).where(Airline.active.is_(True))).all())
    allowed_partners = _partner_airline_choices(visible_partner_airlines, airline)
    allowed_partner_map = {_normalized_token(name): name for name in allowed_partners}

    def normalized_partner(raw_value: Any) -> str:
        raw_name = " ".join(str(raw_value or "").split()).strip()[:180]
        if not raw_name:
            return ""
        # Se já existe no cadastro, usa a grafia canônica. Se ainda não existe,
        # aceita o nome manualmente para não bloquear nenhuma companhia.
        return str(allowed_partner_map.get(_normalized_token(raw_name)) or raw_name)

    partner_airline = normalized_partner(form.get("partner_airline"))
    segment_partners: list[dict[str, Any]] = []
    for segment_number in range(1, 13):
        partner_name = normalized_partner(form.get(f"partner_segment_{segment_number}"))
        if partner_name:
            segment_partners.append({"segment": segment_number, "partner_airline": partner_name})
    if segment_partners and not partner_airline:
        partner_airline = str(segment_partners[0].get("partner_airline") or "")
    if not operation_profile.get("partner_allowed"):
        partner_airline = ""
        segment_partners = []
    values["_partnership"] = {
        "operation_scope": raw_operation_scope,
        "partner_airline": partner_airline,
        "segment_partners": segment_partners,
    }
    values["_meta"] = {
        "fare_brand": str(form.get("fare_brand") or "").strip(),
        "included_bags_per_passenger": str(form.get("included_bags_per_passenger") or "").strip(),
        "cabin_class": str(form.get("cabin_class") or "").strip(),
        "description": str(form.get("option_description") or "").strip(),
        "extra_name": " + ".join(fee["name"] for fee in extra_fees) if extra_fees else str(form.get("extra_name") or "").strip(),
        "extra_value": str(extra_value) if extra_fees else str(form.get("extra_value") or "0").strip(),
    }
    if extra_fees:
        values["_meta"]["extra_fees"] = extra_fees
    for manual_key, manual_amount in manual_values.items():
        values["_meta"][manual_key] = str(manual_amount)

    try:
        segment_bags: list[int] = []
        for n in range(1, 13):
            if f"bags_segment_{n}" not in form:
                break
            segment_bags.append(int(form.get(f"bags_segment_{n}") or 0))
        has_leg_bags = "bags_outbound" in form or "bags_return" in form
        if segment_bags and scope_key == "multi_city":
            if any(not 0 <= v <= 100 for v in segment_bags):
                raise ValueError()
            option_bags_count = sum(segment_bags)
            values["_meta"]["extra_bags_segments"] = segment_bags
            values["_meta"]["extra_bags_outbound"] = segment_bags[0]
            values["_meta"]["extra_bags_return"] = segment_bags[-1] if len(segment_bags) > 1 else 0
        elif has_leg_bags:
            bags_outbound = int(form.get("bags_outbound") or 0)
            bags_return = int(form.get("bags_return") or 0)
            if not 0 <= bags_outbound <= 100 or not 0 <= bags_return <= 100:
                raise ValueError()
            option_bags_count = bags_outbound + bags_return
            values["_meta"]["extra_bags_outbound"] = bags_outbound
            values["_meta"]["extra_bags_return"] = bags_return
        else:
            # Compatibilidade com formulários e cotações anteriores.
            option_bags_count = int(form.get("bags_override") or 0)
            if not 0 <= option_bags_count <= 200:
                raise ValueError()
        # "Só na ida": o valor da bagagem vale apenas para o 1º trecho; os demais ficam zerados.
        if not is_skip_record and str(form.get("bag_price_scope") or "") == "outbound" and scope_key != "return":
            values["_meta"]["bag_price_scope"] = "outbound"
            if isinstance(values["_meta"].get("extra_bags_segments"), list):
                segs_bags = [v if i == 0 else 0 for i, v in enumerate(values["_meta"]["extra_bags_segments"])]
                values["_meta"]["extra_bags_segments"] = segs_bags
                if len(segs_bags) > 1:
                    values["_meta"]["extra_bags_return"] = 0
                option_bags_count = segs_bags[0]
            elif "extra_bags_outbound" in values["_meta"]:
                values["_meta"]["extra_bags_return"] = 0
                option_bags_count = values["_meta"]["extra_bags_outbound"]
        # "Só na volta": o valor da bagagem vale apenas para o último trecho (volta);
        # ida e trechos intermediários ficam zerados. Em "Só ida"/"Trecho N" não se aplica.
        only_outbound_scope = scope_key in {"outbound", "one_way"} or bool(re.search(r"(^|_)segment_\d+$", scope_key))
        if not is_skip_record and str(form.get("bag_price_scope") or "") == "return" and not only_outbound_scope:
            values["_meta"]["bag_price_scope"] = "return"
            segs_bags = values["_meta"].get("extra_bags_segments")
            if isinstance(segs_bags, list) and len(segs_bags) > 1:
                last = len(segs_bags) - 1
                segs_bags = [v if i == last else 0 for i, v in enumerate(segs_bags)]
                values["_meta"]["extra_bags_segments"] = segs_bags
                values["_meta"]["extra_bags_outbound"] = 0
                values["_meta"]["extra_bags_return"] = segs_bags[last]
                option_bags_count = segs_bags[last]
            elif "extra_bags_return" in values["_meta"]:
                values["_meta"]["extra_bags_outbound"] = 0
                option_bags_count = values["_meta"]["extra_bags_return"]
        if is_skip_record:
            option_bags_count = 0
            values["_meta"].pop("extra_bags_outbound", None)
            values["_meta"].pop("extra_bags_return", None)
            values["_meta"].pop("extra_bags_segments", None)
        if extra_bag_unit > 0:
            values["_meta"]["bag_unit_price"] = str(extra_bag_unit)
    except (ValueError, TypeError):
        flash(request, "Quantidade de bagagens inválida.", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    try:
        if is_skip_record:
            skip_net_value = round(max(0.0, skip_value - skip_commission), 2)
            result = CalculationResult(
                base=skip_net_value,
                baggage_total=0.0,
                extra_total=0.0,
                total=skip_net_value,
                breakdown={
                    "modo": "registro_skip",
                    "valor_registrado": skip_value,
                    "comissao_registrada": skip_commission,
                    "valor_liquido": skip_net_value,
                    "trecho_voado": selected_scope.get("flown_segment"),
                    "observacao": "No Skip, a comissão opcional é descontada do valor bruto da opção.",
                },
            )
        else:
            result = calculate(
                airline=airline,
                calculation_type=calc_type,
                values=values,
                passengers=calculation_passengers,
                babies=calculation_babies,
                bags=option_bags_count,
                extra_name=values["_meta"]["extra_name"],
                extra_value=extra_value,
            )
            if extra_fees:
                result.breakdown["custos_adicionais"] = extra_fees
    except Exception as exc:
        flash(request, f"Não foi possível calcular: {exc}", "error")
        return RedirectResponse(f"/calculations/new?group_id={group.id}&variant_key={variant_key}&airline_id={airline.id}&type_id={calc_type.id}", status_code=303)

    # O custo de bagagens pagas só é somado se o agente marcar essa
    # opção expressamente. Sem a marcação, as fórmulas atuais não mudam.
    # A venda adicional é informativa; o preço ao cliente segue em Editar lucro.
    # Bagagem adicional cobrada também quando o tipo de cálculo não cobrava
    # (fórmulas sem "bagagens" e programas sem o campo bagagem_unitaria).
    if not is_skip_record and option_bags_count > 0:
        uses_legacy = bool(calc_type.legacy_key and (airline.engine_type == "legacy" or calc_type.legacy_key == "valor_site"))
        formula_has_bags = bool(re.search(r"\b(bagagens|bagagem_unitaria)\b", str(calc_type.formula or "")))
        if extra_bag_unit > 0:
            bag_unit = extra_bag_unit
        elif has_bag_field:
            try:
                bag_unit = float(str(values.get("bagagem_unitaria") or "0").replace(",", "."))
            except ValueError:
                bag_unit = 0.0
        else:
            bag_unit = 0.0
        if not uses_legacy and not formula_has_bags and bag_unit > 0 and not float(result.baggage_total or 0) > 0:
            bag_cost = round(option_bags_count * bag_unit, 2)
            result.total = round(result.total + bag_cost, 2)
            result.baggage_total = round(float(result.baggage_total or 0) + bag_cost, 2)
            result.breakdown.update({
                "bagagens": option_bags_count,
                "bagagem_unitaria": round(bag_unit, 2),
                "valor_bagagens": bag_cost,
                "valor_base": round(float(result.breakdown.get("valor_base", result.base) or 0), 2),
            })

    itinerary_extra = values.get("_itinerary_v1", {})
    if (not is_skip_record and isinstance(itinerary_extra, dict)
            and itinerary_extra.get("charge_extra_bags") is True):
        extra_baggage_cost = round(float(itinerary_extra.get("extra_bags_cost") or 0), 2)
        if extra_baggage_cost > 0:
            result.total = round(result.total + extra_baggage_cost, 2)
            result.baggage_total = round(result.baggage_total + extra_baggage_cost, 2)
            result.breakdown["bagagens_adicionais_itinerario"] = extra_baggage_cost

    if not is_skip_record and manual_values.get("valor_ja_calculado"):
        manual_base = manual_values["valor_ja_calculado"]
        system_base = round(float(result.base or 0), 2)
        result.total = round(float(result.total or 0) - system_base + manual_base, 2)
        result.base = manual_base
        result.breakdown.update({
            "valor_base_sistema": system_base,
            "valor_ja_calculado": manual_base,
            "valor_base": manual_base,
        })
    if not is_skip_record and manual_values.get("valor_cheio_cia"):
        result.breakdown["valor_cheio_cia"] = manual_values["valor_cheio_cia"]

    quote = existing_option
    if quote is None:
        quote = WebQuote(user_id=user.id, company_id=user.company_id)
        db.add(quote)

    quote.airline_id = airline.id
    quote.calculation_type_id = calc_type.id
    quote.quote_name = group.quote_name
    if selected_segments:
        quote.origin = selected_segments[0].get("origin") or base_for_scope.get("origin") or group.origin
        quote.destination = selected_segments[-1].get("destination") or base_for_scope.get("destination") or group.destination
    else:
        quote.origin = base_for_scope.get("origin") or group.origin
        quote.destination = base_for_scope.get("destination") or group.destination
    quote.passengers = calculation_passengers
    quote.babies = calculation_babies
    quote.bags = option_bags_count
    quote.currency = "BRL"
    quote.input_json = json.dumps(values, ensure_ascii=False)
    quote.breakdown_json = json.dumps(result.breakdown, ensure_ascii=False)
    quote.total = result.total
    db.flush()

    trip = quote.trip or QuoteTripDetail(quote_id=quote.id)
    if quote.trip is None:
        db.add(trip)
    base_trip = group.trip
    if scope_key == "round_trip":
        trip.travel_type = "round_trip"
    elif (scope_key == "multi_city" or scope_key.startswith(("skip_normal", "skip_inverse"))) or (scope_key.startswith("segment_") and len(selected_segments) > 1):
        trip.travel_type = "multi_city"
    else:
        trip.travel_type = "one_way"

    first_segment_date = selected_segments[0].get("date") if selected_segments else None
    last_segment_date = selected_segments[-1].get("date") if len(selected_segments) > 1 else None
    trip.departure_date = first_segment_date or (option_return_date if scope_key == "return" else option_departure_date) or None
    trip.return_date = (option_return_date or last_segment_date or None) if (scope_key in {"round_trip", "multi_city"} or scope_key.startswith(("skip_normal", "skip_inverse"))) else None
    trip.segments_json = json.dumps(selected_segments, ensure_ascii=False) if selected_segments else (base_trip.segments_json if base_trip else "[]")
    trip.client_name = base_trip.client_name if base_trip else None
    trip.client_email = base_trip.client_email if base_trip else None
    trip.client_phone = base_trip.client_phone if base_trip else None
    trip.notes = base_trip.notes if base_trip else None

    link = db.get(QuoteOptionIndex, quote.id)
    if link is None:
        current_count = db.scalar(select(QuoteOptionIndex).where(QuoteOptionIndex.group_id == group.id).count()) if False else None
        max_position = 0
        existing = db.scalars(select(QuoteOptionIndex).where(QuoteOptionIndex.group_id == group.id)).all()
        if existing:
            max_position = max(item.position for item in existing)
        link = QuoteOptionIndex(quote_id=quote.id, group_id=group.id, position=max_position + 1)
        db.add(link)
    else:
        link.group_id = group.id

    group.updated_at = datetime.utcnow()
    # Cálculos continuam registrados dentro da cotação, mas não geram mensagens
    # automáticas no chat nem poluem a linha do tempo de alterações.
    _message, payload = record_quote_activity(
        db, user, group,
        f"Cálculo de {airline.name} salvo na cotação {group.quote_name}.",
        event="quote_calculation_saved",
        send_to_chat=False,
        record_audit=False,
    )
    db.commit()
    await publish_quote_activity(user.company_id, payload)
    request.session["active_quote_group_id"] = group.id
    # Último custo calculado: fica visível na tela de cálculo (mesmo após
    # recarregar) até o próximo cálculo, de qualquer companhia.
    request.session["dbm_last_calc"] = {
        "group_id": group.id,
        "quote_id": quote.id,
        "airline": airline.name,
        "type": calc_type.name,
        "total": round(float(quote.total or 0), 2),
        "currency": quote.currency or "BRL",
        "route": " → ".join(x for x in [quote.origin or "", quote.destination or ""] if x),
        "at": datetime.utcnow().isoformat(timespec="seconds"),
    }
    flash(request, "Opção atualizada dentro da cotação principal." if option_id else "Opção calculada e adicionada à cotação principal. Você pode trocar o card da companhia e calcular outra opção.", "success")
    # Salvar: permanecer no formulário de edição com o ID recém salvo.
    # Salvar e fechar: voltar ao cartão de opções do mesmo grupo.
    save_destination = str(form.get("save_destination") or "stay").strip()
    if save_destination == "close":
        return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)
    return RedirectResponse(
        f"/calculations/new?group_id={group.id}&variant_key={variant_key}&edit_id={quote.id}&calc=1&saved=1",
        status_code=303,
    )


@router.get("/group/{group_id}")
def group_detail(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip), selectinload(QuoteGroup.user).selectinload(WebUser.profile), selectinload(QuoteGroup.assigned_user).selectinload(WebUser.profile)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    request.session["active_quote_group_id"] = group.id
    options = _load_options(db, user, group.id)
    return templates.TemplateResponse(
        request,
        "calculations/group.html",
        context(
            request,
            user=user,
            group=group,
            base=_base_from_group(group),
            options=options,
            option_groups=_group_options_by_scope(options),
            option_variant_groups=_group_options_by_variant(options, group),
            group_variants=_group_variant_cards(group),
            team_users=_team_users(db, user),
        ),
    )


@router.post("/group/{group_id}/client")
async def update_group_client(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse(f"/calculations/group/{group_id}", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group):
        flash(request, "Cotação não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    typed_name = str(form.get("client_name") or "").strip()
    try:
        person_id = int(form.get("client_person_id") or 0) or None
    except (TypeError, ValueError):
        person_id = None
    person = db.get(Person, person_id) if person_id else None
    if typed_name and (person is None or not _person_allowed(user, person) or person.person_type not in {"cliente", "passageiro"}):
        flash(request, "Selecione um cliente cadastrado. Se ele ainda não existir, use o botão Cadastrar cliente.", "error")
        return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)
    trip = _ensure_group_trip_detail(db, group)
    old_name = str(trip.client_name or "Não informado")
    if person is None:
        trip.client_person_id = None
        trip.client_name = None
        trip.client_email = None
        trip.client_phone = None
        new_name = "Não informado"
    else:
        trip.client_person_id = person.id
        trip.client_name = person.name
        trip.client_email = person.email or None
        trip.client_phone = person.mobile or person.phone or None
        new_name = person.name
    group.updated_at = datetime.utcnow()
    _sync_primary_options_with_group(db, group, trip)
    _message, payload = record_quote_activity(
        db, user, group,
        f"Cliente da cotação {group.quote_name} alterado de {old_name} para {new_name}.",
        event="quote_client_changed",
        send_to_chat=False,
    )
    db.commit()
    await publish_quote_activity(user.company_id, payload)
    flash(request, "Cliente atualizado na cotação.", "success")
    return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)


@router.post("/group/{group_id}/assign")
async def assign_group_user(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    # Pedido feito pela página sem recarregar: responde em JSON.
    wants_json = request.headers.get("x-requested-with") == "XMLHttpRequest"

    def fail(message: str, url: str):
        if wants_json:
            return JSONResponse({"ok": False, "message": message}, status_code=400)
        flash(request, message, "error")
        return RedirectResponse(url, status_code=303)

    return_to = str(form.get("return_to") or f"/calculations/group/{group_id}").strip()
    if not return_to.startswith("/") or return_to.startswith("//") or "\\" in return_to or any(ord(ch) < 32 for ch in return_to):
        return_to = f"/calculations/group/{group_id}"
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        return fail("Sessão expirada. Recarregue a página.", return_to)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.assigned_user)))
    if not _group_allowed(user, group):
        return fail("Cotação não encontrada.", "/calculations/history")
    try:
        assigned_user_id = int(form.get("assigned_user_id") or 0) or None
    except (TypeError, ValueError):
        assigned_user_id = None
    # Sem seleção explícita, mantém o criador como responsável padrão.
    assigned_user_id = assigned_user_id or group.user_id
    assigned = db.scalar(select(WebUser).where(WebUser.id == assigned_user_id, WebUser.active.is_(True)))
    if assigned is None or (user.company_id and assigned.company_id != user.company_id) or (not user.company_id and assigned.id != user.id):
        return fail("Usuário da empresa não encontrado.", return_to)
    old_id = group.assigned_user_id or group.user_id
    old_name = group.assigned_user.name if group.assigned_user else (group.user.name if getattr(group, "user", None) else "Criador")
    group.assigned_user_id = assigned.id
    group.updated_at = datetime.utcnow()
    new_name = assigned.name
    payload = None
    if old_id != assigned.id:
        _message, payload = record_quote_activity(
            db, user, group,
            f"Cotação {group.quote_name} transferida para {new_name}.",
            event="quote_assigned",
        )
    db.commit()
    await publish_quote_activity(user.company_id, payload)
    if wants_json:
        return JSONResponse({"ok": True, "message": f"Responsável atualizado: {new_name}.", "name": new_name, "user_id": assigned.id})
    flash(request, f"Responsável atualizado: {new_name}.", "success")
    return RedirectResponse(return_to, status_code=303)


def _art_operator(quote: WebQuote) -> dict[str, str]:
    """Companhia(s) que operam o voo de uma opção de consolidadora/sistema."""
    names: list[str] = []
    logo = ""
    for item in getattr(quote, "segment_partner_airlines", None) or []:
        name = str(item.get("name") or "").strip()
        if name and name.lower() not in {n.lower() for n in names}:
            names.append(name)
            logo = logo or str(item.get("logo_path") or logo_from_name(name) or "")
    if not names and getattr(quote, "partner_airline", ""):
        names.append(quote.partner_airline)
        logo = str(getattr(quote, "partner_airline_logo_path", "") or logo_from_name(quote.partner_airline) or "")
    url = ""
    if logo:
        url = logo if logo.startswith(("http://", "https://", "data:image/")) else "/" + logo.lstrip("/")
    return {"name": " + ".join(names), "logo": url}


@router.get("/result/{quote_id}")
def result_page(quote_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    quote = db.scalar(
        select(WebQuote)
        .where(WebQuote.id == quote_id)
        .options(selectinload(WebQuote.airline), selectinload(WebQuote.calculation_type), selectinload(WebQuote.trip), selectinload(WebQuote.commercial), selectinload(WebQuote.user).selectinload(WebUser.profile))
    )
    if not _quote_allowed(user, quote):
        flash(request, "Cotação não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    # Consolidadora/sistema: a arte do cliente mostra só a companhia que opera
    # o voo (nunca o fornecedor), por isso precisamos das logos das parceiras.
    is_supplier = bool(quote.airline and quote.airline.catalog_category in {"systems", "consolidators"})
    # As logos das parceiras também servem para o "Operado por" de programas
    # de milhas (ex.: emitido pela GOL, voado pela Avianca).
    partner_logo_map = {
        _normalized_token(item.name): str(item.logo_path or logo_from_name(item.name) or "")
        for item in db.scalars(_visible_airlines_query(user).where(Airline.active.is_(True))).all()
        if item.name
    }
    quote = _decorate_quote_scope(quote, partner_logo_map=partner_logo_map)
    if is_supplier:
        art_operator = _art_operator(quote)
    else:
        # Programa/companhia com voo operado por outra companhia: a arte mostra
        # a companhia que voa (logo e nome) e diz por quem foi emitido.
        operator = _art_operator(quote)
        issuer = quote.airline.name if quote.airline else ""
        same = _normalized_token(operator["name"]) == _normalized_token(issuer)
        art_operator = {**operator, "issuer": issuer} if operator["name"] and not same else None
    link = db.get(QuoteOptionIndex, quote.id)
    inputs = _safe_json(quote.input_json, {})
    breakdown = _safe_json(quote.breakdown_json, {})
    segments = _safe_json(quote.trip.segments_json, []) if quote.trip else []
    commercial_meta = _safe_json(quote.commercial.observations, {}) if quote.commercial else {}
    if not isinstance(commercial_meta, dict):
        commercial_meta = {}
    group_children = 0
    if link and link.group_id:
        group_row = db.get(QuoteGroup, link.group_id)
        group_children = int(getattr(group_row, "children", 0) or 0) if group_row else 0
    group_children = max(0, min(group_children, max(0, int(quote.passengers or 1) - 1)))
    try:
        combined_parts = _combined_internal_parts(db, user, quote) if getattr(quote, "is_combined", False) else []
    except Exception:
        logging.getLogger(__name__).exception("Resumo interno combinado indisponível")
        combined_parts = []
    return templates.TemplateResponse(request, "calculations/result.html", context(request, user=user, quote=quote, group_id=link.group_id if link else None, inputs=inputs, breakdown=breakdown, segments=segments, commercial_meta=commercial_meta, group_children=group_children, art_operator=art_operator, combined_parts=combined_parts))


def _link_quote_to_group(db: Session, quote_id: int, group_id: int, position: int) -> None:
    """Liga a opção ao grupo sem quebrar quando sobrou um vínculo antigo.

    O SQLite reaproveita o número de uma opção excluída; se o vínculo dela
    ficou para trás, o INSERT dava "UNIQUE constraint failed:
    web_quote_option_index.quote_id". O vínculo antigo é descartado antes.
    """
    db.flush()
    qid = int(quote_id)
    for obj in list(db.identity_map.values()):
        if isinstance(obj, QuoteOptionIndex) and int(obj.quote_id or 0) == qid:
            db.expunge(obj)
    db.execute(delete(QuoteOptionIndex).where(QuoteOptionIndex.quote_id == qid))
    db.add(QuoteOptionIndex(quote_id=qid, group_id=int(group_id), position=int(position)))


def _combined_activity_text(quote_name: Any, scope_names: list, items: list, total_cost: float) -> str:
    """Texto do histórico ao juntar opções. Nunca pode impedir a combinação."""
    try:
        parts = []
        for k, item in enumerate(items):
            name = (scope_names[k] if k < len(scope_names) else "") or getattr(item, "scope_label", "") or "Opção"
            airline = getattr(getattr(item, "airline", None), "name", "") or getattr(item, "partner_airline", "") or "Companhia"
            parts.append(f"{name} ({airline} • R$ {float(getattr(item, 'total', 0) or 0):.2f})")
        detail = " + ".join(parts)
    except Exception:
        detail = " + ".join(str(x) for x in scope_names)
    return f"Opções combinadas na cotação {quote_name}: {detail} = R$ {float(total_cost or 0):.2f}."


# RESUMO_INTERNO_COMBINADO_20261208
# Opção combinada: dados de cada opção juntada para o resumo interno
# (companhia, tipo de cálculo, milhas, taxas, bagagens, custo, venda, trechos).
def _combined_part_label(scope_key: Any, fallback: Any) -> str:
    key = str(scope_key or "")
    if key == "outbound":
        return "IDA"
    if key == "return":
        return "VOLTA"
    match = re.match(r"^segment_(\d+)$", key)
    if match:
        return f"TRECHO {match.group(1)}"
    return str(fallback or "OPÇÃO").upper()


def _combined_internal_parts(db: Session, user, quote) -> list[dict[str, Any]]:
    comps = getattr(quote, "combined_components", None) or []
    parts: list[dict[str, Any]] = []
    for index, comp in enumerate(comps, start=1):
        if not isinstance(comp, dict):
            continue
        part: dict[str, Any] = {
            "index": index, "label": _combined_part_label(comp.get("scope_key"), comp.get("scope_label")),
            "airline": str(comp.get("airline") or "Companhia"), "method": "", "category": "", "values": {},
            "calc_mode": "", "bags": 0, "bag_unit": None, "bag_total": None,
            "cost": float(comp.get("cost") or 0), "sale": float(comp.get("sale") if comp.get("sale") is not None else (comp.get("cost") or 0)),
            "current_cost": None, "available": False, "skip_mode": str(comp.get("skip_mode") or ""),
            "passengers": int(quote.passengers or 1),
            "segments": [
                {"origin": str(sg.get("origin") or ""), "destination": str(sg.get("destination") or ""), "date": str(sg.get("date") or ""), "status": str(sg.get("status") or "")}
                for sg in (comp.get("segments") or []) if isinstance(sg, dict)
            ],
        }
        try:
            src = db.get(WebQuote, int(comp.get("quote_id") or 0))
        except Exception:
            src = None
        if src is not None and _quote_allowed(user, src):
            data = _quote_input_data(src)
            breakdown = _safe_json(src.breakdown_json, {})
            if not isinstance(breakdown, dict):
                breakdown = {}
            values: dict[str, Any] = {k: v for k, v in data.items() if not str(k).startswith("_") and isinstance(v, (str, int, float)) and not isinstance(v, bool)}
            meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
            for key in ("extra_bags_outbound", "extra_bags_return", "extra_bags_segments", "bag_price_scope", "extra_fees", "extra_name", "extra_value", "included_bags_per_passenger", "fare_brand", "valor_cheio_cia", "valor_ja_calculado"):
                if key in meta:
                    values[f"_meta_{key}"] = meta[key]
            skip_fin = data.get("_skip_financial") if isinstance(data.get("_skip_financial"), dict) else {}
            part.update({
                "available": True,
                "method": str(src.calculation_type.name or "") if src.calculation_type else ("Registro SKIP" if skip_fin.get("record_only") else ""),
                "category": str(src.airline.catalog_category or "") if src.airline else "",
                "values": values, "calc_mode": str(breakdown.get("modo") or ""), "bags": int(src.bags or 0),
                "bag_unit": float(breakdown["bagagem_unitaria"]) if breakdown.get("bagagem_unitaria") is not None else None,
                "bag_total": float(breakdown["valor_bagagens"]) if breakdown.get("valor_bagagens") is not None else None,
                "current_cost": round(float(src.total or 0), 2), "passengers": int(src.passengers or quote.passengers or 1),
            })
            if skip_fin.get("record_only"):
                scope = data.get("_scope") if isinstance(data.get("_scope"), dict) else {}
                part["skip_value"] = float(skip_fin.get("value") or 0)
                part["skip_commission"] = float(skip_fin.get("commission") or 0)
                part["skip_mode"] = part["skip_mode"] or str(scope.get("skip_mode") or "normal")
        parts.append(part)
    return parts


@router.post('/result/{quote_id}/observations')
async def save_result_observations(quote_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return JSONResponse({'ok': False, 'message': 'Não autenticado.'}, status_code=401)
    quote = db.get(WebQuote, quote_id)
    if not _quote_allowed(user, quote):
        return JSONResponse({'ok': False, 'message': 'Cotação não encontrada.'}, status_code=404)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not validate_csrf_token(request.session, str(payload.get('csrf_token') or '')):
        return JSONResponse({'ok': False, 'message': 'Sessão expirada.'}, status_code=403)
    note = str(payload.get('observations') or '').strip()
    if len(note) > 3000:
        return JSONResponse({'ok': False, 'message': 'Limite de 3.000 caracteres.'}, status_code=400)
    if quote.trip is None:
        quote.trip = QuoteTripDetail(notes=note)
    else:
        quote.trip.notes = note
    db.commit()
    return {'ok': True, 'observations': note}


@router.get("/history")
def history(
    request: Request,
    q: str = "",
    user_id: str = "",
    stage: str = "all",
    page: int = 1,
    sort: str = "modified_desc",
    date_field: str = "modified",
    date_from: str = "",
    date_to: str = "",
    tag: list[int] = Query(default=[]),
    db: Session = Depends(get_db),
):
    """Histórico paginado, filtrável e otimizado.

    - padrão: cotações modificadas recentemente ficam no topo;
    - permite ordenar por criação/cálculo ou modificação;
    - permite filtrar intervalo de datas por criação ou modificação;
    - pagina no banco antes de carregar cards pesados, evitando lag.
    """
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    page_size = 20
    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1

    q = q.strip()
    sort = str(sort or "modified_desc").strip().lower()
    if sort not in {"modified_desc", "created_desc", "modified_asc", "created_asc"}:
        sort = "modified_desc"
    date_field = str(date_field or "modified").strip().lower()
    if date_field not in {"created", "modified"}:
        date_field = "modified"

    date_from = str(date_from or "").strip()
    date_to = str(date_to or "").strip()

    def _parse_filter_date(value: str) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return None

    start_date = _parse_filter_date(date_from)
    end_date = _parse_filter_date(date_to)
    end_exclusive = (end_date + timedelta(days=1)) if end_date else None

    # Etiquetas: carregadas primeiro (também cria as tabelas na 1ª vez).
    # Se algo falhar, o histórico continua funcionando sem o filtro.
    try:
        all_tags = list_tags(db, user, with_usage=True, kind="cotacao")
        tags_ready = True
    except Exception as exc:
        db.rollback()
        logger.warning("Etiquetas indisponíveis no histórico: %s", exc)
        all_tags, tags_ready = [], False
    valid_tag_ids = {item["id"] for item in all_tags}
    selected_tag_ids = [tag_id for tag_id in dict.fromkeys(tag or []) if tag_id in valid_tag_ids][:10]

    group_filter = QuoteGroup.company_id == user.company_id if user.company_id else QuoteGroup.user_id == user.id
    group_conditions = [group_filter]
    # Filtrar sempre depois de restringir por empresa; não confiar no id do usuário da URL.
    # Select "Todos" envia string vazia; não permitir erro HTTP 422.
    raw_user_id = str(user_id or "").strip().lower()
    requested_user_id = int(raw_user_id) if raw_user_id.isdecimal() else None
    history_team_users = _team_users(db, user)  # uma consulta só (filtro + select da tela)
    team_ids = {member.id for member in history_team_users} | {user.id}
    chosen_user_id = requested_user_id if requested_user_id in team_ids else None
    stage = stage if stage in {"all", "cadastradas", "calculadas", "lancadas"} else "all"
    if chosen_user_id is not None:
        group_conditions.append(QuoteGroup.user_id == chosen_user_id)
    if stage == "calculadas":
        group_conditions.append(QuoteGroup.id.in_(select(QuoteOptionIndex.group_id)))
    elif stage == "lancadas":
        group_conditions.append(QuoteGroup.id.in_(select(AcceptedQuote.group_id)))
    elif stage == "cadastradas":
        group_conditions.append(QuoteGroup.id.notin_(select(QuoteOptionIndex.group_id)))
    if q:
        pattern = f"%{q}%"
        group_search = [
            QuoteGroup.quote_name.ilike(pattern),
            QuoteGroup.origin.ilike(pattern),
            QuoteGroup.destination.ilike(pattern),
        ]
        if tags_ready:
            group_search.append(QuoteGroup.id.in_(targets_matching_tag_text(user, "group", q)))
        group_conditions.append(or_(*group_search))
    if selected_tag_ids:
        group_conditions.append(QuoteGroup.id.in_(targets_with_all_tags("group", selected_tag_ids)))

    group_filter_date_expr = QuoteGroup.updated_at if date_field == "modified" else QuoteGroup.created_at
    if start_date:
        group_conditions.append(group_filter_date_expr >= start_date)
    if end_exclusive:
        group_conditions.append(group_filter_date_expr < end_exclusive)

    linked_ids = select(QuoteOptionIndex.quote_id)
    access_filter = WebQuote.company_id == user.company_id if user.company_id else WebQuote.user_id == user.id
    legacy_conditions = [access_filter, WebQuote.id.notin_(linked_ids)]
    if chosen_user_id is not None:
        legacy_conditions.append(WebQuote.user_id == chosen_user_id)
    if stage == "lancadas":
        legacy_conditions.append(WebQuote.id.in_(select(AcceptedQuote.quote_id).where(AcceptedQuote.quote_id.is_not(None))))
    elif stage == "cadastradas":
        legacy_conditions.append(False)
    if q:
        pattern = f"%{q}%"
        legacy_search = [
            WebQuote.quote_name.ilike(pattern),
            WebQuote.origin.ilike(pattern),
            WebQuote.destination.ilike(pattern),
        ]
        if tags_ready:
            legacy_search.append(WebQuote.id.in_(targets_matching_tag_text(user, "quote", q)))
        legacy_conditions.append(or_(*legacy_search))
    if selected_tag_ids:
        legacy_conditions.append(WebQuote.id.in_(targets_with_all_tags("quote", selected_tag_ids)))

    legacy_modified_expr = func.coalesce(QuoteCommercial.updated_at, WebQuote.created_at)
    legacy_filter_date_expr = legacy_modified_expr if date_field == "modified" else WebQuote.created_at
    if start_date:
        legacy_conditions.append(legacy_filter_date_expr >= start_date)
    if end_exclusive:
        legacy_conditions.append(legacy_filter_date_expr < end_exclusive)

    # Contagens baratas no banco. Não carrega todos os objetos para descobrir
    # quantas páginas existem.
    group_count = int(db.scalar(
        select(func.count(QuoteGroup.id)).select_from(QuoteGroup).where(*group_conditions)
    ) or 0)
    legacy_count = int(db.scalar(
        select(func.count(WebQuote.id))
        .select_from(WebQuote)
        .outerjoin(QuoteCommercial, QuoteCommercial.quote_id == WebQuote.id)
        .where(*legacy_conditions)
    ) or 0)

    total_items = group_count + legacy_count
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    page = min(page, total_pages)
    offset = (page - 1) * page_size
    fetch_limit = max(page_size, page * page_size)

    created_sort = sort.startswith("created")
    newest_first = sort.endswith("desc")

    group_sort_expr = QuoteGroup.created_at if created_sort else QuoteGroup.updated_at
    group_order = desc(group_sort_expr) if newest_first else group_sort_expr.asc()
    group_rows = db.execute(
        select(QuoteGroup.id, QuoteGroup.created_at, QuoteGroup.updated_at)
        .where(*group_conditions)
        .order_by(group_order, desc(QuoteGroup.id) if newest_first else QuoteGroup.id.asc())
        .limit(fetch_limit)
    ).all()

    legacy_sort_expr = WebQuote.created_at if created_sort else legacy_modified_expr
    legacy_order = desc(legacy_sort_expr) if newest_first else legacy_sort_expr.asc()
    legacy_rows = db.execute(
        select(
            WebQuote.id,
            WebQuote.created_at,
            legacy_modified_expr.label("modified_at"),
        )
        .select_from(WebQuote)
        .outerjoin(QuoteCommercial, QuoteCommercial.quote_id == WebQuote.id)
        .where(*legacy_conditions)
        .order_by(legacy_order, desc(WebQuote.id) if newest_first else WebQuote.id.asc())
        .limit(fetch_limit)
    ).all()

    minimum_date = datetime.min
    timeline: list[tuple[datetime, int, str, int]] = []
    for row in group_rows:
        sort_at = (row.created_at if created_sort else row.updated_at) or row.created_at or minimum_date
        timeline.append((sort_at, int(row.id or 0), "group", int(row.id)))
    for row in legacy_rows:
        sort_at = (row.created_at if created_sort else row.modified_at) or row.created_at or minimum_date
        timeline.append((sort_at, int(row.id or 0), "legacy", int(row.id)))

    timeline.sort(key=lambda item: (item[0], item[1]), reverse=newest_first)
    page_entries = timeline[offset:offset + page_size]

    selected_group_ids = [item[3] for item in page_entries if item[2] == "group"]
    selected_legacy_ids = [item[3] for item in page_entries if item[2] == "legacy"]

    groups_by_id: dict[int, QuoteGroup] = {}
    if selected_group_ids:
        loaded_groups = db.scalars(
            select(QuoteGroup)
            .where(QuoteGroup.id.in_(selected_group_ids), group_filter)
            .options(
                selectinload(QuoteGroup.trip),
                selectinload(QuoteGroup.user).selectinload(WebUser.profile),
                selectinload(QuoteGroup.assigned_user).selectinload(WebUser.profile),
            )
        ).all()
        groups_by_id = {item.id: item for item in loaded_groups}

    legacy_by_id: dict[int, WebQuote] = {}
    if selected_legacy_ids:
        loaded_legacy = db.scalars(
            select(WebQuote)
            .where(WebQuote.id.in_(selected_legacy_ids), access_filter)
            .options(
                selectinload(WebQuote.airline),
                selectinload(WebQuote.calculation_type),
                selectinload(WebQuote.trip),
                selectinload(WebQuote.commercial),
                selectinload(WebQuote.user),
            )
        ).all()
        legacy_by_id = {item.id: item for item in loaded_legacy}

    # Cards da página são carregados em lote, eliminando N+1.
    page_groups = [groups_by_id[gid] for gid in selected_group_ids if gid in groups_by_id]

    try:
        group_cards_batch = _history_group_cards_batch(db, user, page_groups)
    except Exception:
        logger.exception("Falha no lote de cartões do histórico; tentando carregar os grupos isoladamente")
        try:
            db.rollback()
        except Exception:
            pass
        group_cards_batch = {item.id: _safe_history_group_card(db, user, item) for item in page_groups}
        for item in group_cards_batch.values():
            item["load_error"] = True

    history_entries: list[dict[str, Any]] = []
    history_load_errors = 0
    for sort_at, _sort_id, kind, item_id in page_entries:
        if kind == "group":
            card = group_cards_batch.get(item_id)
            if card is None:
                continue
            history_load_errors += 1 if card.get("load_error") else 0
            history_entries.append({"kind": "group", "card": card, "sort_at": sort_at})
        else:
            quote = legacy_by_id.get(item_id)
            if quote is None:
                continue
            history_entries.append({"kind": "legacy", "quote": _decorate_quote_scope(quote), "sort_at": sort_at})

    # Etiquetas dos cards da página (uma consulta por tipo, sem N+1).
    if tags_ready:
        try:
            group_tag_map = tags_for_targets(db, user, "group", [e["card"]["group"].id for e in history_entries if e["kind"] == "group"])
            quote_tag_map = tags_for_targets(db, user, "quote", [e["quote"].id for e in history_entries if e["kind"] == "legacy"])
        except Exception as exc:
            db.rollback()
            logger.warning("Falha ao carregar etiquetas dos cards: %s", exc)
            group_tag_map, quote_tag_map = {}, {}
        for entry in history_entries:
            if entry["kind"] == "group":
                entry["tags"] = group_tag_map.get(entry["card"]["group"].id, [])
            else:
                entry["tags"] = quote_tag_map.get(entry["quote"].id, [])

    group_cards = [item["card"] for item in history_entries if item["kind"] == "group"]
    legacy_quotes = [item["quote"] for item in history_entries if item["kind"] == "legacy"]

    return templates.TemplateResponse(
        request,
        "calculations/history.html",
        context(
            request,
            user=user,
            history_entries=history_entries,
            group_cards=group_cards,
            legacy_quotes=legacy_quotes,
            search_query=q,
            history_load_errors=history_load_errors,
            team_users=history_team_users,
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
            has_previous=page > 1,
            has_next=page < total_pages,
            history_user_id=chosen_user_id,
            history_stage=stage,
            history_sort=sort,
            history_date_field=date_field,
            history_date_from=date_from,
            history_date_to=date_to,
            all_tags=all_tags,
            tags_ready=tags_ready,
            selected_tag_ids=selected_tag_ids,
            tag_query="".join(f"&tag={tag_id}" for tag_id in selected_tag_ids),
        ),
    )





@router.post("/option/{quote_id}/flight-choice")
async def save_flight_choice(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """Destaca só uma alternativa do sentido escolhido, sem alterar cálculo nem reservas.

    Persiste a preferência no JSON existente. Nunca substitui outras chaves
    de input_json, inclusive dados de versões antigas e campos desconhecidos.
    """
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "message": "Faça login novamente."}, status_code=401)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "message": "Sessão expirada. Atualize a página."}, status_code=403)
    quote = db.get(WebQuote, quote_id)
    if not _quote_allowed(user, quote):
        return JSONResponse({"ok": False, "message": "Cotação não encontrada."}, status_code=404)
    try:
        chosen_index = int(str(form.get("option_index") or ""))
    except (ValueError, TypeError):
        return JSONResponse({"ok": False, "message": "Alternativa inválida."}, status_code=422)
    segment_key = str(form.get("segment_key") or "").strip()[:80]
    data = _quote_input_data(quote)
    choices = data.get("_flight_details")
    if not isinstance(choices, list) or not 0 <= chosen_index < len(choices) or chosen_index >= 20:
        return JSONResponse({"ok": False, "message": "Essa alternativa não está salva no cálculo."}, status_code=422)
    chosen = choices[chosen_index]
    if not isinstance(chosen, dict) or not segment_key or str(chosen.get("segment_key") or chosen.get("kind") or "").strip() != segment_key:
        return JSONResponse({"ok": False, "message": "Alternativa ou sentido divergente."}, status_code=422)
    scope = _fallback_scope_data(quote, data)
    segments = scope.get("segments") if isinstance(scope.get("segments"), list) else []
    normalized = _normalize_flight_details(choices, segments, str(scope.get("key") or "one_way"))
    if not any(row.get("_source_index") == chosen_index and row.get("segment_key") == segment_key for row in normalized):
        return JSONResponse({"ok": False, "message": "Horário incompleto ou indisponível. Edite o cálculo."}, status_code=422)
    # Alterar somente preferred, sem normalizar ou sobrescrever quaisquer
    # paradas, fusos, dados financeiros e campos legados.
    for index, row in enumerate(choices):
        if isinstance(row, dict) and str(row.get("segment_key") or row.get("kind") or "").strip() == segment_key:
            row["preferred"] = index == chosen_index
    quote.input_json = json.dumps(data, ensure_ascii=False)
    db.commit()
    return JSONResponse({"ok": True, "selected_index": chosen_index, "segment_key": segment_key})

@router.post("/option/{quote_id}/delete")
async def delete_option(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """Exclui somente uma opção/voo calculado, preservando a cotação principal."""
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    quote = db.get(WebQuote, quote_id)
    link = db.get(QuoteOptionIndex, quote_id)
    if not _quote_allowed(user, quote) or link is None:
        flash(request, "Opção calculada não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    group = db.get(QuoteGroup, link.group_id)
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    # Se a opção já virou reserva/voo operacional, preserva a reserva e apenas
    # solta a referência para que o histórico aceito não seja apagado junto.
    accepted = db.get(AcceptedQuote, group.id)
    if accepted is not None and accepted.quote_id == quote_id:
        accepted.quote_id = None
    flight = db.get(FlightRegistry, group.id)
    if flight is not None and flight.quote_id == quote_id:
        flight.quote_id = None

    db.delete(link)
    db.delete(quote)
    group.updated_at = datetime.utcnow()
    try:
        record_quote_activity(
            db,
            actor=user,
            group=group,
            message_text=f"Opção/voo calculado #{quote_id} excluído sem apagar a cotação principal.",
            event="option_deleted",
        )
    except Exception:
        pass
    db.commit()
    flash(request, "Opção de voo/cálculo excluída. A cotação principal e as demais opções foram preservadas.", "success")
    return RedirectResponse("/calculations/history", status_code=303)


def _commercial_number(raw: Any) -> float:
    text_value = str(raw or "").strip().replace("R$", "").replace(" ", "")
    if not text_value:
        return 0.0
    if "," in text_value and "." in text_value:
        if text_value.rfind(",") > text_value.rfind("."):
            text_value = text_value.replace(".", "").replace(",", ".")
        else:
            text_value = text_value.replace(",", "")
    elif "," in text_value:
        text_value = text_value.replace(",", ".")
    try:
        return float(text_value)
    except (TypeError, ValueError):
        return 0.0


# Catálogo de maquininhas compartilhado por empresa. Usa as preferências já
# existentes dos usuários da empresa (sem exigir migração do banco em produção).
MERCADO_PAGO_FEES = {"1": 3.29, "2": 2.08, "3": 2.75, "4": 3.48, "5": 4.15,
    "6": 5.01, "7": 5.82, "8": 6.54, "9": 7.19, "10": 7.86, "11": 8.48,
    "12": 9.21, "13": 12.89, "14": 13.63, "15": 14.26,
    "16": 15.06, "17": 15.75, "18": 16.45}


def _machine_team(db: Session, user: WebUser) -> list[WebUser]:
    if user.company_id is None:
        return [user]
    members = list(db.scalars(
        select(WebUser).where(WebUser.company_id == user.company_id)
        .order_by(WebUser.is_owner.desc(), WebUser.id.asc())
    ).all())
    return members or [user]


def _machine_settings(member: WebUser) -> dict:
    try:
        data = json.loads(member.preference.settings_json or '{}') if member.preference else {}
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError, AttributeError):
        return {}


def _machine_tables(user: WebUser, db: Session) -> list[dict]:
    # Em instalações antigas, tabelas eram salvas individualmente. Prioriza o
    # catálogo do dono; enquanto não existir, aproveita o cadastro mais recente
    # entre os integrantes da mesma empresa. Depois do primeiro salvamento,
    # todos passam a ter exatamente o mesmo catálogo.
    team = _machine_team(db, user)
    for member in team:
        entries = _machine_settings(member).get('machine_fee_tables')
        if isinstance(entries, list) and entries:
            return entries
    return [{"name": "Mercado Pago", "rates": MERCADO_PAGO_FEES.copy(),
             "fixed": {"1-6": 2.75, "7-12": 2.99, "13-18": 2.89}}]


@router.get('/machine-fees')
def list_machine_fee_tables(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    return {"ok": True, "tables": _machine_tables(user, db)}


@router.post('/machine-fees')
async def update_machine_fee_tables(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    try:
        data = await request.json()
    except (ValueError, TypeError):
        data = {}
    if not validate_csrf_token(request.session, str(data.get('csrf_token') or '')):
        return JSONResponse({"ok": False, "message": "Sessão expirada."}, status_code=403)
    proposed = data.get('tables')
    if not isinstance(proposed, list) or not 1 <= len(proposed) <= 20:
        return JSONResponse({"ok": False, "message": "Cadastre de 1 a 20 tabelas."}, status_code=400)
    cleaned = []
    seen = set()
    for entry in proposed:
        if not isinstance(entry, dict):
            return JSONResponse({"ok": False, "message": "Tabela inválida."}, status_code=400)
        name = ' '.join(str(entry.get('name') or '').split())[:48]
        if not name or name.casefold() in seen:
            return JSONResponse({"ok": False, "message": "Informe nomes diferentes para as máquinas."}, status_code=400)
        seen.add(name.casefold())
        rates = entry.get('rates')
        if not isinstance(rates, dict):
            return JSONResponse({"ok": False, "message": "Preencha as taxas de parcelamento."}, status_code=400)
        valid_rates = {}
        for key, value in rates.items():
            if not str(key).isdigit() or not 1 <= int(key) <= 24:
                return JSONResponse({"ok": False, "message": "Parcelas permitidas: 1 a 24."}, status_code=400)
            try:
                value = float(value)
            except (ValueError, TypeError):
                return JSONResponse({"ok": False, "message": "Taxa inválida."}, status_code=400)
            if not 0 <= value < 60 or value != value:
                return JSONResponse({"ok": False, "message": "A taxa deve ficar entre 0 e 60%."}, status_code=400)
            valid_rates[str(int(key))] = round(value, 4)
        if not valid_rates:
            return JSONResponse({"ok": False, "message": "Cadastre uma taxa para cada tabela."}, status_code=400)
        # Taxa fixa por faixa de parcelas (1-6, 7-12, 13-18). Antes era descartada
        # ao salvar e a tabela voltava com os valores padrão.
        valid_fixed = {}
        fixed = entry.get('fixed')
        if isinstance(fixed, dict):
            for band, value in fixed.items():
                if not re.fullmatch(r"\d{1,2}-\d{1,2}", str(band)):
                    continue
                try:
                    value = float(value)
                except (ValueError, TypeError):
                    continue
                if 0 <= value < 60 and value == value:
                    valid_fixed[str(band)] = round(value, 4)
        table = {"name": name, "rates": valid_rates}
        if valid_fixed:
            table["fixed"] = valid_fixed
        # Imagem opcional da máquina (já reduzida no navegador). Só imagem
        # embutida PNG/JPEG/WEBP e pequena; qualquer outra coisa é ignorada.
        logo = str(entry.get("logo") or "")
        if logo and len(logo) <= 70000 and re.fullmatch(r"data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+", logo):
            table["logo"] = logo
        cleaned.append(table)
    # O catálogo é da empresa, não do navegador ou agente. A gravação é feita
    # para todos os integrantes na mesma transação; novos usuários consultam o
    # cadastro do dono/primeiro integrante pela rotina _machine_tables.
    for member in _machine_team(db, user):
        preference = member.preference
        if preference is None:
            preference = UserPreference(user_id=member.id)
            member.preference = preference
            db.add(preference)
        settings = _machine_settings(member)
        settings['machine_fee_tables'] = cleaned
        preference.settings_json = json.dumps(settings, ensure_ascii=False)
    db.commit()
    return {"ok": True, "tables": cleaned}


@router.post("/option/{quote_id}/machine")
async def save_option_machine(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """Troca só a maquininha (tabela de juros) da cotação.

    Usado pelo seletor da tela de mensagem; mantém sincronizado com "Editar lucro".
    """
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    try:
        data = await request.json()
    except (ValueError, TypeError):
        data = {}
    if not validate_csrf_token(request.session, str(data.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "message": "Sessão expirada. Atualize a página."}, status_code=403)
    quote = db.scalar(select(WebQuote).where(WebQuote.id == quote_id).options(selectinload(WebQuote.commercial)))
    if not _quote_allowed(user, quote):
        return JSONResponse({"ok": False, "message": "Cotação não encontrada."}, status_code=404)
    name = " ".join(str(data.get("machine_name") or "").split())[:48]
    if name and name.casefold() not in {str(t.get("name") or "").casefold() for t in _machine_tables(user, db)}:
        return JSONResponse({"ok": False, "message": "Maquininha não encontrada."}, status_code=400)
    commercial = quote.commercial or QuoteCommercial(quote_id=quote.id)
    meta = _safe_json(commercial.observations, {})
    if not isinstance(meta, dict):
        meta = {}
    meta["machine_name"] = name
    commercial.observations = json.dumps(meta, ensure_ascii=False)
    db.add(commercial)
    db.commit()
    return {"ok": True, "machine_name": name}


@router.post("/option/{quote_id}/payment-alt")
async def save_option_payment_alt(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """OUTRA_FORMA_PAGAMENTO_20261221: 2ª condição de pagamento mostrada ao lado na
    tela da mensagem (maquininha, entrada no Pix, à vista, sem juros e com juros)."""
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    try:
        data = await request.json()
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict) or not validate_csrf_token(request.session, str(data.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "message": "Sessão expirada. Atualize a página."}, status_code=403)
    quote = db.scalar(select(WebQuote).where(WebQuote.id == quote_id).options(selectinload(WebQuote.commercial)))
    if not _quote_allowed(user, quote):
        return JSONResponse({"ok": False, "message": "Cotação não encontrada."}, status_code=404)
    machine = " ".join(str(data.get("machine_name") or "").split())[:80]
    if machine and machine.casefold() not in {str(t.get("name") or "").casefold() for t in _machine_tables(user, db)}:
        return JSONResponse({"ok": False, "message": "Maquininha não encontrada."}, status_code=400)

    def _int(key: str, default: int) -> int:
        try:
            return max(2, min(15, int(float(data.get(key) or default))))
        except (TypeError, ValueError):
            return default

    def _money(key: str) -> float:
        try:
            return round(max(0.0, float(data.get(key) or 0)), 2)
        except (TypeError, ValueError):
            return 0.0

    alt = {
        "enabled": bool(data.get("enabled", True)),
        "interest_total_calc": _money("interest_total_calc"),
        "machine_name": machine,
        "entry_amount": _money("entry_amount"),
        "show_cash": bool(data.get("show_cash")),
        "show_free": bool(data.get("show_free")),
        "free_n": _int("free_n", 3),
        "show_interest": bool(data.get("show_interest")),
        "interest_n": _int("interest_n", 12),
        "interest_total": _money("interest_total"),
    }
    commercial = quote.commercial or QuoteCommercial(quote_id=quote.id)
    meta = _safe_json(commercial.observations, {})
    if not isinstance(meta, dict):
        meta = {}
    meta["payment_alt"] = alt
    commercial.observations = json.dumps(meta, ensure_ascii=False)
    db.add(commercial)
    db.commit()
    return {"ok": True, "payment_alt": alt}


@router.post("/option/{quote_id}/payment-options")
async def save_option_payment_options(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """FORMAS_PAGAMENTO_MENSAGEM_20261221: salva as "outras formas de pagamento"
    alteradas na tela da mensagem (maquininha, vezes e total de cada uma)."""
    from ..web import payment_options as _payment_options
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    try:
        data = await request.json()
    except (ValueError, TypeError):
        data = {}
    if not validate_csrf_token(request.session, str(data.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "message": "Sessão expirada. Atualize a página."}, status_code=403)
    quote = db.scalar(select(WebQuote).where(WebQuote.id == quote_id).options(selectinload(WebQuote.commercial)))
    if not _quote_allowed(user, quote):
        return JSONResponse({"ok": False, "message": "Cotação não encontrada."}, status_code=404)
    options = _payment_options(data.get("payment_options") if isinstance(data.get("payment_options"), list) else [])
    known = {str(t.get("name") or "").casefold() for t in _machine_tables(user, db)}
    for opt in options:
        if opt.get("machine_name") and opt["machine_name"].casefold() not in known:
            return JSONResponse({"ok": False, "message": "Maquininha não encontrada."}, status_code=400)
    commercial = quote.commercial or QuoteCommercial(quote_id=quote.id)
    meta = _safe_json(commercial.observations, {})
    if not isinstance(meta, dict):
        meta = {}
    if options:
        meta["payment_options"] = options
    else:
        meta.pop("payment_options", None)
    commercial.observations = json.dumps(meta, ensure_ascii=False)
    db.add(commercial)
    db.commit()
    return {"ok": True, "payment_options": options}


@router.post("/option/{quote_id}/entry")
async def save_option_pix_entry(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """Sincroniza a entrada Pix da mensagem com o editor de lucro e a reserva."""
    user = current_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "message": "Faça login."}, status_code=401)
    try:
        data = await request.json()
    except (ValueError, TypeError):
        data = {}
    if not validate_csrf_token(request.session, str(data.get("csrf_token") or "")):
        return JSONResponse({"ok": False, "message": "Sessão expirada."}, status_code=403)
    quote = db.scalar(select(WebQuote).where(WebQuote.id == quote_id).options(selectinload(WebQuote.commercial)))
    if not _quote_allowed(user, quote):
        return JSONResponse({"ok": False, "message": "Cotação não encontrada."}, status_code=404)
    commercial = quote.commercial
    if commercial is None or commercial.profit_value is None:
        return JSONResponse({"ok": False, "message": "Defina primeiro o lucro da cotação."}, status_code=409)
    value = _commercial_number(data.get("entry_amount"))
    if not 0 <= value <= 1000000000 or value != value:
        return JSONResponse({"ok": False, "message": "Entrada Pix inválida."}, status_code=400)
    sale = round(float(commercial.sale_value or (float(quote.total or 0) + float(commercial.profit_value or 0))), 2)
    meta = _safe_json(commercial.observations, {})
    if not isinstance(meta, dict):
        meta = {}
    old_entry = round(max(0.0, float(meta.get("entry_amount") or 0)), 2)
    entry = round(min(max(0.0, sale), value), 2)
    old_basis = max(0.0, sale - old_entry)
    basis = max(0.0, sale - entry)
    previous_difference = max(0.0, float(commercial.card_difference_value or 0))
    # Mantém a condição/taxa proporcional dos juros já cadastrados, mas passa a
    # financiar apenas o saldo restante depois da entrada.
    ratio = previous_difference / old_basis if old_basis > 0 else 0.0
    installments = max(1, int(commercial.card_installments or 1))
    mode = commercial.card_interest_mode or "cash"
    difference = round(basis * ratio, 2) if mode == "with_interest" and installments > 1 else 0.0
    card_total = round(basis + difference, 2)
    commercial.card_total_value = card_total
    commercial.card_difference_value = difference
    commercial.card_installment_value = round(card_total / installments, 2)
    meta["entry_amount"] = entry
    commercial.observations = json.dumps(meta, ensure_ascii=False)
    accepted = db.scalar(select(AcceptedQuote).where(AcceptedQuote.quote_id == quote.id))
    if accepted is not None:
        accepted_data = _safe_json(accepted.extra_json, {})
        if not isinstance(accepted_data, dict):
            accepted_data = {}
        offer = accepted_data.get("commercial_offer")
        if isinstance(offer, dict):
            offer.update({"entry_amount": entry, "card_total_value": card_total,
                          "card_difference_value": difference,
                          "card_installment_value": commercial.card_installment_value})
            accepted.extra_json = json.dumps(accepted_data, ensure_ascii=False)
    db.commit()
    return {"ok": True, "entry_amount": entry, "card_total_value": card_total,
            "card_difference_value": difference, "card_installments": installments,
            "card_interest_mode": mode, "card_installment_value": commercial.card_installment_value}


@router.post("/option/{quote_id}/profit")
async def save_option_profit(
    quote_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Salva custo, lucro, margem e condição de pagamento.

    Regras:
    - venda à vista = custo + lucro
    - lucro em R$ gera a margem %
    - margem % gera o lucro em R$
    - total cartão = venda à vista + juros
    - alterar total calcula juros
    - alterar juros calcula total
    - remover lucro equivale a zerar tudo
    """

    user = current_user(request, db)

    if user is None:
        return RedirectResponse("/login", status_code=303)

    form = await request.form()

    wants_json = (
        str(request.headers.get("x-requested-with") or "").lower()
        == "xmlhttprequest"
    )

    return_to = str(
        form.get("return_to") or "/calculations/history"
    ).strip()

    if not return_to.startswith("/") or return_to.startswith("//") or "\\" in return_to or any(ord(ch) < 32 for ch in return_to):
        return_to = "/calculations/history"

    # ---------------------------------------------------------
    # CSRF
    # ---------------------------------------------------------

    if not validate_csrf_token(
        request.session,
        str(form.get("csrf_token") or ""),
    ):
        if wants_json:
            return JSONResponse(
                {
                    "ok": False,
                    "message": "Sessão expirada. Atualize a página e tente novamente.",
                },
                status_code=400,
            )

        flash(request, "Sessão expirada.", "error")

        return RedirectResponse(
            return_to,
            status_code=303,
        )

    try:

        # -----------------------------------------------------
        # COTAÇÃO
        # -----------------------------------------------------

        quote = db.scalar(
            select(WebQuote)
            .where(WebQuote.id == quote_id)
            .options(
                selectinload(WebQuote.commercial)
            )
        )

        if not _quote_allowed(user, quote):

            if wants_json:
                return JSONResponse(
                    {
                        "ok": False,
                        "message": "Cotação não encontrada.",
                    },
                    status_code=404,
                )

            flash(
                request,
                "Cotação não encontrada.",
                "error",
            )

            return RedirectResponse(
                "/calculations/history",
                status_code=303,
            )

        # -----------------------------------------------------
        # CUSTO
        # -----------------------------------------------------

        cost = round(
            max(
                0.0,
                float(quote.total or 0.0),
            ),
            2,
        )

        # -----------------------------------------------------
        # LUCRO
        # -----------------------------------------------------

        raw_profit_value = str(
            form.get("profit_value") or ""
        ).strip()

        raw_profit_percent = str(
            form.get("profit_percent") or ""
        ).strip()

        action = str(
            form.get("commercial_action") or "save"
        ).strip().lower()

        profit_value = max(
            0.0,
            _commercial_number(raw_profit_value),
        )

        profit_percent = max(
            0.0,
            _commercial_number(raw_profit_percent),
        )

        profit_source = str(
            form.get("profit_source") or "value"
        ).strip().lower()

        if profit_source == "percent":

            profit_value = (
                cost * profit_percent / 100
                if cost > 0
                else 0
            )

        else:

            profit_percent = (
                profit_value / cost * 100
                if cost > 0
                else 0
            )

        profit_value = round(
            profit_value,
            2,
        )

        profit_percent = round(
            profit_percent,
            4,
        )

        anchor_value = round(max(0, _commercial_number(form.get("anchor_value"))), 2)
        # FORMAS_PAGAMENTO_20261217: opções extras de pagamento para o cliente.
        try:
            from ..web import payment_options as _payment_options
            payment_options_saved = _payment_options(json.loads(str(form.get("payment_options_json") or "[]")))
        except (ValueError, TypeError):
            payment_options_saved = []
        if anchor_value > 1000000000:
            raise ValueError("Valor de comparação muito elevado.")
        machine_name = str(form.get("machine_name") or "")[:48].strip()

        # REMOVER = exatamente o mesmo que lucro zero

        remove_commercial = (
            action == "remove"
            or (
                profit_value <= 0
                and profit_percent <= 0
            )
        )

        # -----------------------------------------------------
        # CARTÃO
        # -----------------------------------------------------

        try:
            installments = int(
                _commercial_number(
                    form.get("card_installments")
                )
                or 1
            )
        except Exception:
            installments = 1

        installments = max(
            1,
            min(
                24,
                installments,
            ),
        )

        card_mode = str(
            form.get("card_interest_mode")
            or "cash"
        ).strip().lower()

        if card_mode not in {
            "cash",
            "no_interest",
            "with_interest",
        }:
            card_mode = "cash"

        cash_sale = round(
            cost + profit_value,
            2,
        )

        # Entrada Pix/dinheiro: reduz o saldo a cobrar no cartão.
        # Persistida em observations JSON, sem migração do banco Neon.
        entry_amount = round(max(0.0, min(cash_sale,
            _commercial_number(form.get("entry_amount")))), 2)
        card_basis = round(cash_sale - entry_amount, 2)

        entered_total = max(
            0.0,
            _commercial_number(
                form.get("card_total_value")
            ),
        )

        entered_difference = max(
            0.0,
            _commercial_number(
                form.get("card_difference_value")
            ),
        )

        card_value_source = str(
            form.get("card_value_source")
            or "total"
        ).strip().lower()

        # Inicializamos SEMPRE.
        # Isso evita variável inexistente ao remover lucro.

        card_total = cash_sale
        difference = 0.0

        # -----------------------------------------------------
        # RELAÇÃO:
        #
        # TOTAL CARTÃO = VENDA À VISTA - ENTRADA + JUROS
        # -----------------------------------------------------

        if remove_commercial:

            installments = 1
            card_mode = "cash"
            card_total = cost
            difference = 0.0

        elif card_mode == "cash":

            installments = 1
            card_total = card_basis
            difference = 0.0

        elif card_value_source == "difference":

            difference = round(
                entered_difference,
                2,
            )

            card_total = round(
                card_basis + difference,
                2,
            )

            card_mode = (
                "with_interest"
                if difference > 0
                else "no_interest"
            )

        else:

            card_total = round(
                max(
                    card_basis,
                    entered_total or card_basis,
                ),
                2,
            )

            difference = round(
                max(
                    0,
                    card_total - card_basis,
                ),
                2,
            )

            card_mode = (
                "with_interest"
                if difference > 0
                else "no_interest"
            )

        difference_percent = (
            difference / card_basis * 100
            if card_basis > 0
            else 0
        )

        difference_percent = round(
            difference_percent,
            4,
        )

        # -----------------------------------------------------
        # ENVIADA AO CLIENTE
        # -----------------------------------------------------

        sent_to_client = str(
            form.get("sent_to_client") or ""
        ).lower() in {
            "1",
            "true",
            "on",
            "yes",
        }

        apply_all = str(
            form.get("apply_all") or ""
        ).lower() in {
            "1",
            "true",
            "on",
            "yes",
        }

        # -----------------------------------------------------
        # OPÇÕES QUE RECEBERÃO A MARGEM
        # -----------------------------------------------------

        targets = [quote]

        link = db.get(
            QuoteOptionIndex,
            quote.id,
        )

        if apply_all and link is not None:

            links = list(
                db.scalars(
                    select(QuoteOptionIndex)
                    .where(
                        QuoteOptionIndex.group_id
                        == link.group_id
                    )
                    .order_by(
                        QuoteOptionIndex.position
                    )
                ).all()
            )

            quote_ids = [
                item.quote_id
                for item in links
            ]

            if user.company_id:

                access_filter = (
                    WebQuote.company_id
                    == user.company_id
                )

            else:

                access_filter = (
                    WebQuote.user_id
                    == user.id
                )

            targets = list(
                db.scalars(
                    select(WebQuote)
                    .where(
                        WebQuote.id.in_(
                            quote_ids
                        ),
                        access_filter,
                    )
                    .options(
                        selectinload(
                            WebQuote.commercial
                        )
                    )
                ).all()
            )

        response_items = []

        now = datetime.utcnow()

        # -----------------------------------------------------
        # SALVAR
        # -----------------------------------------------------

        for target in targets:

            target_cost = round(
                max(
                    0.0,
                    float(
                        target.total or 0.0
                    ),
                ),
                2,
            )

            # SEMPRE inicializados

            target_profit = 0.0
            target_sale = target_cost
            target_difference = 0.0
            target_card_total = target_cost

            commercial = (
                target.commercial
                or QuoteCommercial(
                    quote_id=target.id
                )
            )

            if target.commercial is None:
                db.add(commercial)

            # -------------------------------------------------
            # REMOVER
            # -------------------------------------------------

            if remove_commercial:

                commercial.cost_basis = None
                commercial.profit_value = None
                commercial.profit_percent = None
                commercial.sale_value = None

                commercial.sent_to_client_at = None

                commercial.card_installments = 1
                commercial.card_interest_mode = "cash"

                commercial.card_total_value = None
                commercial.card_installment_value = None
                commercial.card_difference_value = None
                previous_meta = _safe_json(commercial.observations, {})
                if isinstance(previous_meta, dict):
                    previous_meta.pop("entry_amount", None)
                    previous_meta.pop("anchor_value", None)
                    previous_meta.pop("machine_name", None)
                    previous_meta.pop("payment_options", None)
                    commercial.observations = json.dumps(previous_meta, ensure_ascii=False) if previous_meta else None

            # -------------------------------------------------
            # SALVAR
            # -------------------------------------------------

            else:

                if apply_all:

                    target_profit = round(
                        target_cost
                        * profit_percent
                        / 100,
                        2,
                    )

                else:

                    target_profit = (
                        profit_value
                    )

                target_sale = round(
                    target_cost
                    + target_profit,
                    2,
                )

                # A entrada proporcional por opção é descontada antes dos juros.
                target_entry = (round(entry_amount * target_sale / cash_sale, 2)
                                if apply_all and cash_sale > 0 else entry_amount)
                target_entry = min(target_sale, max(0.0, target_entry))
                target_card_basis = round(target_sale - target_entry, 2)

                # juros proporcionais no "aplicar todos"

                if apply_all:

                    target_difference = round(
                        target_card_basis
                        * difference_percent
                        / 100,
                        2,
                    )

                    target_card_total = round(
                        target_card_basis
                        + target_difference,
                        2,
                    )

                else:

                    target_difference = round(
                        difference,
                        2,
                    )

                    target_card_total = round(
                        target_card_basis
                        + target_difference,
                        2,
                    )

                commercial.cost_basis = (
                    target_cost
                )

                commercial.profit_value = (
                    target_profit
                )

                commercial.profit_percent = (
                    profit_percent
                )

                commercial.sale_value = (
                    target_sale
                )

                commercial.sent_to_client_at = (
                    now
                    if sent_to_client
                    else None
                )

                commercial.card_installments = (
                    installments
                )

                commercial.card_interest_mode = (
                    "with_interest"
                    if target_difference > 0
                    else (
                        "no_interest"
                        if installments > 1
                        else "cash"
                    )
                )

                commercial.card_total_value = (
                    target_card_total
                )

                commercial.card_installment_value = round(
                    target_card_total
                    / max(
                        1,
                        installments,
                    ),
                    2,
                )

                commercial.card_difference_value = (
                    target_difference
                )
                previous_meta = _safe_json(commercial.observations, {})
                if not isinstance(previous_meta, dict):
                    previous_meta = {}
                previous_meta.update({
                    "anchor_value": (round(anchor_value * target_sale / cash_sale, 2)
                                     if apply_all and cash_sale > 0 else anchor_value),
                    "machine_name": machine_name,
                    "entry_amount": round(target_entry, 2),
                })
                pay_scale = (target_sale / cash_sale) if apply_all and cash_sale > 0 else 1.0
                if payment_options_saved:
                    previous_meta["payment_options"] = [dict(opt, total=round(opt["total"] * pay_scale, 2)) for opt in payment_options_saved]
                else:
                    previous_meta.pop("payment_options", None)
                commercial.observations = json.dumps(previous_meta, ensure_ascii=False)

            # -------------------------------------------------
            # COTAÇÃO ACEITA
            # -------------------------------------------------

            accepted = db.scalar(
                select(AcceptedQuote)
                .where(
                    AcceptedQuote.quote_id
                    == target.id
                )
            )

            if accepted is not None:

                accepted.sale_value = (
                    target_sale
                )

                try:

                    accepted_data = json.loads(
                        accepted.extra_json
                        or "{}"
                    )

                    if not isinstance(
                        accepted_data,
                        dict,
                    ):
                        accepted_data = {}

                except Exception:

                    accepted_data = {}

                if remove_commercial:

                    accepted_data.pop(
                        "commercial_offer",
                        None,
                    )

                else:

                    accepted_data[
                        "commercial_offer"
                    ] = {
                        "cost_value":
                            target_cost,

                        "cash_sale_value":
                            target_sale,

                        "profit_value":
                            target_profit,

                        "profit_percent":
                            profit_percent,

                        "entry_amount": target_entry,
                        "card_installments":
                            installments,

                        "card_interest_mode":
                            commercial.card_interest_mode,

                        "card_total_value":
                            target_card_total,

                        "card_installment_value":
                            round(
                                target_card_total
                                / max(
                                    1,
                                    installments,
                                ),
                                2,
                            ),

                        "card_difference_value":
                            target_difference,

                        "sent_to_client":
                            sent_to_client,
                    }

                accepted.extra_json = (
                    json.dumps(
                        accepted_data,
                        ensure_ascii=False,
                    )
                )

            # -------------------------------------------------
            # RESPOSTA PARA ATUALIZAR O HISTÓRICO
            # -------------------------------------------------

            response_items.append(
                {
                    "quote_id":
                        target.id,

                    "cost":
                        target_cost,

                    "removed":
                        remove_commercial,

                    "profit_value":
                        0
                        if remove_commercial
                        else target_profit,

                    "profit_percent":
                        0
                        if remove_commercial
                        else profit_percent,

                    "sale_value":
                        target_sale,

                    "sent_to_client":
                        False
                        if remove_commercial
                        else sent_to_client,

                    "card_installments":
                        1
                        if remove_commercial
                        else installments,

                    "card_interest_mode":
                        "cash"
                        if remove_commercial
                        else commercial.card_interest_mode,

                    "entry_amount": 0 if remove_commercial else target_entry,
                    "card_total_value":
                        target_card_total,

                    "card_installment_value":
                        round(
                            target_card_total
                            / (
                                1
                                if remove_commercial
                                else max(
                                    1,
                                    installments,
                                )
                            ),
                            2,
                        ),

                    "card_difference_value":
                        0
                        if remove_commercial
                        else target_difference,

                    "anchor_value": 0 if remove_commercial else (
                        round(anchor_value * target_sale / cash_sale, 2)
                        if apply_all and cash_sale > 0 else anchor_value
                    ),
                    "machine_name": "" if remove_commercial else machine_name,
                    "payment_options": [] if remove_commercial else [
                        dict(opt, total=round(opt["total"] * ((target_sale / cash_sale) if apply_all and cash_sale > 0 else 1.0), 2))
                        for opt in payment_options_saved
                    ],
                    "card_difference_percent":
                        (
                            0
                            if remove_commercial
                            or target_card_basis <= 0
                            else round(
                                target_difference
                                / target_card_basis
                                * 100,
                                4,
                            )
                        ),
                }
            )

        # -----------------------------------------------------
        # MARCA A COTAÇÃO PRINCIPAL COMO MODIFICADA
        # -----------------------------------------------------
        # Alterar lucro/margem também é uma modificação da cotação. Antes o
        # histórico não atualizava QuoteGroup.updated_at aqui, então a cotação
        # permanecia na posição antiga mesmo após uma edição comercial.
        touched_quote_ids = [int(target.id) for target in targets if getattr(target, "id", None)]
        if touched_quote_ids:
            touched_group_ids = list(db.scalars(
                select(QuoteOptionIndex.group_id)
                .where(QuoteOptionIndex.quote_id.in_(touched_quote_ids))
                .distinct()
            ).all())
            for touched_group_id in touched_group_ids:
                touched_group = db.get(QuoteGroup, int(touched_group_id))
                if touched_group is not None:
                    touched_group.updated_at = now

        # -----------------------------------------------------
        # COMMIT
        # -----------------------------------------------------

        db.commit()

        # -----------------------------------------------------
        # RESPOSTA
        # -----------------------------------------------------

        if remove_commercial:

            message = (
                "Lucro removido. "
                "A opção voltou ao custo calculado."
            )

        else:

            message = (
                "Condição comercial salva com sucesso."
            )

        if wants_json:

            return JSONResponse(
                {
                    "ok": True,
                    "message": message,
                    "removed": remove_commercial,
                    "items": response_items,
                }
            )

        flash(
            request,
            message,
            "success",
        )

        return RedirectResponse(
            return_to,
            status_code=303,
        )

    # ---------------------------------------------------------
    # ERRO CONTROLADO
    # ---------------------------------------------------------

    except Exception as exc:

        db.rollback()

        logger.exception(
            "Erro ao salvar condição comercial "
            "da cotação %s",
            quote_id,
        )

        message = (
            "Erro ao salvar condição comercial: "
            + str(exc)
        )

        if wants_json:

            return JSONResponse(
                {
                    "ok": False,
                    "message": message,
                },
                status_code=500,
            )

        flash(
            request,
            message,
            "error",
        )

        return RedirectResponse(
            return_to,
            status_code=303,
        )
        

@router.post("/option/{quote_id}/duplicate")
async def duplicate_option(quote_id: int, request: Request, db: Session = Depends(get_db)):
    """Copia uma opção para uma ou várias variantes do MESMO grupo autorizado."""
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    source = db.scalar(
        select(WebQuote).where(WebQuote.id == quote_id)
        .options(selectinload(WebQuote.trip), selectinload(WebQuote.commercial))
    )
    link = db.get(QuoteOptionIndex, quote_id)
    if not _quote_allowed(user, source) or link is None:
        flash(request, "Opção calculada não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == link.group_id)
                      .options(selectinload(QuoteGroup.trip)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    source_data = _quote_input_data(source)
    source_variant = source_data.get("_variant") if isinstance(source_data.get("_variant"), dict) else {}
    targets = form.getlist("target_variant_keys") or [
        str(form.get("target_variant_key") or source_variant.get("key") or "primary")
    ]
    targets = list(dict.fromkeys(str(value).strip() for value in targets if str(value).strip()))
    available = {str(v["key"]): v for v in _group_variant_cards(group)}
    if not targets or len(targets) > 20 or any(target not in available for target in targets):
        flash(request, "Escolha uma ou mais subcotações válidas dentro desta cotação.", "error")
        return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)
    positions = db.scalars(select(QuoteOptionIndex).where(QuoteOptionIndex.group_id == group.id)).all()
    next_position = max((int(item.position or 0) for item in positions), default=0)
    for target_key in targets:
        clone_values = dict(source_data)
        clone_values["_variant"] = {"key": target_key, "name": available[target_key].get("name") or "Cotação principal"}
        clone_values["_copied_from"] = {"quote_id": source.id, "variant_key": str(source_variant.get("key") or "primary")}
        clone = WebQuote(
            user_id=user.id, company_id=user.company_id, airline_id=source.airline_id,
            calculation_type_id=source.calculation_type_id,
            quote_name=source.quote_name, origin=source.origin, destination=source.destination,
            passengers=source.passengers, babies=source.babies, bags=source.bags,
            currency=source.currency, input_json=json.dumps(clone_values, ensure_ascii=False),
            breakdown_json=source.breakdown_json, total=source.total,
        )
        db.add(clone)
        db.flush()
        if source.trip:
            db.add(QuoteTripDetail(
                quote_id=clone.id, travel_type=source.trip.travel_type,
                departure_date=source.trip.departure_date, return_date=source.trip.return_date,
                segments_json=source.trip.segments_json,
                client_person_id=source.trip.client_person_id, client_name=source.trip.client_name,
                client_email=source.trip.client_email, client_phone=source.trip.client_phone,
                notes=source.trip.notes,
            ))
        if source.commercial:
            db.add(QuoteCommercial(
                quote_id=clone.id, sale_value=source.commercial.sale_value,
                cost_basis=source.commercial.cost_basis,
                profit_value=source.commercial.profit_value,
                profit_percent=source.commercial.profit_percent,
                sent_to_client_at=None,
                card_installments=source.commercial.card_installments or 1,
                card_interest_mode=source.commercial.card_interest_mode or "cash",
                card_total_value=source.commercial.card_total_value,
                card_installment_value=source.commercial.card_installment_value,
                card_difference_value=source.commercial.card_difference_value,
                observations=source.commercial.observations,
            ))
        next_position += 1
        _link_quote_to_group(db, clone.id, group.id, next_position)
    group.updated_at = datetime.utcnow()
    db.commit()
    flash(request, f"Opção duplicada para {len(targets)} cotação(ões)/subcotação(ões). Original preservada.", "success")
    return RedirectResponse(f"/calculations/group/{group.id}", status_code=303)


@router.post("/group/{group_id}/combine")
async def combine_group_options(group_id: int, request: Request, db: Session = Depends(get_db)):
    """Junta SKIPs e opções convencionais vinculados ao mesmo grupo.

    Permite cruzar cotação principal/subcotações, conservando os trechos
    não voados para a operação, e identificando apenas os voados ao cliente.
    """
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    form = await request.form()
    redirect_path = f"/calculations/group/{group_id}" if str(form.get("return_to") or "") == "group" else "/calculations/history"
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada. Atualize a página e tente novamente.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    group = db.scalar(
        select(QuoteGroup)
        .where(QuoteGroup.id == group_id)
        .options(selectinload(QuoteGroup.trip))
    )
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    raw_ids = form.getlist("quote_ids")
    quote_ids: list[int] = []
    for raw in raw_ids:
        try:
            quote_id = int(raw)
        except (TypeError, ValueError):
            continue
        if quote_id not in quote_ids:
            quote_ids.append(quote_id)

    if len(quote_ids) < 2:
        flash(request, "Selecione pelo menos duas opções para juntar.", "error")
        return RedirectResponse(redirect_path, status_code=303)
    if len(quote_ids) > 12:
        flash(request, "Você pode juntar no máximo 12 trechos por vez.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    # Segurança principal: todos os IDs precisam estar vinculados ao MESMO grupo.
    links = list(
        db.scalars(
            select(QuoteOptionIndex)
            .where(
                QuoteOptionIndex.group_id == group_id,
                QuoteOptionIndex.quote_id.in_(quote_ids),
            )
        ).all()
    )
    linked_ids = {int(link.quote_id) for link in links}
    if linked_ids != set(quote_ids):
        flash(request, "Só é possível juntar opções da mesma cotação criada.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    access_filter = WebQuote.company_id == user.company_id if user.company_id else WebQuote.user_id == user.id
    source_quotes = list(
        db.scalars(
            select(WebQuote)
            .where(WebQuote.id.in_(quote_ids), access_filter)
            .options(
                selectinload(WebQuote.airline),
                selectinload(WebQuote.calculation_type),
                selectinload(WebQuote.trip),
                selectinload(WebQuote.commercial),
                selectinload(WebQuote.user),
            )
        ).all()
    )
    by_id = {int(item.id): item for item in source_quotes}
    if set(by_id) != set(quote_ids):
        flash(request, "Uma das opções selecionadas não está mais disponível.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    source_quotes = [_decorate_quote_scope(by_id[item_id], group) for item_id in quote_ids]

    # Uma combinação antiga já pode conter vários trechos. É mantida como
    # opção separada para evitar misturar novamente passagens já somadas.
    if any(getattr(item, "is_combined", False) for item in source_quotes):
        flash(request, "Selecione as emissões originais; uma combinação pronta não pode ser recombinada.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    allowed_variants = {str(item["key"]): item for item in _group_variant_cards(group)}
    destination_variant = str(form.get("target_variant_key") or "primary").strip()
    if destination_variant not in allowed_variants:
        flash(request, "Escolha uma cotação/subcotação válida para salvar a combinação.", "error")
        return RedirectResponse(redirect_path, status_code=303)
    variant_key = destination_variant
    scope_keys = [str(getattr(item, "combine_scope_key", "") or "") for item in source_quotes]
    if any(not key for key in scope_keys):
        flash(request, "Selecione somente opções de um trecho: ida, volta ou trecho de multitrecho.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    is_round_pair = len(scope_keys) == 2 and set(scope_keys) == {"outbound", "return"}
    is_outbound_set = len(scope_keys) >= 2 and all(key == "outbound" for key in scope_keys)
    is_return_set = len(scope_keys) >= 2 and all(key == "return" for key in scope_keys)
    is_segment_set = (len(scope_keys) >= 2 and all(re.fullmatch(r"segment_\d+", key) for key in scope_keys)
                      and len(set(scope_keys)) == len(scope_keys))
    # Os demais casos são multitrecho: sem descartar opções válidas por misturar
    # SKIP com trecho convencional de outra subcotação.
    is_mixed_set = not (is_round_pair or is_outbound_set or is_return_set or is_segment_set)

    # Mesma quantidade de passageiros para evitar combinação operacional incoerente.
    pax_signatures = {(int(item.passengers or 0), int(item.babies or 0)) for item in source_quotes}
    if len(pax_signatures) != 1:
        flash(request, "As opções selecionadas possuem quantidades de passageiros diferentes.", "error")
        return RedirectResponse(redirect_path, status_code=303)

    def segment_number(key: str) -> int:
        match = re.fullmatch(r"segment_(\d+)", key)
        return int(match.group(1)) if match else 999

    submitted_position = {quote_id: index for index, quote_id in enumerate(quote_ids)}
    if is_round_pair:
        source_quotes.sort(key=lambda item: 0 if item.combine_scope_key == "outbound" else 1)
    elif is_segment_set:
        source_quotes.sort(key=lambda item: segment_number(item.combine_scope_key))
    else:
        source_quotes.sort(key=lambda item: submitted_position.get(int(item.id), 999))

    # Evita criar exatamente a mesma combinação repetidas vezes.
    wanted_signature = sorted(int(item.id) for item in source_quotes)
    all_group_quotes = _load_options(db, user, group_id)
    for existing in all_group_quotes:
        existing_data = _quote_input_data(existing)
        combined = existing_data.get("_combined") if isinstance(existing_data.get("_combined"), dict) else {}
        existing_ids = []
        for raw in combined.get("component_ids") or []:
            try:
                existing_ids.append(int(raw))
            except (TypeError, ValueError):
                pass
        stored_variant = existing_data.get("_variant") if isinstance(existing_data.get("_variant"), dict) else {}
        if sorted(existing_ids) == wanted_signature and str(stored_variant.get("key") or "primary") == variant_key:
            flash(request, "Essa combinação já existe no Histórico.", "warning")
            return RedirectResponse(redirect_path, status_code=303)

    total_cost = round(sum(float(item.total or 0) for item in source_quotes), 2)
    component_sales: list[float] = []
    component_profits: list[float] = []
    for item in source_quotes:
        commercial = item.commercial
        sale = float(commercial.sale_value) if commercial and commercial.sale_value is not None else float(item.total or 0)
        component_sales.append(sale)
        component_profits.append(max(0.0, sale - float(item.total or 0)))
    total_sale = round(sum(component_sales), 2)
    total_profit = round(sum(component_profits), 2)

    merged_segments: list[dict[str, Any]] = []
    merged_details: list[dict[str, Any]] = []
    components: list[dict[str, Any]] = []
    airline_names: list[str] = []
    operation_scopes: list[str] = []

    for component_index, item in enumerate(source_quotes, start=1):
        data = _quote_input_data(item)
        scope = item.scope_data if isinstance(getattr(item, "scope_data", None), dict) else {}
        segments = scope.get("segments") if isinstance(scope.get("segments"), list) else []
        if not segments and item.trip:
            segment_payload = _safe_json(item.trip.segments_json, [])
            segments = segment_payload if isinstance(segment_payload, list) else []
        details = data.get("_flight_details") if isinstance(data.get("_flight_details"), list) else []
        airline_name = item.airline.name if item.airline else (item.partner_airline or "Companhia")
        if airline_name not in airline_names:
            airline_names.append(airline_name)
        original_to_merged: dict[str, str] = {}
        for index, segment in enumerate(segments, start=1):
            if not isinstance(segment, dict):
                continue
            original_key = str(segment.get("key") or f"segment_{index}")
            merged_key = f"combined_{component_index}_{index}"
            original_to_merged[original_key] = merged_key
            status = "flown" if not item.skip_mode or index == int(item.flown_segment or 1) else "not_flown"
            copied = dict(segment)
            copied.update({
                "key": merged_key, "source_key": original_key,
                "source_quote_id": int(item.id), "source_variant_key": str(item.variant_key),
                "status": status, "direction": str(item.combine_scope_key),
                "source_airline": airline_name,
                "label": f"{item.scope_label} • Trecho {index} • {'VOADO' if status == 'flown' else 'NÃO VOADO'}",
            })
            merged_segments.append(copied)
        for detail in details:
            if not isinstance(detail, dict):
                continue
            copied_detail = dict(detail)
            old_key = str(detail.get("segment_key") or detail.get("key") or "")
            if old_key not in original_to_merged:
                # Fallback para dados antigos com detalhe sem chave de trecho.
                if not original_to_merged:
                    continue
                flown_index = max(0, int(item.flown_segment or 1) - 1) if item.skip_mode else 0
                old_key = list(original_to_merged)[min(flown_index, len(original_to_merged)-1)]
            copied_detail["segment_key"] = original_to_merged[old_key]
            copied_detail["airline"] = str(copied_detail.get("airline") or airline_name)
            merged_details.append(copied_detail)
        operation_scope = str(getattr(item, "operation_scope", "") or "")
        if operation_scope and operation_scope not in operation_scopes:
            operation_scopes.append(operation_scope)
        components.append({
            "quote_id": int(item.id), "variant_key": str(item.variant_key),
            "scope_key": str(item.combine_scope_key), "scope_label": str(item.scope_label or ""),
            "skip_mode": str(item.skip_mode or ""), "flown_segment": item.flown_segment,
            "airline": airline_name,
            "logo_path": str(getattr(getattr(item, "airline", None), "logo_path", "") or ""),
            "cost": round(float(item.total or 0), 2),
            "sale": round(float(item.commercial.sale_value) if item.commercial and item.commercial.sale_value is not None else float(item.total or 0), 2),
            "segments": [dict(seg) for seg in merged_segments if seg.get("source_quote_id") == int(item.id)],
        })

    if is_round_pair:
        combined_scope_key = "round_trip"
        combined_scope_label = "Ida + Volta combinadas"
        travel_type = "round_trip"
        ordered_scope_names = ["Só ida", "Só volta"]
    elif is_outbound_set:
        combined_scope_key = "multi_city"
        combined_scope_label = f"{len(source_quotes)} idas combinadas"
        travel_type = "multi_city"
        ordered_scope_names = [f"Só ida {index}" for index in range(1, len(source_quotes) + 1)]
    elif is_return_set:
        combined_scope_key = "multi_city"
        combined_scope_label = f"{len(source_quotes)} voltas combinadas"
        travel_type = "multi_city"
        ordered_scope_names = [f"Só volta {index}" for index in range(1, len(source_quotes) + 1)]
    else:
        combined_scope_key = "multi_city"
        segment_labels = [f"Trecho {segment_number(str(item.combine_scope_key))}" for item in source_quotes]
        combined_scope_label = " + ".join(segment_labels) + " combinados"
        travel_type = "multi_city"
        ordered_scope_names = segment_labels

    if is_mixed_set:
        combined_scope_key = "multi_city"
        combined_scope_label = f"{len(source_quotes)} opções combinadas"
        travel_type = "multi_city"
        ordered_scope_names = [str(item.scope_label or item.combine_scope_key) for item in source_quotes]

    first_scope = source_quotes[0].scope_data if isinstance(source_quotes[0].scope_data, dict) else {}
    last_scope = source_quotes[-1].scope_data if isinstance(source_quotes[-1].scope_data, dict) else {}
    departure_date = str(
        first_scope.get("departure_date")
        or (merged_segments[0].get("date") if merged_segments else "")
        or ""
    )
    return_date = str(
        last_scope.get("return_date")
        or last_scope.get("departure_date")
        or (merged_segments[-1].get("date") if len(merged_segments) > 1 else "")
        or ""
    )

    variant_data = {"key": variant_key, "name": allowed_variants[variant_key].get("name") or "Cotação principal"}
    flown_segments = [seg for seg in merged_segments if seg.get("status") != "not_flown"]

    display_name = " + ".join(airline_names) if airline_names else "Opção combinada"
    if len(display_name) > 220:
        display_name = f"{len(airline_names)} companhias combinadas"

    values: dict[str, Any] = {
        "_variant": dict(variant_data),
        "_scope": {
            "key": combined_scope_key,
            "label": combined_scope_label,
            "segments": merged_segments,
            "departure_date": departure_date,
            "return_date": return_date if travel_type == "round_trip" else "",
            "client_travel_type": travel_type,
            "has_skip_components": any(seg.get("status") == "not_flown" for seg in merged_segments),
        },
        "_flight_details": merged_details,
        "_combined": {
            "component_ids": [int(item.id) for item in source_quotes],
            "components": components,
            "airlines": airline_names,
            "display_name": display_name,
            "scope_names": ordered_scope_names,
            "created_at": datetime.utcnow().isoformat(timespec="seconds"),
        },
        "_meta": {
            "fare_brand": "Combinada",
            "cabin_class": "",
            "description": f"Combinação: {' + '.join(ordered_scope_names)}",
            "extra_name": "",
            "extra_value": "",
        },
        "_partnership": {
            "operation_scope": operation_scopes[0] if len(operation_scopes) == 1 else "",
            "partner_airline": "",
            "segment_partners": [],
        },
    }

    same_airline_ids = {item.airline_id for item in source_quotes}
    same_type_ids = {item.calculation_type_id for item in source_quotes}

    combined_quote = WebQuote(
        user_id=user.id,
        company_id=user.company_id,
        airline_id=next(iter(same_airline_ids)) if len(same_airline_ids) == 1 else None,
        calculation_type_id=next(iter(same_type_ids)) if len(same_type_ids) == 1 else None,
        quote_name=group.quote_name,
        origin=str((flown_segments[0].get("origin") if flown_segments else group.origin) or ""),
        destination=str((flown_segments[-1].get("destination") if flown_segments else group.destination) or ""),
        passengers=int(source_quotes[0].passengers or group.passengers or 1),
        babies=int(source_quotes[0].babies or group.babies or 0),
        bags=sum(int(item.bags or 0) for item in source_quotes),
        currency="BRL",
        input_json=json.dumps(values, ensure_ascii=False),
        breakdown_json=json.dumps({
            "modo": "opcoes_combinadas",
            "componentes": components,
            "custo_total": total_cost,
            "venda_total": total_sale,
        }, ensure_ascii=False),
        total=total_cost,
    )
    db.add(combined_quote)
    db.flush()

    base_trip = group.trip
    combined_trip = QuoteTripDetail(
        quote_id=combined_quote.id,
        travel_type=travel_type,
        departure_date=departure_date or None,
        return_date=(return_date or None) if travel_type == "round_trip" else None,
        segments_json=json.dumps(merged_segments, ensure_ascii=False),
        client_person_id=base_trip.client_person_id if base_trip else None,
        client_name=base_trip.client_name if base_trip else None,
        client_email=base_trip.client_email if base_trip else None,
        client_phone=base_trip.client_phone if base_trip else None,
        notes=base_trip.notes if base_trip else None,
    )
    db.add(combined_trip)

    # Preserva o lucro já informado nas partes. Se não havia lucro, a opção
    # combinada nasce apenas com o custo e pode receber lucro depois normalmente.
    any_commercial = any(item.commercial is not None for item in source_quotes)
    if any_commercial and (total_profit > 0 or total_sale != total_cost):
        profit_percent = round((total_profit / total_cost * 100.0) if total_cost > 0 else 0.0, 4)

        source_modes = {
            str(item.commercial.card_interest_mode or "cash")
            for item in source_quotes if item.commercial
        }
        source_installments = {
            int(item.commercial.card_installments or 1)
            for item in source_quotes if item.commercial
        }
        all_have_commercial = all(item.commercial is not None for item in source_quotes)

        if all_have_commercial and len(source_modes) == 1 and len(source_installments) == 1:
            card_mode = next(iter(source_modes))
            installments = max(1, next(iter(source_installments)))
            card_total = round(sum(
                float(item.commercial.card_total_value or item.commercial.sale_value or item.total or 0)
                for item in source_quotes
            ), 2)
            card_difference = round(max(0.0, card_total - total_sale), 2)
        else:
            card_mode = "cash"
            installments = 1
            card_total = total_sale
            card_difference = 0.0

        db.add(QuoteCommercial(
            quote_id=combined_quote.id,
            cost_basis=total_cost,
            profit_value=total_profit,
            profit_percent=profit_percent,
            sale_value=total_sale,
            sent_to_client_at=None,
            card_installments=installments,
            card_interest_mode=card_mode,
            card_total_value=card_total,
            card_installment_value=round(card_total / installments, 2),
            card_difference_value=card_difference,
        ))

    existing_links = list(
        db.scalars(
            select(QuoteOptionIndex)
            .where(QuoteOptionIndex.group_id == group_id)
        ).all()
    )
    max_position = max((int(item.position or 0) for item in existing_links), default=0)
    _link_quote_to_group(db, combined_quote.id, group_id, max_position + 1)

    group.updated_at = datetime.utcnow()
    _message, payload = record_quote_activity(
        db,
        user,
        group,
        _combined_activity_text(group.quote_name, ordered_scope_names, source_quotes, total_cost),
        event="quote_options_combined",
        send_to_chat=False,
        record_audit=False,
    )
    db.commit()
    await publish_quote_activity(user.company_id, payload)

    flash(
        request,
        f"Opções combinadas, incluindo SKIPs, com custo total de R$ {total_cost:,.2f}. Trechos voados e não voados preservados.",
        "success",
    )
    return RedirectResponse(redirect_path, status_code=303)


@router.post("/group/{group_id}/duplicate")
async def duplicate_group(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    group = db.scalar(select(QuoteGroup).where(QuoteGroup.id == group_id).options(selectinload(QuoteGroup.trip), selectinload(QuoteGroup.user).selectinload(WebUser.profile), selectinload(QuoteGroup.assigned_user).selectinload(WebUser.profile)))
    if not _group_allowed(user, group):
        flash(request, "Cotação principal não encontrada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    new_group = QuoteGroup(
        user_id=user.id,
        company_id=user.company_id,
        quote_name=f"Cópia de {group.quote_name}",
        origin=group.origin,
        destination=group.destination,
        passengers=group.passengers,
        babies=group.babies,
        bags=0,
        source_request_id=group.source_request_id,
        assigned_user_id=user.id,
    )
    db.add(new_group)
    db.flush()
    if group.trip:
        db.add(
            QuoteGroupTripDetail(
                group_id=new_group.id,
                travel_type=group.trip.travel_type,
                departure_date=group.trip.departure_date,
                return_date=group.trip.return_date,
                segments_json=group.trip.segments_json,
                variants_json=getattr(group.trip, "variants_json", "[]") or "[]",
                client_person_id=group.trip.client_person_id,
                client_name=group.trip.client_name,
                client_email=group.trip.client_email,
                client_phone=group.trip.client_phone,
                notes=group.trip.notes,
            )
        )
    db.commit()
    request.session["active_quote_group_id"] = new_group.id
    request.session["force_calc_group_id"] = new_group.id

    # V5.5.10: duplicar deve levar direto para a tela de cálculo antiga,
    # com a base da cotação já copiada e fixa. O usuário só escolhe a
    # companhia e preenche milhas/milheiro/taxa, sem precisar salvar a base
    # novamente. Para alterar os dados da base, ele clica em "Alterar dados".
    _airlines, first_airline, _first_type = _selected_airline_and_type(db, user, None, None)
    redirect_url = f"/calculations/new?group_id={new_group.id}&calc=1&mode=calc"
    if first_airline is not None:
        redirect_url += f"&airline_id={first_airline.id}"

    flash(request, "Cotação principal duplicada. A base já está salva; escolha uma companhia e calcule novas opções sem alterar a original.", "success")
    return RedirectResponse(redirect_url, status_code=303)


@router.post("/bulk-delete")
async def bulk_delete_quotes(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)

    group_ids: list[int] = []
    for raw in form.getlist("group_ids"):
        try:
            group_ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    group_ids = list(dict.fromkeys(group_ids))[:500]

    quote_ids: list[int] = []
    for raw in form.getlist("quote_ids"):
        try:
            quote_ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    quote_ids = list(dict.fromkeys(quote_ids))[:500]

    deleted_groups = 0
    deleted_quotes = 0
    access_group = QuoteGroup.company_id == user.company_id if user.company_id else QuoteGroup.user_id == user.id
    access_quote = WebQuote.company_id == user.company_id if user.company_id else WebQuote.user_id == user.id

    if group_ids:
        groups = db.scalars(select(QuoteGroup).where(QuoteGroup.id.in_(group_ids), access_group)).all()
        for group in groups:
            options = _load_options(db, user, group.id)
            for quote in options:
                db.delete(quote)
                deleted_quotes += 1
            db.delete(group)
            deleted_groups += 1
    if quote_ids:
        quotes = db.scalars(select(WebQuote).where(WebQuote.id.in_(quote_ids), access_quote)).all()
        for quote in quotes:
            db.delete(quote)
            deleted_quotes += 1
    try:
        delete_links_for_targets(db, "group", [g.id for g in groups] if group_ids else [])
        delete_links_for_targets(db, "quote", [q.id for q in quotes] if quote_ids else [])
    except Exception as exc:
        logger.warning("Etiquetas não removidas na exclusão em lote: %s", exc)
    db.commit()
    if deleted_groups or deleted_quotes:
        flash(request, f"{deleted_groups} cotação(ões) principal(is) e {deleted_quotes} opção(ões) excluída(s).", "success")
    else:
        flash(request, "Selecione ao menos uma cotação.", "error")
    return RedirectResponse("/calculations/history", status_code=303)


@router.post("/group/{group_id}/delete")
async def delete_group(group_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    group = db.get(QuoteGroup, group_id)
    if _group_allowed(user, group):
        for quote in _load_options(db, user, group.id):
            db.delete(quote)
        try:
            delete_links_for_targets(db, "group", [group.id])
        except Exception as exc:
            logger.warning("Etiquetas não removidas na exclusão: %s", exc)
        db.delete(group)
        db.commit()
        flash(request, "Cotação principal excluída.", "success")
    return RedirectResponse("/calculations/history", status_code=303)


@router.post("/{quote_id}/delete")
async def delete_quote(quote_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    if not validate_csrf_token(request.session, str(form.get("csrf_token") or "")):
        flash(request, "Sessão expirada.", "error")
        return RedirectResponse("/calculations/history", status_code=303)
    quote = db.get(WebQuote, quote_id)
    link = db.get(QuoteOptionIndex, quote_id)
    redirect = f"/calculations/group/{link.group_id}" if link else "/calculations/history"
    if _quote_allowed(user, quote):
        db.delete(quote)
        db.commit()
        flash(request, "Opção excluída.", "success")
    return RedirectResponse(redirect, status_code=303)

# DBM-MELHORIAS-20261101

# DBM-MELHORIAS-20261101
