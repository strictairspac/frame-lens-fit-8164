PROFILE = {
    'title': '对瞳配镜台·双眼镜坯配套',
    'summary': '对瞳的两间验配店从固定备货柜取素镜坯和镜架。配镜员先核对单眼量距、装配高度和磨边余量，再把同店有货且左右眼都能切出的组合交给装配台。',
    'direction': '光学装配约束下的互补配套与稀疏库存更新',
    'object': '双眼镜坯规格、架型和同柜库存快照',
    'outcome': '含左右眼最小坯径、同店货位及冻结凭证的镜架镜坯装配篮',
    'workflow': [
        '08:45 北柜依据 M42 到货行刷新一款素镜坯，其他货号保留原库存版本。',
        '09:10 输入单眼瞳距和装配高度，分别核对左右眼需要的毛坯直径。',
        '09:12 操作台显示同店在手可用的完整篮子与镀层选项。',
        '09:16 选择轻架方案并冻结一只镜架及两片镜坯。',
        '10:05 盘点发现柜位数量减少，后续装配首选切到另一款镜坯。',
        '10:30 顾客改变选择后撤销冻结单，装配台恢复可用件数。',
    ],
}

POLICY = {'edge_tenth_mm': 20, 'limit': 8, 'frame_styles': ['light', 'sport'], 'maximum_shift': 230}
OTHER_POLICY = dict(POLICY, edge_tenth_mm=32)

RECORDS = [
    {'id': 'FRAME-42', 'kind': 'frame', 'title': '轻架 48', 'tags': ['light', '轻架'], 'style': 'light',
     'store': 'north', 'qty': 4, 'count_revision': 8, 'desk': 'N-F2', 'price': 16000,
     'eye_width': 480, 'bridge': 180, 'height': 330, 'effective_diameter': 515},
    {'id': 'FRAME-57', 'kind': 'frame', 'title': '运动架 53', 'tags': ['sport', '运动架'], 'style': 'sport',
     'store': 'north', 'qty': 2, 'count_revision': 3, 'desk': 'N-F4', 'price': 22000,
     'eye_width': 530, 'bridge': 200, 'height': 420, 'effective_diameter': 580},
    {'id': 'LENS-65', 'kind': 'lens', 'title': '65 毫米防反射毛坯', 'store': 'north', 'qty': 4,
     'count_revision': 8, 'desk': 'N-L2', 'price': 9500, 'diameter': 650, 'coating': 'ar',
     'sphere_min': -500, 'sphere_max': 300, 'cylinder_min': -200, 'cylinder_max': 0},
    {'id': 'LENS-70', 'kind': 'lens', 'title': '70 毫米防反射毛坯', 'store': 'north', 'qty': 6,
     'count_revision': 8, 'desk': 'N-L3', 'price': 12500, 'diameter': 700, 'coating': 'ar',
     'sphere_min': -600, 'sphere_max': 400, 'cylinder_min': -300, 'cylinder_max': 0},
    {'id': 'LENS-S-65', 'kind': 'lens', 'title': '南柜 65 毫米防反射毛坯', 'store': 'south', 'qty': 12,
     'count_revision': 10, 'desk': 'S-L7', 'price': 7500, 'diameter': 650, 'coating': 'ar',
     'sphere_min': -500, 'sphere_max': 300, 'cylinder_min': -200, 'cylinder_max': 0},
    {'id': 'LENS-ONE', 'kind': 'lens', 'title': '单片备用 62', 'store': 'north', 'qty': 1,
     'count_revision': 8, 'desk': 'N-L1', 'price': 8500, 'diameter': 620, 'coating': 'ar',
     'sphere_min': -500, 'sphere_max': 300, 'cylinder_min': -200, 'cylinder_max': 0},
]

BASE_QUERY = {'text': 'light', 'store': 'north', 'coating': 'ar', 'budget_cents': 45000,
              'right': {'pd': 315, 'height': 175, 'sphere': -125, 'cylinder': -25},
              'left': {'pd': 310, 'height': 168, 'sphere': -150, 'cylinder': 0}}
DEMOS = [(BASE_QUERY, 'FRAME-42:LENS-65'),
         ({**BASE_QUERY, 'text': '运动架', 'budget_cents': 52000,
           'right': dict(BASE_QUERY['right'], pd=330, height=200),
           'left': dict(BASE_QUERY['left'], pd=330, height=210)}, 'FRAME-57:LENS-70'),
         ({**BASE_QUERY, 'budget_cents': 20000}, None),
         ({**BASE_QUERY, 'store': 'south'}, None)]
COMMANDS = {
    'count_stock': '按单一货号的盘点修订更正一个货位，保留其他货位版本。',
    'hold_fit': '复核左右眼匹配与整篮库存后，冻结一架两片。',
    'cancel_hold': '撤销取料凭证，使本单冻结的货量重新可用。',
}
VIEWER_COMMANDS = {'hold_fit', 'cancel_hold'}
PUBLISHER_COMMANDS = {'count_stock'}
