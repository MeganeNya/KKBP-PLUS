"""Where the game is: what was chosen in the launcher or, without it, the CharaStudio of Lutris."""
import json
import os
from pathlib import Path


def from_launcher():
    """The launcher keeps its answers in settings.json."""
    home = Path.home()
    if os.name == 'nt':
        folder = Path(os.environ.get('APPDATA', home)) / 'KKBP Plus'
    else:
        folder = Path(os.environ.get('XDG_CONFIG_HOME', home / '.config')) / 'kkbp-plus'
    try:
        return json.loads((folder / 'settings.json').read_text(encoding='utf-8')).get('game')
    except (OSError, ValueError, AttributeError):
        return None


def lutris_executable(profile):
    """Read the plain or quoted, possibly line-wrapped game.exe scalar written by Lutris."""
    lines = profile.read_text(encoding='utf-8-sig').splitlines()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith('exe:'):
            continue
        indent = len(line) - len(line.lstrip())
        pieces = [line.lstrip()[4:].strip()]
        for part in lines[i + 1:]:
            if len(part) - len(part.lstrip()) <= indent:
                break
            pieces.append(part.strip())
        value = ' '.join(pieces).strip()
        if value and value[0] in ("'", '"') and value[-1] == value[0]:
            value = value[1:-1]
        return Path(value).expanduser()
    return None


def game_folder():
    """KKBP_GAME, the launcher's, a Lutris profile that opens CharaStudio, or ~/Koikatsu."""
    home = Path.home()
    for chosen in (os.environ.get('KKBP_GAME'), from_launcher()):
        if chosen and (Path(chosen).expanduser() / 'CharaStudio.exe').is_file():
            return Path(chosen).expanduser()
    data = Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share')
    candidates = []
    for base in (data, home / '.var/app/net.lutris.Lutris/data', home / '.config'):
        for profile in (base / 'lutris/games').glob('*.yml'):
            try:
                exe = lutris_executable(profile)
                if not exe or not exe.is_absolute() or exe.name.lower() not in (
                        'charastudio.exe', 'koikatu.exe', 'koikatsu.exe', 'koikatsu party.exe'):
                    continue
                if (exe.parent / 'CharaStudio.exe').is_file():
                    candidates.append((exe.name.lower() == 'charastudio.exe', profile.stat().st_mtime_ns, exe.parent))
            except (OSError, ValueError, RuntimeError):
                continue
    return max(candidates)[2] if candidates else home / 'Koikatsu'
