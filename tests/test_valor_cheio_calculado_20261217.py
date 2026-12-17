"""Azul Pontos + Dinheiro com campos escondidos, GOL Deságio e os campos
"valor cheio na companhia" / "valor já calculado" (SQLite de testes)."""
from __future__ import annotations
import json
from sqlalchemy import select
from app.database import SessionLocal
from app.models import Airline, CalculationType, QuoteOptionIndex, WebQuote, WebUser
from test_security import started_app, make_company, make_user, make_group, logged, csrf_from  # noqa: F401


def _setup(email, legacy_key):
    company = make_company('Empresa ' + email)
    make_user(email, company_id=company, role='admin', owner=True)
    with SessionLocal() as db:
        user = db.scalar(select(WebUser).where(WebUser.email == email))
        group_id = make_group(user.id, company, 'Teste ' + legacy_key)
        ct = db.scalar(select(CalculationType).where(CalculationType.legacy_key == legacy_key, CalculationType.active.is_(True)))
        assert ct, legacy_key
        return group_id, ct.airline_id, ct.id


def _post(client, group_id, airline_id, type_id, scope, fields, extra=None):
    page = client.get(f'/calculations/new?group_id={group_id}&airline_id={airline_id}&type_id={type_id}&calc=1')
    assert page.status_code == 200
    form = {'csrf_token': csrf_from(page.text), 'group_id': str(group_id), 'airline_id': str(airline_id),
            'calculation_type_id': str(type_id), 'scope_key': scope, 'variant_key': 'primary',
            'save_destination': 'stay', 'bags_override': '0', 'itinerary_json': json.dumps({'sides': []})}
    form.update({'field_' + k: v for k, v in fields.items()})
    form.update(extra or {})
    resp = client.post('/calculations/calculate', data=form)
    assert resp.status_code == 303, resp.text[:400]
    with SessionLocal() as db:
        q = db.scalar(select(WebQuote).join(QuoteOptionIndex, QuoteOptionIndex.quote_id == WebQuote.id)
                      .where(QuoteOptionIndex.group_id == group_id).order_by(WebQuote.id.desc()))
        return page.text, q.total, json.loads(q.input_json), json.loads(q.breakdown_json)


def test_azul_pd_esconde_campos_e_conta_trechos(started_app):
    group_id, airline_id, type_id = _setup('azulpd-20261217@example.com', 'azul_pontos_dinheiro')
    client = logged(started_app, 'azulpd-20261217@example.com')
    html, total, inputs, _ = _post(client, group_id, airline_id, type_id, 'round_trip',
                                   {'milhas': '10', 'milheiro': '20', 'valor_dinheiro': '100', 'taxas_impostos': '50'})
    assert 'name="field_milhas"' in html and 'name="field_valor_dinheiro"' in html
    assert 'type="hidden" name="field_desconto_taxa"' in html
    assert 'name="field_numero_trechos"' not in html
    assert 'name="valor_cheio_cia"' in html and 'name="valor_ja_calculado"' in html
    assert inputs['numero_trechos'] == '2'
    assert total > 0


def test_valor_ja_calculado_vira_custo(started_app):
    group_id, airline_id, type_id = _setup('jacalc-20261217@example.com', 'azul_pontos_dinheiro')
    client = logged(started_app, 'jacalc-20261217@example.com')
    _, total, inputs, breakdown = _post(client, group_id, airline_id, type_id, 'one_way',
                                        {'milhas': '10', 'milheiro': '20', 'valor_dinheiro': '100', 'taxas_impostos': '50'},
                                        {'valor_cheio_cia': '2.500,00', 'valor_ja_calculado': '1.234,56'})
    assert inputs['_meta']['valor_cheio_cia'] == '2500.0'
    assert breakdown['valor_ja_calculado'] == 1234.56
    assert round(total, 2) == 1234.56


def test_gol_desagio_continua_igual(started_app):
    group_id, airline_id, type_id = _setup('goldesagio-20261217@example.com', 'gol_desagio')
    client = logged(started_app, 'goldesagio-20261217@example.com')
    _, total, _, _ = _post(client, group_id, airline_id, type_id, 'one_way', {'valor_gol': '1000', 'desagio': '10'})
    assert round(total, 2) == 900.0
