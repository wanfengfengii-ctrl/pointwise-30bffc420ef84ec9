from dataclasses import asdict
from html import escape

from teaching.changes import request_right_change
from teaching.delivery import deliver_confirmed_pages


CHANGE_LABELS = {'pending': '待查', 'rejected': '不可开放', 'opened': '已开放'}


def render_round_result(offer, change, undelivered, urls):
    waiting = {page.page_id for page in undelivered}
    panels = []
    for label, page in (('左台', offer.left), ('右台', offer.right)):
        choices = '、'.join(map(escape, page.choices))
        link = escape(urls[page.side].rstrip('/')) + f'/bench/{page.side}/rounds/{offer.round_id}'
        arrival = '待确认到站' if page.page_id in waiting else '已确认到站'
        panels.append(f'<section><h2>{label}</h2><p>正式选项 {choices} · {arrival}</p>'
                      f'<a href="{link}">打开{label}表单</a></section>')
    status = ''
    candidate = ''
    if change is not None:
        candidate = escape(change.candidate)
        status = (f'<p class="status" data-status="{change.status}">{CHANGE_LABELS[change.status]} · '
                  f'{candidate} · {escape(change.reason)}</p>')
    rid = offer.round_id
    return f'''
        <h1>轮次 {rid}</h1><p>冻结校样 <a href="/proofs/{offer.proof_id}">{offer.proof_id}</a></p>
        {''.join(panels)}
        <form method="post" action="/rounds/{rid}/deliver"><button>补送正式页</button></form>
        <section><h2>右台增选</h2>{status}
          <form method="post" action="/rounds/{rid}/change">
            <label>右侧候选片号<input name="candidate" value="{candidate}" required></label>
            <button>办理增选</button>
          </form>
        </section>
        <section><h2>合框结课</h2>
          <form method="post" action="/rounds/{rid}/finish">
            <label>左台原请求号<input name="left_request" required></label>
            <label>右台原请求号<input name="right_request" required></label>
            <button>核验实装并签单</button>
          </form>
        </section>'''


def round_result(rounds, client, round_id, *, change_response=False, status=200):
    offer, change, undelivered = rounds.read_view(round_id)
    payload = {**asdict(offer), 'change': asdict(change) if change is not None else None,
               'undelivered': [page.page_id for page in undelivered]}
    if change_response:
        status = {'pending': 202, 'rejected': 409, 'opened': 200}[change.status]
    return status, payload, render_round_result(offer, change, undelivered, client.urls)


def handle_round_post(rounds, client, data):
    offer = rounds.open_round(data['proof_id'], data.get('left'), data.get('right'))
    deliver_confirmed_pages(rounds.publication, client, offer.round_id)
    return round_result(rounds, client, offer.round_id, status=201)


def handle_change_post(rounds, client, round_id, data):
    request_right_change(rounds, client, round_id, data.get('candidate'))
    return round_result(rounds, client, round_id, change_response=True)


def render_home():
    channels = ''.join(f'<label>通道 {index}<input name="c{index}" type="number" min="0" max="100" required></label>'
                       for index in range(3))
    bands = ''.join(
        f'<label>通道 {index} 下界<input name="lo{index}" type="number" min="0" max="100" required></label>'
        f'<label>通道 {index} 上界<input name="hi{index}" type="number" min="0" max="100" required></label>'
        for index in range(3)
    )
    lamp_groups = _lamp_form_groups()
    return f'''
        <h1>白沚科学馆透色实验</h1>
        <section><h2>馆方色卡</h2>
          <form method="post" action="/cards">
            <label>原片号<input name="card_id" required></label>
            <label>半框<select name="side"><option value="left">左</option><option value="right">右</option></select></label>
            {channels}
            <label>参考样标识<input name="reference" required></label>
            <label>参考样名称<input name="reference_label"></label>
            <button>保存修订</button>
          </form>
        </section>
        <section><h2>冻结校样</h2>
          <form method="post" action="/proofs">
            <label>左候选片号，以逗号分隔<input name="left" value="L0,L1" required></label>
            <label>右候选片号，以逗号分隔<input name="right" value="R0,R1,R2" required></label>
            <label>左基准<input name="left_baseline" value="L0" required></label>
            <label>右基准<input name="right_baseline" value="R0" required></label>
            {bands}
            <button>计算并冻结</button>
          </form>
        </section>
        <section><h2>开轮发页</h2>
          <form method="post" action="/rounds">
            <label>校样号<input name="proof_id" type="number" min="1" required></label>
            <label>左初选<input name="left" value="L0,L1" required></label>
            <label>右初选<input name="right" value="R0,R1" required></label>
            <button>开轮</button>
          </form>
        </section>
        <section><h2>开测光轮（灯档标签脱落）</h2>
          <p>从冻结校样沿用普通初选，登记 2–4 个具名候选灯档与参照片；
          系统核算装前参照与装后合框的可判通道，任一方式可行即开轮，无解返回 409 且不发页。
          灯档全轮不变，每轮只实测一个通道一次；测光轮禁普通增选。</p>
          <form method="post" action="/light-rounds">
            <label>校样号<input name="proof_id" type="number" min="1" required></label>
            <label>左初选（逗号分隔）<input name="left" value="L1" required></label>
            <label>右初选（逗号分隔）<input name="right" value="R1" required></label>
            <label>参照片通道 0<input name="ref0" type="number" min="0" max="100" value="1" required></label>
            <label>参照片通道 1<input name="ref1" type="number" min="0" max="100" value="1" required></label>
            <label>参照片通道 2<input name="ref2" type="number" min="0" max="100" value="100" required></label>
            {lamp_groups}
            <button>核算并开测光轮</button>
          </form>
        </section>'''


def _lamp_form_groups():
    groups = []
    for index in range(4):
        groups.append(
            f'''<fieldset style="border:1px solid #b9cec6;border-radius:.5rem;padding:.4rem .8rem;margin:.3rem 0">
              <legend>候选灯档 {index + 1}（未用整组留空）</legend>
              <label>灯档名称<input name="lamp{index}_name" placeholder="如 A"></label>
              <label>增益通道 0<input name="lamp{index}_c0" type="number" min="0" max="100"></label>
              <label>增益通道 1<input name="lamp{index}_c1" type="number" min="0" max="100"></label>
              <label>增益通道 2<input name="lamp{index}_c2" type="number" min="0" max="100"></label>
            </fieldset>'''
        )
    return ''.join(groups)
