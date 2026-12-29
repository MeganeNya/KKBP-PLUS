"""Conservative MMD-to-KKBP expression aliases (not an inverse of all exporter blends)."""
import bisect

TARGETS = {
    'まばたき': 'Eye Closed',
    '笑い': 'Eye Happy, Closed',
    'ウィンク': 'Eye Winking L',
    'ウィンク右': 'Eye Winking R',
    'ウィンク２': 'Eye Left eye closed tightly',
    'ウィンク２右': 'Eye Right eye tightly closed',
    'あ': 'Mouth "Ah" Sound (S)',
    'あ２': 'Mouth "Ah" Sound (L)',
    'い': 'Mouth "Ee" Sound (L)',
    'い２': 'Mouth "Ee" Sound (L)',
    'う': 'Mouth "Oo" Sound (S)',
    'う２': 'Mouth "Oo" Sound (L)',
    'え': 'Mouth "Eh" Sound (S)',
    'え２': 'Mouth "Eh" Sound (L)',
    'お': 'Mouth "Oh" Sound (S)',
    'お２': 'Mouth "Oh" Sound (L)',
    'ん': 'Mouth "Nn" Sound (L)',
    'ワ': 'Mouth Happy',
    'にやり': 'Mouth Happy, Closed',
    'ぺろっ': 'Mouth Tongue Out',
    '怒り': 'Eyebrow Angry',
    '困る': 'Eyebrow Worried',
    '上': 'Eyebrow Surprised',
    '下': 'Eyebrow Concerned',
}


def targets_for(keys, morphs):
    targets = {}
    for name in morphs:
        # Custom files may already use the model's exact shape-key name.
        exact = name in keys.key_blocks and name.startswith(('Eye ', 'Mouth ', 'Eyebrow '))
        target = name if exact else TARGETS.get(name)
        if target and target in keys.key_blocks:
            targets[name] = target
    return targets


def frames_for(keys, morphs, end, pattern_path=None):
    """Bake a bounded blend of complete KKBP mouth shapes.

    The exporter's teeth/tongue/nose components may emit several MMD vowel
    morphs for a single original gesture. KKBP keys already combine those
    components, so applying every resulting key at full weight adds them twice.
    This bounded approximation does not claim to invert that lossy mapping.
    """
    if 'KKFACE1' in morphs:
        from .native_face import frames_for as native_frames
        return native_frames(keys, morphs, end, pattern_path)
    active = targets_for(keys, morphs)
    times = {source: sorted(morphs[source]) for source in active}
    frames = {target: [] for target in active.values()}

    def value_at(source, frame):
        track, points = morphs[source], times[source]
        if frame <= points[0]:
            return track[points[0]]
        if frame >= points[-1]:
            return track[points[-1]]
        hi = bisect.bisect_right(points, frame)
        a, b = points[hi-1], points[hi]
        return track[a] + (track[b] - track[a]) * (frame-a) / (b-a)

    for frame in range(end + 1):
        values = {target: 0.0 for target in frames}
        for source, target in active.items():
            key = keys.key_blocks[target]
            value = max(key.slider_min, min(key.slider_max, value_at(source, frame)))
            # Two exported aliases must not add the same target shape twice.
            values[target] = max(values[target], value)
        mouth = [target for target in values if target.startswith('Mouth ')]
        total = sum(max(0.0, values[target]) for target in mouth)
        if total > 1.0:
            for target in mouth:
                values[target] /= total
        for target, value in values.items():
            frames[target].append((frame, value))
    return frames
