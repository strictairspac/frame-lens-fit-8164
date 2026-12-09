from collections import Counter

from .geometry import FitRequest, diameter_for, normalize, prescription_fits, validate_policy


def reserved_units(records):
    reserved = Counter()
    for row in records:
        if row.get('kind') == 'hold' and row['state'] == 'held':
            reserved[row['frame']] += 1
            reserved[row['lens']] += 2
    return reserved


def stock_available(row, reserved):
    return max(0, row['qty'] - reserved[row['id']])


def estimate_basket(frame, lens, diameters, request, reserved):
    if lens['coating'] != request.coating or lens['diameter'] < max(diameters):
        return None, '坯径或镀层不匹配'
    if not all(prescription_fits(lens, eye) for eye in request.eyes):
        return None, '球柱镜度数超品规'
    if stock_available(lens, reserved) < 2:
        return None, '同柜镜坯不足两片'
    cost = frame['price'] + 2 * lens['price']
    if cost > request.budget:
        return None, '篮子超出预算'
    return {
        'id': f"{frame['id']}:{lens['id']}", 'store': frame['store'], 'frame': frame['id'], 'lens': lens['id'],
        'frame_desk': frame['desk'], 'lens_desk': lens['desk'], 'cost_cents': cost,
        'frame_count_revision': frame['count_revision'], 'lens_count_revision': lens['count_revision'],
        'blank_diameter': lens['diameter'], 'right_min_diameter': diameters[0], 'left_min_diameter': diameters[1],
        'complete_baskets': min(stock_available(frame, reserved), stock_available(lens, reserved) // 2),
    }, None


def baskets(query, records, policy):
    validate_policy(policy)
    request = FitRequest.from_query(query)
    reserved = reserved_units(records)
    local = [row for row in records if row.get('store') == request.store]
    lens_rows = [row for row in local if row['kind'] == 'lens']
    items, excluded = [], Counter()
    for frame in local:
        if frame['kind'] != 'frame' or frame['style'] not in policy['frame_styles']:
            continue
        terms = [frame['style'], frame['title'], *frame.get('tags', [])]
        if request.text and not any(request.text in normalize(term) for term in terms):
            continue
        if not stock_available(frame, reserved):
            excluded['同柜镜架不足'] += 1
            continue
        diameters = [diameter_for(frame, eye, policy) for eye in request.eyes]
        if None in diameters:
            excluded['装配点超框'] += 1
            continue
        for lens in lens_rows:
            candidate, reason = estimate_basket(frame, lens, diameters, request, reserved)
            if candidate:
                items.append(candidate)
            else:
                excluded[reason] += 1
    items.sort(key=lambda row: (row['cost_cents'], max(row['right_min_diameter'], row['left_min_diameter']),
                                row['blank_diameter'], row['id']))
    return items, excluded


def evaluate(query, records, policy, context):
    items, excluded = baskets(query, records, policy)
    return {'items': items[:policy['limit']], 'compatible_baskets': len(items), 'excluded': dict(excluded)}
