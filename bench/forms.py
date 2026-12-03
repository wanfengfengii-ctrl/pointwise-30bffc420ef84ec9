from dataclasses import asdict
from html import escape

from bench.mounts import MountCommand
from materials.cards import required_text


def render_bench_form(page, live_choices, mounted):
    header = f'<h1>{escape(page.side)} 工位</h1><p>轮次 {page.round_id} · 校样 {page.proof_id} · 第 {page.edition} 页</p>'
    if mounted is not None:
        return (header + f'<p>已装 {escape(mounted.card_id)}。原请求号 '
                f'<strong>{escape(mounted.request_id)}</strong>。</p>')
    options = ''.join(f'<option value="{escape(card)}">{escape(card)}</option>' for card in live_choices)
    return header + f'''
        <form method="post" action="/bench/{page.side}/mount">
          <input type="hidden" name="round_id" value="{page.round_id}">
          <input type="hidden" name="page_id" value="{escape(page.page_id)}">
          <label>色片<select name="card_id" required>{options}</select></label>
          <label>原请求号<input name="request_id" required autocomplete="off"></label>
          <button>装入半框</button>
        </form>'''


def handle_bench_page(options, mounts, round_id):
    with options.db:
        options.db.execute('BEGIN')
        page = options.get_page(round_id)
        if page is None:
            raise LookupError('本站尚未领页，未开放')
        mounted = mounts.get_mount(round_id)
        choices = options.list_live_choices(round_id, page.page_id) if mounted is None else ()
    payload = {'page': asdict(page), 'live_choices': choices,
               'mounted': asdict(mounted) if mounted is not None else None}
    return 200, payload, render_bench_form(page, choices, mounted)


def _receipt_result(receipt):
    body = (f'<h1>实装原执</h1><p>轮次 {receipt.round_id} · 校样 {receipt.proof_id}</p>'
            f'<p>实际片号 <strong>{escape(receipt.card_id)}</strong></p>'
            f'<p>原请求号 {escape(receipt.request_id)} · 原执 {escape(receipt.receipt_id)}</p>'
            f'<a href="/bench/{receipt.side}/rounds/{receipt.round_id}">返回本站轮次</a>')
    return 200, asdict(receipt), body


def handle_mount_post(mounts, data):
    command = MountCommand(data['round_id'], required_text(data.get('page_id'), '本站页号'),
                           required_text(data.get('card_id'), '所选片号'),
                           required_text(data.get('request_id'), '原请求号'))
    return _receipt_result(mounts.mount_card(command))


def handle_receipt_get(receipts, request_id):
    receipt = receipts.get_receipt(request_id)
    if receipt is None:
        raise LookupError('尚无实装结果')
    return _receipt_result(receipt)
