"""测光轮的网页片段、JSON 视图与 HTTP 适配。"""
from dataclasses import asdict
from html import escape
from types import SimpleNamespace

from finish.pages import render_finished_sample
from finish.records import LightRecord
from teaching.light import (
    MODE_ASSEMBLED,
    MODE_REFERENCE,
    OBJECT_REFERENCE,
    STATUS_ANOMALY,
    check_assembled,
    finish_light_round,
    open_light_round,
    reading_wire,
    submit_reading,
)
from teaching.pages import round_result


MODE_LABELS = {
    MODE_REFERENCE: '装前测参照（同一通道判定全部可装组合，先收有效读数再发页）',
    MODE_ASSEMBLED: '装后测合框（先发正式双页，按两台实际原执选可判通道）',
}

ACTION_LABELS = {
    'submit_reference_reading': '提交参照实读',
    'submit_assembled_check': '核验两执并取通道',
    'submit_assembled_reading': '提交合框实读',
    'deliver_pages': '发出/补送正式双页',
    'finish': '核验两执并签课',
    'view_record': '查看结课单',
}


def _station_panels(offer, undelivered, urls):
    waiting = {page.page_id for page in undelivered}
    panels = []
    for label, page in (('左台', offer.left), ('右台', offer.right)):
        choices = '、'.join(map(escape, page.choices))
        link = escape(urls[page.side].rstrip('/')) + f'/bench/{page.side}/rounds/{offer.round_id}'
        arrival = '待确认到站' if page.page_id in waiting else '已确认到站'
        panels.append(
            f'<section><h2>{label}工位</h2><p>正式选项 {choices} · {arrival}</p>'
            f'<a href="{link}">打开{label}装片表单</a></section>'
        )
    return ''.join(panels)


def build_light_block(config, reading, check, archived, undelivered, round_id):
    block = {
        'round_id': round_id,
        'mode': config.mode,
        'mode_label': MODE_LABELS[config.mode],
        'object': OBJECT_REFERENCE if config.mode == MODE_REFERENCE else 'assembled',
        'channel': config.ref_channel if config.mode == MODE_REFERENCE
        else (check.channel if check is not None else None),
        'reference': list(config.reference),
        'lamps': [{'name': lamp.name, 'gain': list(lamp.gain)} for lamp in config.lamps],
        'reading': reading_wire(reading) if reading is not None else None,
        'possible_lamps': list(reading.possible_lamps)
        if reading is not None and reading.possible_lamps else None,
        'measurement': None,
        'phase': 'open',
        'actions': [],
        'action_labels': {},
        'blockers': [],
        'record_id': None,
        'meets_target': None,
        'undelivered_pages': [page.page_id for page in undelivered],
    }

    def add_actions(tokens):
        block['actions'] = tokens
        block['action_labels'] = {
            token: ACTION_LABELS[token] for token in tokens if token in ACTION_LABELS
        }

    if archived is not None:
        light = archived.data['light']
        block['record_id'] = archived.record_id
        block['phase'] = 'finished'
        block['meets_target'] = light['meets_target']
        block['possible_lamps'] = light['possible_lamps']
        block['reading'] = light['reading']
        block['measurement'] = {
            'round_id': round_id,
            'object': light['object'],
            'channel': light['channel'],
            'left_request': archived.data['left_receipt']['request_id'],
            'right_request': archived.data['right_receipt']['request_id'],
        }
        add_actions(['view_record'])
        verdict = '达标' if light['meets_target'] else '未达标'
        block['blockers'] = [
            f'已按原单号 {archived.record_id} 签课：实装结论 {verdict}；'
            f'相符灯档 {"、".join(light["possible_lamps"])}。'
        ]
        return block

    if reading is not None and reading.status == STATUS_ANOMALY:
        block['phase'] = 'instrument_anomaly'
        block['blockers'] = [
            f'仪表异常：{reading.object} 通道 {reading.channel} 实读 {reading.value} '
            f'与全部候选灯档的预测读值不符；本轮唯一读数机会已用，'
            f'不能改读、不能发页（参照方式）、不能再测或签课。'
        ]
        return block

    if reading is not None and reading.status == 'valid':
        block['phase'] = 'reading_valid'
        names = '、'.join(reading.possible_lamps)
        block['blockers'] = [
            f'本轮实读已收：{reading.object} 通道 {reading.channel} = {reading.value}，'
            f'相符灯档 {names}；相符档位对实际两片结论一致后方可签课。'
        ]
        if config.mode == MODE_REFERENCE:
            block['measurement'] = {
                'round_id': round_id, 'object': OBJECT_REFERENCE,
                'channel': config.ref_channel,
            }
            if undelivered:
                add_actions(['deliver_pages', 'finish'])
                block['blockers'].append('参照读数有效：请先发出正式双页，待左右工位实装后再签课。')
            else:
                add_actions(['finish'])
                block['blockers'].append('正式双页已发出；请确认左右两台原请求号后签课。')
        else:
            block['measurement'] = {
                'round_id': round_id, 'object': 'assembled',
                'channel': reading.channel,
                'left_request': reading.left_request,
                'right_request': reading.right_request,
            }
            add_actions(['finish'])
        return block

    if config.mode == MODE_REFERENCE:
        block['phase'] = 'awaiting_reading'
        block['measurement'] = {
            'round_id': round_id, 'object': OBJECT_REFERENCE, 'channel': config.ref_channel,
        }
        add_actions(['submit_reference_reading'])
        block['blockers'] = [
            f'装前测参照：须在同一通道 {config.ref_channel} 对参照片实测一次；'
            '该通道对本轮全部可装组合均具判定力。先收有效读数，之后才允许发正式双页。'
        ]
        return block

    if check is not None:
        block['phase'] = 'awaiting_reading'
        block['measurement'] = {
            'round_id': round_id, 'object': 'assembled', 'channel': check.channel,
            'left_request': check.left_request, 'right_request': check.right_request,
        }
        add_actions(['submit_assembled_reading'])
        block['blockers'] = [
            f'两份原执均核真且同轮：该实际组合可凭通道 {check.channel} 选到具判定力通道；'
            '请录入该通道唯一一次合框实读。'
        ]
    else:
        block['phase'] = 'awaiting_check'
        add_actions(['submit_assembled_check'])
        block['blockers'] = [
            '装后测合框：正式双页已先发；请左右工位装片后，用两台实际原请求号核验，'
            '系统按实际组合给出可判通道。两份原执齐备前不能取得测量资格。'
        ]
    if undelivered:
        block['actions'].insert(0, 'deliver_pages')
        block['action_labels'] = {token: ACTION_LABELS[token] for token in block['actions']}
        block['blockers'].append('存在尚未确认到站的正式页，可从原入口补送。')
    return block


