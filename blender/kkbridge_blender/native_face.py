"""Native KK facial transport and fitting to the character's KKBP composite keys.

Uses the same per-character recipe as KKBP's combine_shapekeys. Fitting is
necessary because KKBP removes the partial source keys after combining them.
Material-only gag effects and facial bones are not reconstructed here.
"""
import bisect
import json
from pathlib import Path

MARKER = 'KKFACE1'


def code(name):
    value = 2166136261
    for byte in name.encode('utf8'):
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return f'KKF{value:08X}'


def sample(track, end):
    times = sorted(track)
    result = []
    for frame in range(end + 1):
        if frame <= times[0]:
            value = track[times[0]]
        elif frame >= times[-1]:
            value = track[times[-1]]
        else:
            high = bisect.bisect_right(times, frame)
            a, b = times[high-1:high+1]
            value = track[a] + (track[b]-track[a])*(frame-a)/(b-a)
        result.append(value)
    return result


def recipes(keys, patterns):
    if keys.get('kkbp_caras_filas'):
        # KKBP Extras left each key with only its own part of the face, and wrote down what it kept.
        comic = {'Eye ' + p['patternName'] for p in patterns if p.get('gagEye', -1) >= 0}
        return {name: row for name, row in json.loads(keys['kkbp_caras_filas']).items()
                if name in keys.key_blocks and name not in comic and any(row.values())}
    defaults = set(patterns[0]['blendShapeName'])
    output = {}
    for pattern in patterns:
        kind = pattern['type']
        if kind not in ('Eye', 'Mouth', 'Eyebrow') or pattern.get('gagEye', -1) >= 0:
            continue
        for opened in ([True, False] if kind == 'Mouth' else [True]):
            target = f"{kind} {pattern['patternName'].replace('デフォルト', 'Default')}" + (', Closed' if not opened else '')
            if target not in keys.key_blocks:
                continue
            row = {}
            for name, weight in zip(pattern['blendShapeName'], pattern['blendShapeWeight']):
                if kind == 'Mouth' and name in defaults:
                    continue
                raw = name if opened else name.replace('_op', '_cl')
                if not opened and raw == name:
                    continue
                # KKBP assigns each source key, rather than summing repeats.
                row[raw] = float(weight)/100.0
            if any(row.values()):
                output[target] = row
    return output


def fit(matrix, samples):
    """Nonnegative least squares, batched cyclic coordinate descent.

    Unlike vowel normalization this keeps independent eyes, brows and mouth
    channels. Each coefficient is bounded to the model's 0..1 expression range.
    """
    import numpy as np
    a, b = np.asarray(matrix, dtype=float), np.asarray(samples, dtype=float)
    gram, rhs = a.T @ a, a.T @ b
    x = np.zeros_like(rhs)
    diagonal = np.diag(gram)
    for iteration in range(1200):
        largest = 0.0
        for i in range(len(x)):
            if diagonal[i] < 1e-12:
                continue
            new = np.clip(x[i] + (rhs[i] - gram[i] @ x)/diagonal[i], 0.0, 1.0)
            largest = max(largest, float(np.max(np.abs(new-x[i]))))
            x[i] = new
        if largest < 1e-7:
            break
    return x, float(np.max(np.abs(a @ x-b)))


def frames_for(keys, morphs, end, pattern_path):
    if not any(k.name.startswith(('Eye ', 'Mouth ', 'Eyebrow ')) for k in keys.key_blocks):
        return {}
    path = Path(pattern_path) if pattern_path else None
    if path is None or not path.is_file():
        raise ValueError('This VMD has native expressions. KK_BlendShapeInfo.json is missing next to the original JSON of the character; prepare the character again with that folder.')
    patterns = json.loads(path.read_text(encoding='utf-8-sig'))
    table = recipes(keys, patterns)
    if not table:
        raise ValueError('The character does not have the KKBP expressions described in KK_BlendShapeInfo.json.')
    # KKBP composite recipes include auxiliary parts (nose, teeth, tongue),
    # which Studio can animate independently. They cannot constrain the face:
    # e.g. a different nose expression must not force the eyelids back open.
    # Eye recipes even contain a default mouth channel. Fit the authoritative
    # face surface separately for each category, never the whole recipe at once.
    output = {}
    error = 0.0
    regions = {
        'Eye': ('eye_face.',),
        'Mouth': ('kuti_face.',),
        'Eyebrow': ('mayuge.', 'mayuge_'),
    }
    for kind, prefixes in regions.items():
        targets = [target for target in table if target.startswith(kind + ' ')]
        if not targets:
            continue
        names = sorted({raw for target in targets for raw in table[target] if raw.startswith(prefixes)})
        if not names:
            raise ValueError('The original face channels were not found for ' + kind)
        matrix = [[table[target].get(raw, 0.0) for target in targets] for raw in names]
        samples = [sample(morphs[code(raw)], end) if code(raw) in morphs else [0.0]*(end+1) for raw in names]
        weights, region_error = fit(matrix, samples)
        error = max(error, region_error)
        output.update({name: [(frame, float(weights[i, frame])) for frame in range(end+1)] for i, name in enumerate(targets)})
    # KKBP Extras can keep "Eye Default" on, with the other eyes starting from it: it takes the whole weight.
    default = keys.key_blocks.get('Eye Default')
    if default and default.name in output and any(k.relative_key == default for k in keys.key_blocks if k != default):
        eyes = [track for name, track in output.items() if name.startswith('Eye ')]
        output[default.name] = [(frame, sum(track[frame][1] for track in eyes)) for frame in range(end+1)]
    # Never conceal an unsupported/custom face behind apparently valid curves.
    keys['kkbridge_native_face_fit_error'] = error
    return output

