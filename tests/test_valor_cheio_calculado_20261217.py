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
    assert 'data-auto-trechos' in html and 'type="hidden" name="field_taxa_resgate_por_pax_trecho"' not in html
    assert 'name="valor_cheio_cia"' in html and 'name="valor_ja_calculado"' in html
    assert inputs['numero_trechos'] == '2'
    # 10.000 pts x 20 + 100 x 0,9 + 50 + 60 x 2 trechos x 1 pax = 460
    assert round(total, 2) == 460.0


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


def test_aba_pagante_smiles_e_gol(started_app):
    # GOL: a aba Pagante usa o Deságio (valor cheio − %).
    group_id, airline_id, type_id = _setup('pagante-gol-20261217@example.com', 'gol_smiles')
    client = logged(started_app, 'pagante-gol-20261217@example.com')
    html, total, inputs, _ = _post(client, group_id, airline_id, type_id, 'one_way', {},
                                   {'calc_mode': 'pagante', 'pagante_valor_cheio': '1.000,00', 'pagante_desconto': '10'})
    assert 'data-calc-mode="pagante"' in html and 'data-calc-mode="miles"' in html
    assert 'Valor cheio + desconto' not in html.split('type-tabs')[1][:2000] if 'type-tabs' in html else True
    assert round(total, 2) == 900.0 and inputs['valor_gol'] == '1000.0'
    with SessionLocal() as db:
        q = db.scalar(select(WebQuote).join(QuoteOptionIndex, QuoteOptionIndex.quote_id == WebQuote.id).where(QuoteOptionIndex.group_id == group_id))
        assert q.calculation_type.legacy_key == 'gol_desagio'
        qid, tid = q.id, q.calculation_type_id
    page = client.get(f'/calculations/new?group_id={group_id}&airline_id={airline_id}&type_id={tid}&calc=1&edit_id={qid}')
    assert page.status_code == 200 and 'value="pagante"' in page.text and 'name="pagante_valor_cheio"' in page.text


def test_aba_pagante_azul_cria_tipo(started_app):
    group_id, airline_id, type_id = _setup('pagante-azul-20261217@example.com', 'azul_pontos')
    client = logged(started_app, 'pagante-azul-20261217@example.com')
    _, total, inputs, _ = _post(client, group_id, airline_id, type_id, 'one_way', {},
                                {'calc_mode': 'pagante', 'pagante_valor_cheio': '2.000,00', 'pagante_desconto': '5'})
    assert round(total, 2) == 1900.0 and inputs['valor_site'] == '2000.0'
    with SessionLocal() as db:
        q = db.scalar(select(WebQuote).join(QuoteOptionIndex, QuoteOptionIndex.quote_id == WebQuote.id).where(QuoteOptionIndex.group_id == group_id))
        assert q.calculation_type.name == 'Pagante'


def test_formas_de_pagamento_no_lucro(started_app):
    group_id, airline_id, type_id = _setup('formas-pag-20261217@example.com', 'gol_smiles')
    client = logged(started_app, 'formas-pag-20261217@example.com')
    html, total, _, _ = _post(client, group_id, airline_id, type_id, 'one_way', {'milhas': '10', 'milheiro': '20', 'taxa': '100'})
    with SessionLocal() as db:
        q = db.scalar(select(WebQuote).join(QuoteOptionIndex, QuoteOptionIndex.quote_id == WebQuote.id).where(QuoteOptionIndex.group_id == group_id))
        qid = q.id
    page = client.get(f'/calculations/result/{qid}')
    assert 'dbmPayOptAdd' in page.text
    opts = [{'mode': 'cash', 'installments': 1, 'total': 380}, {'mode': 'with_interest', 'installments': 10, 'total': 450.5, 'machine_name': 'InfinitePay'},
            {'mode': 'bogus', 'installments': 3, 'total': 1}]
    resp = client.post(f'/calculations/option/{qid}/profit', headers={'X-Requested-With': 'XMLHttpRequest'}, data={
        'csrf_token': csrf_from(page.text), 'profit_value': '100', 'profit_percent': '0', 'card_interest_mode': 'cash',
        'card_installments': '1', 'payment_options_json': json.dumps(opts), 'return_to': f'/calculations/result/{qid}'})
    assert resp.status_code == 200 and resp.json()['ok'], resp.text[:300]
    item = resp.json()['items'][0]
    assert [o['mode'] for o in item['payment_options']] == ['cash', 'with_interest']
    assert item['payment_options'][1]['machine_name'] == 'InfinitePay' and item['payment_options'][0]['machine_name'] == ''
    page = client.get(f'/calculations/result/{qid}')
    assert '"payment_options"' in page.text and 'paymentOptionClientLines' in page.text
    from app.web import payment_option_lines
    with SessionLocal() as db:
        lines = payment_option_lines(db.get(WebQuote, qid).commercial.observations)
    assert lines == ['À vista no Pix: R$ 380,00', '10x de R$ 45,05 com juros (total R$ 450,50)']


def test_azul_pd_trechos_digitados(started_app):
    group_id, airline_id, type_id = _setup('azulpd3-20261217@example.com', 'azul_pontos_dinheiro')
    client = logged(started_app, 'azulpd3-20261217@example.com')
    _, total, inputs, _ = _post(client, group_id, airline_id, type_id, 'one_way',
                                {'milhas': '10', 'milheiro': '20', 'valor_dinheiro': '100', 'taxas_impostos': '50',
                                 'taxa_resgate_por_pax_trecho': '60', 'numero_trechos': '3'})
    assert inputs['numero_trechos'] == '3' and round(total, 2) == 520.0
