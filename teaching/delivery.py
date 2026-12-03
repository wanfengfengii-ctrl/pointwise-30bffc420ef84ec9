import json
from dataclasses import asdict
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from bench.changeover import StationSettlement
from bench.receipts import MountReceipt
from materials.frames import LEFT
from teaching.publication import PageOffer


class StationUnavailable(Exception):
    pass


class StationClient:
    def __init__(self, urls, key, timeout=2.0):
        self.urls = urls
        self.key = key
        self.timeout = timeout

    def _exchange(self, side, path, payload=None, *, missing_ok=False):
        headers = {'Accept': 'application/json', 'X-Station-Key': self.key}
        body = None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request = Request(self.urls[side].rstrip('/') + path, data=body, headers=headers)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.load(response)
                if not isinstance(result, dict):
                    raise ValueError('工位响应不是对象')
                return result
        except HTTPError as error:
            code = error.code
            error.close()
            if missing_ok and code == 404:
                return None
            raise StationUnavailable(f'{side} 工位未返回确定事实') from error
        except (URLError, OSError, HTTPException, ValueError) as error:
            raise StationUnavailable(f'{side} 工位未返回确定事实') from error

    def deliver_page(self, page):
        result = self._exchange(page.side, '/internal/pages', asdict(page))
        try:
            received = PageOffer.from_wire(result)
        except (KeyError, TypeError, ValueError) as error:
            raise StationUnavailable('工位发页回执无法核实') from error
        if received != page:
            raise StationUnavailable('工位发页回执与正式页不符')

    def resolve_change(self, inquiry):
        result = self._exchange(LEFT, '/internal/change', asdict(inquiry))
        try:
            return StationSettlement.from_wire(result)
        except (KeyError, TypeError, ValueError) as error:
            raise StationUnavailable('工位换样回执无法核实') from error

    def read_receipt(self, side, request_id):
        result = self._exchange(side, '/internal/receipts/' + quote(request_id, safe=''), missing_ok=True)
        if result is None:
            return None
        try:
            return MountReceipt(**result)
        except TypeError as error:
            raise StationUnavailable('工位原执格式无法核实') from error


def deliver_confirmed_pages(publication, client, round_id=None):
    delivered = []
    blocked = set()
    for page in publication.list_undelivered(round_id):
        route = page.round_id, page.side
        if route in blocked:
            continue
        try:
            client.deliver_page(page)
        except StationUnavailable:
            blocked.add(route)
            continue
        publication.mark_delivered(page.page_id)
        delivered.append(page.page_id)
    return tuple(delivered)
