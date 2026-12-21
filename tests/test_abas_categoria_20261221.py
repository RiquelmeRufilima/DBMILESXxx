"""Abas da etapa 2 por categoria e botão de taxa adicional (21/12)."""
from __future__ import annotations
import json, re
from sqlalchemy import select
from app.database import SessionLocal
from app.models import Airline, CalculationField, CalculationType, QuoteOptionIndex, WebQuote, WebUser
from app.web import catalog_group
from test_security import started_app, make_company, make_user, make_group, logged, csrf_from  # noqa: F401


def _base(email):
    company = make_company('Empresa ' + email)
    make_user(email, company_id=company, role='admin', owner=True)
    with SessionLocal() as db:
        user = db.scalar(select(WebUser).where(WebUser.email == email))
        return user.id, user.company_id, make_group(user.id, company, 'Abas ' + email)


def _supplier(user_id, company_id, category='consolidators'):
    with SessionLocal() as db:
        a = Airline(name='Hotel DO', slug=f'hotel-do-{category}-{user_id}', engine_type='formula', catalog_category=category,
                    owner_company_id=company_id, owner_user_id=user_id, active=True)
        ct = CalculationType(name='Cálculo padrão', slug=f'padrao-{category}-{user_id}', formula='valor', apply_mode='total', active=True, is_default=True)
        ct.fields.append(CalculationField(key='valor', label='Valor da tarifa', field_type='money', default_value='0', required=False, order_index=0))
        a.calculation_types.append(ct)
        db.add(a); db.commit()
        return a.id, ct.id


def _page(client, group_id, airline_id, type_id):
    r = client.get(f'/calculations/new?group_id={group_id}&airline_id={airline_id}&type_id={type_id}&calc=1')
    assert r.status_code == 200
    return r.text


def test_consolidadora_sem_pagante_e_aba_com_nome(started_app):
    uid, cid, gid = _base('abas-cons-20261221@example.com')
    a, t = _supplier(uid, cid)
    client = logged(started_app, 'abas-cons-20261221@example.com')
    html = _page(client, gid, a, t)
    assert 'data-calc-mode="pagante"' not in html and 'name="pagante_valor_cheio"' not in html
    assert re.search(r'data-tab-label>\s*Hotel DO\s*<', html)
    assert 'id="dbmFeeToggle"' in html
    # renomear a aba
    r = client.post(f'/airlines/{a}/types/{t}/rename-tab', data={'name': 'Hotel DO Tarifa Net', 'csrf_token': csrf_from(html)},
                    headers={'X-Requested-With': 'XMLHttpRequest'})
    assert r.status_code == 200 and r.json() == {'ok': True, 'name': 'Hotel DO Tarifa Net'}
    assert re.search(r'data-tab-label>\s*Hotel DO Tarifa Net\s*<', _page(client, gid, a, t))
    # cálculo com taxa adicional soma no custo
    form = {'csrf_token': csrf_from(html), 'group_id': str(gid), 'airline_id': str(a), 'calculation_type_id': str(t),
            'scope_key': 'one_way', 'variant_key': 'primary', 'save_destination': 'stay', 'bags_override': '0',
            'itinerary_json': json.dumps({'sides': []}), 'calc_mode': 'miles', 'field_valor': '1.000,00',
            'extra_fee_name_1': 'Taxa de emissão', 'extra_fee_value_1': '50,00'}
    assert client.post('/calculations/calculate', data=form).status_code == 303
    with SessionLocal() as db:
        q = db.scalar(select(WebQuote).join(QuoteOptionIndex, QuoteOptionIndex.quote_id == WebQuote.id).where(QuoteOptionIndex.group_id == gid))
        assert round(q.total, 2) == 1050.0


def test_sistema_tambem_sem_pagante(started_app):
    uid, cid, gid = _base('abas-sis-20261221@example.com')
    a, t = _supplier(uid, cid, 'systems')
    client = logged(started_app, 'abas-sis-20261221@example.com')
    html = _page(client, gid, a, t)
    assert 'data-calc-mode="pagante"' not in html and 'data-rename-tab' in html


def test_companhia_sem_programa_so_pagante(started_app):
    uid, cid, gid = _base('abas-cia-20261221@example.com')
    with SessionLocal() as db:
        airline = next(x for x in db.scalars(select(Airline).where(Airline.builtin.is_(True), Airline.active.is_(True))) if catalog_group(x) == 'airlines' and any(ct.active for ct in x.calculation_types))
        ct = next(ct for ct in airline.calculation_types if ct.active)
        a, t = airline.id, ct.id
    client = logged(started_app, 'abas-cia-20261221@example.com')
    html = _page(client, gid, a, t)
    assert 'data-calc-mode="miles"' not in html and '💵 Pagante' in html and 'value="pagante"' in html