def _reading_table(block):
    reading = block['reading']
    if reading is None:
        return ''
    channel = reading['channel']
    rows = []
    for lamp in block['lamps']:
        predicted = reading['predictions'].get(lamp['name'])
        matched = lamp['name'] in (reading['possible_lamps'] or [])
        rows.append(
            f'<tr><td>{escape(lamp["name"])}</td><td>{escape("/".join(map(str, lamp["gain"])))}</td>'
            f'<td>{predicted}</td><td>{"相符" if matched else ""}</td></tr>'
        )
    status_text = '有效读数' if reading['status'] == 'valid' else '仪表异常'
    return f'''<section><h2>已收实读 · {status_text}</h2>
      <p>读数请求号 <strong>{escape(reading["request_id"])}</strong> · 对象 {escape(reading["object"])}
      · 通道 {channel} · 读值 <strong>{reading["value"]}</strong></p>
      <table><thead><tr><th>灯档</th><th>增益</th><th>该通道预测读值</th><th>相符</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></section>'''


def _forms(block, rid):
    parts = []
    actions = set(block['actions'])
    channel = block['channel']
    if 'submit_reference_reading' in actions:
        parts.append(f'''
        <form method="post" action="/rounds/{rid}/light-reading">
          <input type="hidden" name="round_id" value="{rid}">
          <input type="hidden" name="object" value="reference">
          <input type="hidden" name="channel" value="{channel}">
          <label>参照仪表读数（0–100）<input name="value" type="number" min="0" max="100" required></label>
          <label>读数请求号<input name="request_id" required autocomplete="off" placeholder="导教台读数报告号"></label>
          <button>提交参照实读（本轮仅一次）</button>
        </form>''')
    if 'submit_assembled_check' in actions:
        parts.append(f'''
        <form method="post" action="/rounds/{rid}/light-check">
          <label>左台原请求号<input name="left_request" required autocomplete="off"></label>
          <label>右台原请求号<input name="right_request" required autocomplete="off"></label>
          <button>核验两执并取可测通道</button>
        </form>''')
    if 'submit_assembled_reading' in actions and block['measurement'] is not None:
        measurement = block['measurement']
        parts.append(f'''
        <form method="post" action="/rounds/{rid}/light-reading">
          <input type="hidden" name="round_id" value="{rid}">
          <input type="hidden" name="object" value="assembled">
          <input type="hidden" name="channel" value="{measurement['channel']}">
          <input type="hidden" name="left_request" value="{escape(measurement['left_request'])}">
          <input type="hidden" name="right_request" value="{escape(measurement['right_request'])}">
          <label>合框仪表读数（通道 {measurement['channel']}，0–100）<input name="value" type="number" min="0" max="100" required></label>
          <label>读数请求号<input name="request_id" required autocomplete="off" placeholder="导教台读数报告号"></label>
          <button>提交合框实读（本轮仅一次）</button>
        </form>''')
    if 'deliver_pages' in actions:
        parts.append(f'''
        <form method="post" action="/rounds/{rid}/deliver"><button>发出/补送正式双页</button></form>''')
    if 'finish' in actions:
        measurement = block['measurement'] if block['mode'] == MODE_ASSEMBLED else None
        left_value = escape(measurement['left_request']) if measurement else ''
        right_value = escape(measurement['right_request']) if measurement else ''
        parts.append(f'''
        <form method="post" action="/rounds/{rid}/finish">
          <label>左台原请求号<input name="left_request" value="{left_value}" required autocomplete="off"></label>
          <label>右台原请求号<input name="right_request" value="{right_value}" required autocomplete="off"></label>
          <button>核验实装并按相符灯档签课</button>
        </form>''')
    if 'view_record' in actions and block['record_id'] is not None:
        verdict = '达标' if block['meets_target'] else '未达标'
        parts.append(
            f'<p><a href="/records/{block["record_id"]}">打开结课单 {block["record_id"]}'
            f'（结论：{verdict}）</a></p>'
        )
    return ''.join(parts)


