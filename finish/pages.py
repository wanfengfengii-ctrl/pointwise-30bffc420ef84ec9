from dataclasses import asdict
from html import escape


def render_finished_sample(sample):
    result = sample.assembly
    color = '、'.join(str(value) for value in result.color)
    rows = []
    for label, receipt in (('左台', result.left_receipt), ('右台', result.right_receipt)):
        rows.append(f'<tr><th scope="row">{label}</th><td>{escape(receipt.card_id)}</td>'
                    f'<td>{escape(receipt.page_id)}</td><td>{escape(receipt.request_id)}</td>'
                    f'<td>{escape(receipt.receipt_id)}</td></tr>')
    return f'''
        <h1>结课单 {sample.record_id}</h1>
        <p>轮次 {result.round_id} · 冻结校样 {result.proof_id}</p>
        <p>观察色 <strong>{color}</strong> · {'达到目标' if result.meets_target else '未达到目标'}</p>
        <table><thead><tr><th>工位</th><th>实装片</th><th>原页</th><th>原请求</th><th>原执</th></tr></thead>
          <tbody>{''.join(rows)}</tbody></table>
        <p><a href="/records/{sample.record_id}">按此单号查档</a></p>'''


def handle_finish_post(service, round_id, data):
    sample = service.finish_round(round_id, data.get('left_request'), data.get('right_request'))
    return 200, asdict(sample), render_finished_sample(sample)


def handle_archive_get(service, record_id):
    sample = service.get_archived_sample(record_id)
    return 200, asdict(sample), render_finished_sample(sample)