def test_programa_de_milhas_tem_as_duas(started_app):
    uid, cid, gid = _base('abas-mi-20261221@example.com')
    with SessionLocal() as db:
        ct = db.scalar(select(CalculationType).where(CalculationType.legacy_key == 'gol_smiles', CalculationType.active.is_(True)))
        a, t = ct.airline_id, ct.id
    client = logged(started_app, 'abas-mi-20261221@example.com')
    html = _page(client, gid, a, t)
    assert 'data-calc-mode="miles"' in html and 'data-calc-mode="pagante"' in html and 'data-rename-tab data-airline-id' not in html


def test_outra_forma_de_pagamento_so_quando_adicionada(started_app):
    from test_valor_cheio_calculado_20261217 import _setup, _post
    from app.web import payment_alt_lines
    g, a, t = _setup('alt-pay-20261221@example.com', 'gol_smiles')
    client = logged(started_app, 'alt-pay-20261221@example.com')
    _post(client, g, a, t, 'one_way', {'milhas': '10', 'milheiro': '20', 'taxa': '100'})
    with SessionLocal() as db:
        qid = db.scalars(select(WebQuote).order_by(WebQuote.id.desc())).first().id
    page = client.get(f'/calculations/result/{qid}').text
    assert 'id="dbmAltAdd"' in page and 'id="dbmPayAlt" aria-label="Outra forma de pagamento" hidden' in page
    body = {'csrf_token': csrf_from(page), 'enabled': True, 'machine_name': '', 'entry_amount': 100, 'show_free': True, 'free_n': 3,
            'show_interest': True, 'interest_n': 10, 'interest_total': 0, 'interest_total_calc': 330}
    r = client.post(f'/calculations/option/{qid}/payment-alt', json=body)
    assert r.status_code == 200 and r.json()['payment_alt']['enabled'] is True
    with SessionLocal() as db:
        obs = db.get(WebQuote, qid).commercial.observations
    assert payment_alt_lines(obs, 400) == ['Entrada de R$ 100,00 no Pix + 3x de R$ 100,00 sem juros no cartão',
                                           'Entrada de R$ 100,00 no Pix + 10x de R$ 33,00 com juros (total R$ 430,00) no cartão']
    body['enabled'] = False
    assert client.post(f'/calculations/option/{qid}/payment-alt', json=body).json()['ok']
    with SessionLocal() as db:
        assert payment_alt_lines(db.get(WebQuote, qid).commercial.observations, 400) == []


def test_novas_companhias_logo_e_catalogo(started_app):
    import io
    uid, cid, gid = _base('novas-cias-20261221@example.com')
    client = logged(started_app, 'novas-cias-20261221@example.com')
    with SessionLocal() as db:
        jet2 = db.scalar(select(Airline).where(Airline.slug == 'jet2'))
        assert jet2 is not None and jet2.builtin and jet2.active and catalog_group(jet2) == 'airlines'
        assert [ct.legacy_key for ct in jet2.calculation_types if ct.active] == ['valor_site']
        for slug in ['tuifly', 'cityjet', 'hop', 'airberlin', 'flybe', 'germanwings', 'meridiana', 'thomascook']:
            assert db.scalar(select(Airline).where(Airline.slug == slug)) is not None, slug
        jet2_id = jet2.id
        # Transavia some do banco (como pode acontecer no online) e volta pelo catálogo
        tv = db.scalar(select(Airline).where(Airline.slug == 'transavia'))
        tv.active = False; db.commit()
    page = client.get('/airlines').text
    assert 'action="/airlines/sync-catalog"' in page
    r = client.post('/airlines/sync-catalog', data={'csrf_token': csrf_from(page)})
    assert r.status_code == 303
    with SessionLocal() as db:
        assert db.scalar(select(Airline).where(Airline.slug == 'transavia')).active is True
    # Logo de companhia padrão pode ser trocada pelo admin
    page = client.get(f'/airlines/{jet2_id}').text
    png = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
    r = client.post(f'/airlines/{jet2_id}/logo', data={'csrf_token': csrf_from(page)}, files={'logo': ('jet2.png', io.BytesIO(png), 'image/png')})
    assert r.status_code == 303
    with SessionLocal() as db:
        assert db.get(Airline, jet2_id).logo_path
