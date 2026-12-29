"""Property names shared by the generic Blender translator and the Studio table generator.

No bpy dependency. Prefer exact Unity names, preserve names in Timeline and never
guess a channel layout from an arbitrary image filename.
"""
from pathlib import Path


def read_rules():
    rules = {}
    for line in Path(__file__).with_suffix('.tsv').read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        role, kind, names = line.split('\t')
        if role in rules or kind not in ('Float', 'Color', 'normal', 'color', 'data') or not names.strip():
            raise ValueError(f'Invalid material rule in {line}')
        rules[role] = kind, tuple(names.split())
    return rules


RULES = read_rules()


def normalized(name):
    return name.replace('_', '').casefold()


ALIASES = {role: {normalized(name) for name in names} for role, (_, names) in RULES.items()}


def select(properties, role):
    """Return the conventional name for empty slots so callers can use their existing defaults."""
    names = RULES[role][1]
    for name in names:
        if properties.get(name) is not None:
            return name
    # Mods vary in capitalization and separators. Never guess between two
    # candidates, strip numeric layer suffixes or rewrite Timeline keys.
    matches = [key for key, value in properties.items()
               if value is not None and normalized(key) in ALIASES[role]]
    return matches[0] if len(matches) == 1 else names[0]


def resolve(info):
    result = {}
    for role, (kind, _) in RULES.items():
        group = {'Float': 'valores', 'Color': 'colores'}.get(kind, 'texturas')
        props = info.get(group) or {}
        name = select(props, role)
        if name in props and props[name] is not None:
            result[role] = name
    return result


def connected_textures(tree):
    """Image labels on a path to the active material output, including branches driven by Timeline."""
    pending = [node for node in tree.nodes if node.type == 'OUTPUT_MATERIAL' and node.is_active_output]
    seen, used = set(), set()
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        if node.type == 'TEX_IMAGE' and node.label:
            used.add(node.label)
        pending.extend(link.from_node for socket in node.inputs if socket.is_linked for link in socket.links)
    return used