def render_light_round(offer, block, undelivered, urls):
    rid = offer.round_id
    lamp_rows = ''.join(
        f'<tr><td>{escape(lamp["name"])}</td>'
        f'<td>{escape("、".join(str(v) for v in lamp["gain"]))}</td></tr>'
        for lamp in block['lamps']
    )
    ref_text = '、'.join(str(v) for v in block['reference'])
    blockers = ''.join(f'<li>{escape(reason)}</li>' for reason in block['blockers'])
    actions = '、'.join(escape(label) for label in block['action_labels'].values()) or '无'
    return f'''
        <h1>测光轮 {rid}</h1>
        <p>冻结校样 <a href="/proofs/{offer.proof_id}">{offer.proof_id}</a> · 测光轮沿用原装片，禁止普通增选</p>
        <section><h2>测光方式与固定登记</h2>
          <p data-mode="{block['mode']}"><strong>采用方式：{escape(block['mode_label'])}</strong></p>
          <p>参照片三通道透射值：{escape(ref_text)}；灯档全轮不变，每轮只实测一个通道一次。</p>
          <table><thead><tr><th>候选灯档</th><th>三通道增益</th></tr></thead>
          <tbody>{lamp_rows}</tbody></table>
        </section>
        <section><h2>当前可办动作与挡办原因</h2>
          <p class="status" data-phase="{block['phase']}">可办动作：{actions}</p>
          <ul class="blockers">{blockers}</ul>
          {_forms(block, rid)}
        </section>
        {_reading_table(block)}
        {_station_panels(offer, undelivered, urls)}
        <section><h2>右台增选</h2><p>测光轮不开放普通右侧增选；候选不足时请另开经可行性核算的测光轮。</p></section>'''


