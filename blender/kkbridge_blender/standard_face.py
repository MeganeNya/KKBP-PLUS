"""Faces that use the names of the trade instead of one shape per expression: the facial units of ARKit, Daz FACS,
Character Creator, MetaHuman and VRoid. A Koikatsu expression is then a mix of several units, left and right."""
import ast
import math
import operator
import re

# unit: (names without prefix, side, spaces or case; sign). The first list that is found wins.
UNITS = {
    'blink': [(r'eyes?(?:blink|closed?|shut)', 1)],
    'squint': [(r'eyes?squint(?:inner)?', 1)],
    'wide': [(r'eyes?widen?', 1)],
    'brow_down': [(r'brows?(?:down|drop|lower(?:er)?)', 1), (r'brows?updown', -1)],
    'brow_in': [(r'brows?(?:innerup(?:down)?|raisein(?:ner)?|inup)', 1)],
    'brow_out': [(r'brows?(?:outerup(?:down)?|raiseout(?:er)?|outup)', 1)],
    'brow_up': [(r'brows?(?:up|raise|updown)', 1)],
    'cheek': [(r'cheeks?(?:squint|raise)|eyecheekraise|cheekeyeflex', 1)],
    'jaw': [(r'jawopen|mouthopen|openmouth|openjaw', 1)],
    'smile': [(r'(?:mouth|lips?)smile(?:simple)?|mouthcornerpull|mouthsmilewiden', 1), (r'mouthcornerupdown|mouthcornermoveupdown', 1)],
    'frown': [(r'(?:mouth|lips?)?frown|mouthcornerdepress', 1), (r'mouthcornerupdown|mouthcornermoveupdown', -1)],
    'funnel': [(r'(?:mouth|lips?)funnel', 1)],
    'pucker': [(r'(?:mouth|lips?)?(?:pucker|purse)|mouthlipspurse', 1), (r'mouthnarrow', 1)],
    'stretch': [(r'(?:mouth|lips?)(?:stretch|widen?)', 1)],
    'press': [(r'(?:mouth|lips?)(?:press|tight|lipstight|lipspress)', 1)],
    'lower_down': [(r'mouth(?:lowerdown|bottomlipdown|downlower|lowerlipdepress)', 1)],
    'upper_up': [(r'mouth(?:upperup|toplipup|upupper|upperlipraise)', 1)],
    'sneer': [(r'nose(?:sneer|wrinkler?|scrunch)', 1)],
    'tongue': [(r'tongueout', 1)],
}
# Koikatsu channel: units it needs. The mouth opens on its own channel (mouth_open), so vowels only shape the lips.
MIX = {
    'eye_smile': [('squint', .6), ('cheek', .8), ('blink', .2)],
    'eye_angry': [('squint', .5)],
    'eye_sad': [('squint', .2), ('blink', .2)],
    'eye_surprise': [('wide', 1.0)],
    'eye_narrow': [('squint', .8), ('blink', .15)],
    'eye_shy': [('squint', .3), ('blink', .2)],
    'vowel_a': [('lower_down', .35), ('upper_up', .25)],
    'vowel_i': [('stretch', .5), ('lower_down', .3), ('smile', .15)],
    'vowel_u': [('pucker', .8), ('funnel', .2)],
    'vowel_e': [('stretch', .35), ('lower_down', .3)],
    'vowel_o': [('funnel', .7), ('pucker', .2)],
    'vowel_n': [('press', .4)],
    'mouth_smile': [('smile', .9)],
    'mouth_sad': [('frown', .8)],
    'mouth_angry': [('frown', .6), ('sneer', .5)],
    'mouth_surprise': [('funnel', .35)],
    'kiss': [('pucker', 1.0)],
    'tongue': [('tongue', 1.0)],
    'mouth_open': [('jaw', 1.0)],
    'brow_angry': [('brow_down', 1.0)],
    'brow_worried': [('brow_in', 1.0)],
    'brow_up': [('brow_in', .8), ('brow_out', 1.0)],
    'brow_smug': [('brow_out', .8)],
    'brow_flat': [('brow_down', .4)],
}


def clean(name):
    """(name without prefix nor side, side, half 'U'|'D'|'', rank). Rank: the lower, the more it moves the whole
    face (a control before its shape); None for correctives, which do nothing on their own."""
    text = re.sub(r'\(fin\)$', '', re.sub(r'^.*__', '', name))
    text = re.sub(r'_(?:HD|div\d*)(?=_|$)', '', text)
    if re.match(r'(?:facs_cbs|e?JCM|e?PHM|PBM|p?JCM)', text):
        return None
    rank = 1
    m = re.match(r'(?i)facs_(?:(ctrl|jnt|bs)_)?', text)
    if m:
        rank = {'ctrl': 0, None: 2}.get(m.group(1) and m.group(1).lower(), 3)
    else:
        m = re.match(r'(?i)e?ctrl(?:_expressions)?_?', text)
        rank = 0 if m else 1
        m = m or re.match(r'A\d\d_', text)
        if m and rank:
            rank = 2
    text = text[m.end():] if m else text
    side = half = ''
    m = (re.search(r'(?i)[_.\- ]?(left|right)$', text) or re.search(r'(?:[_.\- ]|(?<=[a-z]))([UD]?)([LR])$', text)
         or re.search(r'[_. ]()([lr])$', text))
    if m:
        side, half = m.groups()[-1][0].upper(), m.group(1) if len(m.groups()) == 2 else ''
        text = text[:m.start()]
    else:
        m = re.match(r'(?i)(left|right)[_. ]?(?=\w)|([lr])_(?=\w)', text)
        if m:
            side, text = (m.group(1) or m.group(2))[0].upper(), text[m.end():]
    return re.sub(r'[\s_\-.:()]+', '', text).casefold(), side, half, rank


