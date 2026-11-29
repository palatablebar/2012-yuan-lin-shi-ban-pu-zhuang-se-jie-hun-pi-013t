from math import ceil, floor
from ..settings import SPEC


def evaluate(row, signals, y, limit, slack):
    a, b, c, d = signals
    if y > limit:
        return y, 0, '隔离重验色阶', '局部密度偏离'
    return max(0, limit - y), 1, '同色阶拣配', None