def render_light_record(record):
    light = record.data['light']
    receipts = []
    for label, receipt in (('左台', record.data['left_receipt']),
                           ('右台', record.data['right_receipt'])):
        receipts.append(
            f'<tr><th scope="row">{label}</th><td>{escape(receipt["card_id"])}</td>'
            f'<td>{escape(receipt["page_id"])}</td><td>{escape(receipt["request_id"])}</td>'
            f'<td>{escape(receipt["receipt_id"])}</td></tr>'
        )
    lamp_rows = []
    for name in light['possible_lamps']:
        color = light['colors'][name]
        conclusion = '达标' if light['conclusions'][name] else '未达标'
        lamp_rows.append(
            f'<tr><td>{escape(name)}</td><td>{"、".join(map(str, color))}</td>'
            f'<td>{conclusion}</td></tr>'
        )
    reading = light['reading']
    verdict = '达标' if light['meets_target'] else '未达标'
    return f'''
        <h1>测光结课单 {record.record_id}</h1>
        <p>测光轮 {record.data['round_id']} · 冻结校样 {record.data['proof_id']} · 方式 {escape(light['mode'])}</p>
        <p>测光对象 {escape(light['object'])} · 通道 {light['channel']} ·
           原读数请求号 {escape(reading['request_id'])} · 实读 <strong>{reading['value']}</strong>
           （{escape(reading['status'])}）</p>
        <p>共同结论：<strong data-meets="{str(light['meets_target']).lower()}">{verdict}</strong></p>
        <table><thead><tr><th>工位</th><th>实装片</th><th>原页</th><th>原请求</th><th>原执</th></tr></thead>
          <tbody>{''.join(receipts)}</tbody></table>
        <table><thead><tr><th>相符灯档</th><th>该档三通道合框值</th><th>对本次实装结论</th></tr></thead>
          <tbody>{''.join(lamp_rows)}</tbody></table>
        <p><a href="/records/{record.record_id}">按此原单号查回</a> ·
           <a href="/rounds/{record.data['round_id']}">返回测光轮</a></p>'''


def round_get(rounds, lights, records, urls, round_id, status=200):
    if lights.get_config(round_id) is None:
        return round_result(rounds, SimpleNamespace(urls=urls), round_id)
    offer, change, undelivered = rounds.read_view(round_id)
    config = lights.get_config(round_id)
    reading = lights.get_round_reading(round_id)
    check = lights.get_check(round_id)
    record_id = records.record_id_for_round(round_id)
    archived = records.read_record(record_id) if record_id is not None else None
    block = build_light_block(config, reading, check, archived, undelivered, round_id)
    payload = {
        **asdict(offer),
        'change': asdict(change) if change is not None else None,
        'undelivered': [page.page_id for page in undelivered],
        'light': block,
    }
    body = render_light_round(offer, block, undelivered, urls)
    return status, payload, body


def handle_light_round_post(rounds, lights, records, client, data):
    offer, _config, plan = open_light_round(rounds, lights, data)
    if plan.mode == MODE_ASSEMBLED:
        # 合框轮先发正式双页；到站未确认时由补送或重开续办。
        from teaching.delivery import deliver_confirmed_pages
        deliver_confirmed_pages(rounds.publication, client, offer.round_id)
    return round_get(rounds, lights, records, client.urls, offer.round_id, status=201)


def handle_light_check_post(rounds, lights, records, client, round_id, data):
    measurement = check_assembled(rounds, lights, client, round_id, data)
    _status, payload, body = round_get(rounds, lights, records, client.urls, round_id)
    # JSON 客户端按 LIGHT.md 取 measurement（同时附轮次视图）；
    # 网页客户端由同一 body 渲染完整轮次页。
    return 200, {'measurement': measurement, 'round': payload}, body


def handle_light_reading_post(rounds, lights, records, client, round_id, data):
    reading, _replayed = submit_reading(rounds, lights, client, round_id, data)
    _status, payload, body = round_get(rounds, lights, records, client.urls, round_id)
    payload = {
        'round_id': round_id,
        'reading': reading_wire(reading),
        'status': reading.status,
        'light': payload['light'],
    }
    return 200, payload, body


def handle_light_finish_post(rounds, lights, records, client, round_id, data):
    record = finish_light_round(rounds, lights, records, client, round_id, data)
    return 200, record.to_wire(), render_light_record(record)


def handle_record_get(service, record_id):
    sample = service.get_archived_sample(record_id)
    if isinstance(sample, LightRecord):
        return 200, sample.to_wire(), render_light_record(sample)
    return 200, asdict(sample), render_finished_sample(sample)
