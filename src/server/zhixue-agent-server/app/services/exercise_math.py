"""Check supported calculation and traversal exercises independently of the model."""
from fractions import Fraction
from decimal import Decimal, localcontext
import heapq
import re
import unicodedata


_NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:/\d+)?%?"
_VALUES = rf"{_NUMBER}(?:[\s,、;]+{_NUMBER})+"
_WEIGHTS = r"(?:权值|权重|频率|频数|weights?|frequencies)"
_WEIGHT_PREFIX = rf"{_WEIGHTS}\s*(?:集合|序列)?\s*(?:(?:分别|依次)\s*)?(?:(?:为|是|are|is)\s*)?[:=]?\s*"
_LABEL = re.compile(r"^\s*[A-D]\s*[.、:：]\s*", re.I)


def _number(text):
    text = text.strip()
    if not re.fullmatch(_NUMBER, text) or len(text) > 32:
        return None
    try:
        return Fraction(text.rstrip('%')) / (100 if text.endswith('%') else 1)
    except (ValueError, ZeroDivisionError):
        return None


def _option_number(option):
    text = unicodedata.normalize('NFKC', str(option))
    body = _LABEL.sub('', text).strip()
    match = re.fullmatch(rf"(?:WPL\s*[=:]\s*)?({_NUMBER})(?:\s*(?:位|比特|bits?))?", body, re.I)
    return _number(match[1]) if match else None


def _display(value):
    if value.denominator == 1:
        return str(value.numerator)
    denominator = value.denominator
    for factor in (2, 5):
        while denominator % factor == 0:
            denominator //= factor
    if denominator != 1:
        return str(value)
    with localcontext() as context:
        context.prec = 100
        return format(Decimal(value.numerator) / Decimal(value.denominator), 'f').rstrip('0').rstrip('.')


def _huffman_wpl(item):
    """Return an exact total and derivation; reject ambiguous numerical variants."""
    stem = unicodedata.normalize('NFKC', str(item.get('stem', '')))
    context = stem + ' ' + str(item.get('knowledgePointName', ''))
    if not re.search(r'哈夫曼|霍夫曼|huffman|最优二叉树', context, re.I) or not re.search(r'带权路径长度|(?<![a-z])WPL(?![a-z])', stem, re.I):
        return None
    values = [_option_number(option) for option in item.get('options', [])]
    if not any(value is not None for value in values):
        return None
    if len(values) != 4 or any(value is None for value in values):
        raise ValueError('Unsupported WPL options')
    if re.search(r'平均|子树|最大|增加|减少|变化|之差|归一|(?:[3-9]\d*|[12]\d+|[三四五六七八九十百多kdmn])-?\s*(?:叉|元)|ternary|非最优|不是.*哈夫曼|不采用.*哈夫曼', stem, re.I):
        raise ValueError('Unsupported WPL variant')
    continuation = rf'[\d./%eE]|\s*(?:[,、;]|和|及|与|以及)\s*{_NUMBER}'
    pattern = rf'{_WEIGHT_PREFIX}(?:[{{\[(]\s*({_VALUES})\s*[}}\])]|({_VALUES})(?!{continuation}))'
    lists = [bracketed or bare for bracketed, bare in re.findall(pattern, stem, re.I)]
    if len(lists) != 1:
        raise ValueError('Ambiguous WPL weights')
    weights = [_number(part) for part in re.split(r'[\s,、;]+', lists[0].strip())]
    if not 2 <= len(weights) <= 64 or any(value is None or value < 0 for value in weights):
        raise ValueError('Invalid WPL weights')
    heap = weights[:]
    heapq.heapify(heap)
    total, steps = Fraction(0), []
    while len(heap) > 1:
        left, right = heapq.heappop(heap), heapq.heappop(heap)
        merged = left + right
        total += merged
        steps.append(f'{_display(left)}+{_display(right)}={_display(merged)}')
        heapq.heappush(heap, merged)
    explanation = ('每次合并当前最小的两个权值：' + '；'.join(steps) +
                   '。带权路径长度等于各次合并权值之和，WPL=' +
                   '+'.join(step.split('=')[1] for step in steps) + '=' + _display(total) + '。')
    return total, values, explanation


