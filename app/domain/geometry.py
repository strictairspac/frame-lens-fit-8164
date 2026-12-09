from dataclasses import dataclass
from math import isqrt
import re
import unicodedata


KEY = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._:-]{0,79}\Z')


def object_key(value, label):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise ValueError(f'{label}编号无效')
    return value


def whole(value, label, first, last):
    if type(value) is not int or not first <= value <= last:
        raise ValueError(f'{label}应为 {first} 至 {last} 之间的整数')
    return value


def normalize(value):
    if not isinstance(value, str) or len(value) > 60:
        raise ValueError('镜架查询词须为最多 60 字符的文本')
    return unicodedata.normalize('NFKC', value).strip().casefold()


@dataclass(frozen=True)
class Eye:
    pd: int
    height: int
    sphere: int
    cylinder: int

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict):
            raise ValueError('左右眼均须提供量距、装配高度与处方')
        pd = whole(value.get('pd'), '单眼瞳距', 200, 420)
        height = whole(value.get('height'), '装配高度', 50, 550)
        sphere = whole(value.get('sphere'), '球镜', -1600, 1000)
        cylinder = whole(value.get('cylinder'), '柱镜', -600, 600)
        if sphere % 25 or cylinder % 25:
            raise ValueError('球柱镜应在 25 单位的处方格上')
        if cylinder > 0:
            sphere += cylinder
            cylinder = -cylinder
        return cls(pd, height, sphere, cylinder)


@dataclass(frozen=True)
class FitRequest:
    text: str
    store: str
    coating: str
    budget: int
    eyes: tuple

    @classmethod
    def from_query(cls, query):
        return cls(normalize(query.get('text', '')), object_key(query.get('store'), '门店'),
                   object_key(query.get('coating'), '镀层'), whole(query.get('budget_cents'), '预算分', 1, 10_000_000),
                   (Eye.parse(query.get('right')), Eye.parse(query.get('left'))))


def ceil_sqrt(square):
    integer = isqrt(square)
    return integer + (integer * integer != square)


def diameter_for(frame, eye, policy):
    if not 30 <= eye.height <= frame['height'] - 30:
        return None
    # Compute in half tenths of a millimeter to preserve odd boxed dimensions.
    dx2 = frame['eye_width'] + frame['bridge'] - 2 * eye.pd
    dy2 = 2 * eye.height - frame['height']
    displacement_twice = ceil_sqrt(dx2 * dx2 + dy2 * dy2)
    if displacement_twice > policy['maximum_shift'] * 2:
        return None
    return frame['effective_diameter'] + displacement_twice + policy['edge_tenth_mm']


def prescription_fits(lens, eye):
    return (lens['sphere_min'] <= eye.sphere <= lens['sphere_max'] and
            lens['cylinder_min'] <= eye.cylinder <= lens['cylinder_max'])


def validate_policy(policy):
    whole(policy.get('edge_tenth_mm'), '磨边余量', 1, 100)
    whole(policy.get('limit'), '结果上限', 1, 30)
    whole(policy.get('maximum_shift'), '最大移心量', 1, 300)
    if not isinstance(policy.get('frame_styles'), list) or not policy['frame_styles']:
        raise ValueError('需要有效架型清单')
