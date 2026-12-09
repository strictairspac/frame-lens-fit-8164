from .engine import baskets, reserved_units
from .geometry import object_key, validate_policy, whole


def count_stock(payload, records, context):
    if context['role'] != 'publisher':
        raise ValueError('库存确认需要配镜复核权限')
    sku = object_key(payload.get('sku'), '货号')
    target = next((row for row in records if row['id'] == sku and row['kind'] in {'frame', 'lens'}), None)
    if target is None or target['store'] != payload.get('store'):
        raise ValueError('没有该门店的货位')
    revision = whole(payload.get('count_revision'), '盘点修订', 1, 10_000_000)
    if revision <= target['count_revision']:
        raise ValueError('盘点修订滞后或重复')
    quantity = whole(payload.get('qty'), '实际在手数', 0, 1_000_000)
    overbooked = max(0, reserved_units(records)[sku] - quantity)
    return {'changes': [dict(target, qty=quantity, count_revision=revision)],
            'response': {'sku': sku, 'count_revision': revision, 'qty': quantity, 'reservation_deficit': overbooked}}


def hold_fit(payload, records, policy, context):
    key = object_key(payload.get('hold'), '冻结单')
    if any(row['id'] == key for row in records):
        raise ValueError('冻结单号已有记录')
    item = object_key(payload.get('basket'), '装配篮')
    query = payload.get('query')
    if not isinstance(query, dict):
        raise ValueError('冻结装配篮必须带原始配套查询')
    choices, _ = baskets(query, records, policy)
    basket = next((row for row in choices if row['id'] == item), None)
    if basket is None:
        raise ValueError('装配篮已不能整套备货')
    for field in ('frame_count_revision', 'lens_count_revision'):
        expected = whole(payload.get(field), '选择时的盘点修订', 1, 10_000_000)
        if expected != basket[field]:
            raise ValueError('选择时的盘点修订已经变化')
    hold = {'id': key, 'kind': 'hold', 'owner': context['actor'], 'state': 'held', 'store': basket['store'],
            'frame': basket['frame'], 'lens': basket['lens'], 'cost_cents': basket['cost_cents'],
            'frame_count_revision': basket['frame_count_revision'], 'lens_count_revision': basket['lens_count_revision']}
    return {'changes': [hold], 'response': {'hold': key, 'state': 'held', 'basket': basket}}


def cancel_hold(payload, records, context):
    key = object_key(payload.get('hold'), '冻结单')
    row = next((row for row in records if row.get('kind') == 'hold' and row['id'] == key), None)
    if row is None or row['owner'] != context['actor'] and context['role'] != 'publisher':
        raise ValueError('未找到本店员的冻结单')
    if row['state'] != 'held':
        raise ValueError('冻结单已经撤销')
    return {'changes': [dict(row, state='cancelled', cancelled_by=context['actor'])],
            'response': {'hold': key, 'released_frame_units': 1, 'released_lens_units': 2}}


def apply(command, payload, records, policy, context):
    validate_policy(policy)
    if command == 'count_stock':
        return count_stock(payload, records, context)
    if command == 'hold_fit':
        return hold_fit(payload, records, policy, context)
    if command == 'cancel_hold':
        return cancel_hold(payload, records, context)
    raise ValueError('未知配镜操作')