_ORDER = re.compile(r'([先前中后])序(?:遍历)?(?:的)?(?:节点|结点)?(?:结果|序列|次序)?')
_SYMBOLS = r'[A-Za-z0-9](?:[\s,、]*[A-Za-z0-9]){1,63}'
_GIVEN = re.compile(r'^\s*(?:为|是|等于)?\s*[:=]?\s*[“"\x60(\[]?\s*(' + _SYMBOLS + r')(?![A-Za-z0-9])')


def _traversal_answer(item):
    """Solve direct in-order + pre/post-order questions with distinct one-character labels."""
    stem = unicodedata.normalize('NFKC', str(item.get('stem', '')))
    if '中序' not in stem or re.search(r'不可能|错误|不是|不正确|镜像|反转|交换|逆序|倒序|多叉', stem):
        return None
    orders = list(_ORDER.finditer(stem))
    if len(orders) != 3 or {m[1].replace('先', '前') for m in orders} != {'前', '中', '后'}:
        return None
    given = {}
    for match in orders[:2]:
        value = _GIVEN.match(stem[match.end():])
        if not value:
            return None
        given[match[1].replace('先', '前')] = re.sub(r'[\s,、]', '', value[1])
    if '中' not in given or _GIVEN.match(stem[orders[-1].end():]):
        return None
    inorder = given['中']
    pre = '前' in given
    other = given['前' if pre else '后']
    if len(inorder) != len(set(inorder)) or sorted(inorder) != sorted(other):
        raise ValueError('Mismatched or repeated node labels')

    def convert(middle, seq):
        if not middle:
            return ''
        root = seq[0] if pre else seq[-1]
        split = middle.index(root)  # Fails when a node was assigned to the wrong subtree.
        children = seq[1:] if pre else seq[:-1]
        left = convert(middle[:split], children[:split])
        right = convert(middle[split + 1:], children[split:])
        return left + right + root if pre else root + left + right

    expected = convert(inorder, other)
    options = item.get('options') or []
    matches = []
    for i, raw in enumerate(options):
        option = _LABEL.sub('', unicodedata.normalize('NFKC', str(raw))).strip(' “"\x60”。')
        if re.sub(r'[\s,、]', '', option) == expected:
            matches.append(i)
    if len(options) != 4 or len(matches) != 1:
        raise ValueError('No unique correct traversal option')
    root = other[0] if pre else other[-1]
    order, position, target, rule = (('前序', '首', '后序', '左、右、根') if pre else
                                     ('后序', '末', '前序', '根、左、右'))
    explanation = (f'{order}序列的{position}个结点 {root} 是根。在中序序列中按根划分左右子树，'
                   f'对子树递归划分，按“{rule}”访问，得到{target}序列 {expected}。')
    return 'ABCD'[matches[0]], explanation


def normalize_calculation(item):
    """Repair unambiguous new answers only before they are issued or stored."""
    try:
        traversal = _traversal_answer(item)
        if traversal:
            return dict(item, answerKey=traversal[0], explanation=traversal[1])
        result = _huffman_wpl(item)
    except ValueError:
        return None
    if result is None:
        return item
    total, values, explanation = result
    if len(set(values)) != 4:
        return None
    corrected = dict(item, options=list(item['options']), explanation=explanation)
    if total in values:
        index = values.index(total)
    else:
        answer = item.get('answerKey')
        if answer not in ('A', 'B', 'C', 'D'):
            return None
        index = 'ABCD'.index(answer)
        corrected['options'][index] = f'{"ABCD"[index]}. {_display(total)}'
    corrected['answerKey'] = 'ABCD'[index]
    return corrected


def calculation_is_valid(item):
    """Check stored questions without changing anything already shown to a user."""
    try:
        traversal = _traversal_answer(item)
        if traversal:
            return traversal[0] == item.get('answerKey')
        result = _huffman_wpl(item)
    except ValueError:
        return False
    if result is None:
        return True
    total, values, _ = result
    answer = str(item.get('answerKey', ''))
    return (len(set(values)) == 4 and values.count(total) == 1 and answer in ('A', 'B', 'C', 'D')
            and values['ABCD'.index(answer)] == total)


def calculation_explanation(item):
    try:
        traversal = _traversal_answer(item)
        if traversal:
            return traversal[1] if traversal[0] == item.get('answerKey') else ''
        result = _huffman_wpl(item)
    except ValueError:
        return ''
    return result[2] if result is not None and calculation_is_valid(item) else ''