def units(names):
    """{unit: {'L'|'R'|'': [(name, sign)]}} of the names that are facial units."""
    known = {n: c for n in names if (c := clean(n))}
    found = {}
    for unit, options in UNITS.items():
        for pattern, sign in options:
            best = {}
            for name, (core, side, half, rank) in known.items():
                if re.fullmatch(pattern, core):
                    best.setdefault(side, []).append((rank, core, len(name), name, half))
            if not best:
                continue
            sides = {}
            for side, some in best.items():
                some.sort()
                rank, core = some[0][:2]
                same = [s for s in some if s[:2] == (rank, core)]
                halves = {s[4]: s[3] for s in reversed(same)}       # MetaHuman: funnel_UL and funnel_DL go together
                sides[side] = [(n, sign) for h, n in sorted(halves.items()) if h] if len(halves) > 1 else [(some[0][3], sign)]
            found[unit] = sides
            break
    return found


def is_standard(found):
    """Enough units to trust them: eyes or jaw, and several more."""
    return len(found) >= 5 and bool({'blink', 'jaw', 'squint'} & set(found))


def rows(found, channel):
    """[(name, amount)] of a channel with those units; empty if the face cannot make it."""
    def both(unit):
        sides = found.get(unit, {})
        if 'L' in sides or 'R' in sides:
            return sides.get('L', []) + sides.get('R', [])
        return sides.get('', [])

    if channel in ('blink_L', 'blink_R'):
        own = found.get('blink', {})
        side = channel[-1]
        if side in own:
            return [(n, sign) for n, sign in own[side]]
        return [(n, sign * .5) for n, sign in own.get('', [])]      # one for both eyes: each closes half
    mix = MIX.get(channel, [])
    if channel in ('brow_up', 'brow_worried', 'brow_smug') and not {'brow_in', 'brow_out'} & set(found):
        mix = [('brow_up', {'brow_up': 1.0, 'brow_worried': .5, 'brow_smug': .6}[channel])]
    main = mix[0][0] if mix else None
    if channel not in ('eye_smile', 'eye_sad', 'eye_shy', 'eye_narrow', 'vowel_a', 'brow_up') and main not in found:
        return []
    return [(name, round(sign * amount, 3)) for unit, amount in mix for name, sign in both(unit)]


# ---------------------------------------------------------------- driver expressions

MATHS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
         ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Lt: operator.lt, ast.LtE: operator.le,
         ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}
CALLS = {'min': min, 'max': max, 'abs': abs, 'radians': math.radians, 'degrees': math.degrees, 'sin': math.sin, 'cos': math.cos,
         'sqrt': math.sqrt, 'pow': pow, 'float': float, 'clamp': lambda v, low=0.0, high=1.0: max(low, min(high, v))}


def calculate(expression, values):
    """Value of a driver expression made only of arithmetic (nothing of it is executed). ValueError if it has more."""
    def of(node):
        if isinstance(node, ast.Expression):
            return of(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.Name):
            return values.get(node.id, math.pi if node.id == 'pi' else 0.0)
        if isinstance(node, ast.BinOp) and type(node.op) in MATHS:
            return MATHS[type(node.op)](of(node.left), of(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in MATHS:
            return MATHS[type(node.op)](of(node.operand))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in MATHS:
            return MATHS[type(node.ops[0])](of(node.left), of(node.comparators[0]))
        if isinstance(node, ast.IfExp):
            return of(node.body) if of(node.test) else of(node.orelse)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALLS and not node.keywords:
            return CALLS[node.func.id](*(of(a) for a in node.args))
        raise ValueError(expression)
    try:
        return float(of(ast.parse(expression.strip(), mode='eval')))
    except (SyntaxError, TypeError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError(expression) from exc


def pull(expression, values, names, step=.001):
    """{variable: how much it has to move from its rest to raise the expression by 1}, only with the ones that pull
    the most (a driver of the left and right corner of the mouth moves both)."""
    rest, gain = calculate(expression, values), {}
    for name in names:
        up, down = (calculate(expression, {**values, name: values.get(name, 0.0) + s}) - rest for s in (step, -step))
        best = max((up, 1), (down, -1))
        if best[0] > 1e-9:
            gain[name] = best[0] / step * best[1]
    most = max(map(abs, gain.values()), default=0)
    lead = {n: g for n, g in gain.items() if abs(g) > .95 * most}
    return {n: 1 / (g * len(lead)) for n, g in lead.items()}
