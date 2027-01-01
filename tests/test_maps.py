"""Makes the library of maps with a made-up game, a made-up CharaStudio and an empty Blender profile: the list, what the
user ticks, a map that CharaStudio could not load, the asset in Blender, and that the next time it is already there.

python3 tests/test_maps.py [BLENDER]     (about half a minute)
Make dist/ first, with tools/make_release.py.
"""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

base = Path(tempfile.mkdtemp(prefix="kkbp-plus-test-"))
os.environ.update(XDG_CONFIG_HOME=str(base / "config"), BLENDER_USER_RESOURCES=str(base / "blender"), ALSOFT_DRIVERS="null")
(base / "blender").mkdir()
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "launcher"))
import launcher

launcher.running = lambda name: False       # nothing of the user is touched, so what they have open does not matter
blender = sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender")
game, library, source = base / "Koikatsu", base / "library", launcher.Source(str(ROOT / "dist"))
(game / "BepInEx" / "plugins").mkdir(parents=True)
(game / "CharaStudio.exe").touch()
(game / "Export_PMX").mkdir()
job = game / "UserData" / "KKBP_Plus"
MAPS = [[0, "Bedroom", "寝室"], [5, "Town: Night / Rain", "街"], [9, "Broken", "壊"]]
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def picture(size=8):
    rows = b"".join(b"\0" + bytes((200, 90, 40)) * size for _ in range(size))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def scenery(folder, name):
    """A floor with a texture, the light of the map and the one that Studio has for the characters: what EXPORT SCENE writes."""
    (folder / "texturas").mkdir(parents=True)
    (folder / "texturas" / "000_floor.png").write_bytes(picture())
    (folder / "preview.png").write_bytes(picture())
    (folder / "mallas.bin").write_bytes(struct.pack("<12f", -5, 0, -5, 5, 0, -5, 5, 0, 5, -5, 0, 5) + struct.pack("<12f", *(0, 1, 0) * 4) +
                                        struct.pack("<8f", 0, 0, 1, 0, 1, 1, 0, 1) + struct.pack("<6i", 0, 2, 1, 0, 3, 2))
    light = {"activa": True, "tipo": "Directional", "color": [1, 1, 1, 1], "intensidad": 1, "alcance": 10, "angulo": 30, "sombras": "Soft", "fuerza_sombra": 1,
             "rebote": 1, "mascara": -1, "modo": "ForcePixel", "cookie": False, "horneada": False, "mundo": [1, 0, 0, 0, 0, 0, 1, 3, 0, -1, 0, 0, 0, 0, 0, 1]}
    (folder / "escena.json").write_text(json.dumps({
        "formato": 1, "unity": "5.6.2f1", "espacio_color": "Linear", "mapa": {"id": 0, "nombre": name, "paquete": "", "cargado": True}, "tiempo": 0,
        "ambiente": {"modo": "Flat", "color": [.2, .2, .2, 1], "intensidad": 1, "sh": [0] * 27, "reflejos": {"modo": "Skybox", "intensidad": 1, "sondas": 0}, "niebla": False, "cielo": {}},
        "sombreado": {}, "camara": {"fov": 23, "cerca": .06, "lejos": 1000, "aspecto": 1.78, "ancho": 640, "alto": 360, "fondo": [0, 0, 0, 1], "limpiar": "Color", "hdr": True,
                                    "mundo": [1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 1, -5, 0, 0, 0, 1], "efectos": {}, "orden_efectos": []},
        "texturas": [{"nombre": "floor", "archivo": "texturas/000_floor.png", "uso": "color", "ancho": 8, "alto": 8, "alfa": False, "repetir": "Repeat", "filtro": "Bilinear"}],
        "lightmaps": {"modo": "NonDirectional", "hdr": [1, 1, 0, 0], "mapas": []}, "animacion": None, "omitidos": [], "avisos": [],
        "objetos": [{"nombre": "floor", "ruta": "Map/floor", "origen": "map", "grupo": name, "tipo": "MeshRenderer", "malla": 0, "materiales": [0], "sombras": "On",
                     "recibe_sombras": True, "capa": 11, "mundo": IDENTITY}],
        "materiales": [{"nombre": "floor", "shader": "Standard", "cola": 2000, "palabras": [], "colores": {"_Color": [1, 1, 1, 1]}, "valores": {"_Glossiness": .2, "_Metallic": 0},
                        "vectores": {}, "texturas": {"_MainTex": {"textura": 0, "escala": [1, 1], "desplazamiento": [0, 0]}}, "texturas_vacias": {}}],
        "mallas": [{"nombre": "floor", "vertices": 4, "posiciones": 0, "normales": 48, "uv0": 96, "submallas": [[128, 6]]}],
        "luces": [{**light, "nombre": "Sun", "ruta": "Map/Sun", "grupo": name}, {**light, "nombre": "Directional Chara", "ruta": "StudioScene/Light Chara/Directional Chara", "grupo": "Light Chara"}]}),
        encoding="utf-8")


def state(phase, done=0, total=0, text=""):
    (job / "state.tmp").write_text(json.dumps({"phase": phase, "done": done, "total": total, "text": text}), encoding="utf-8")
    os.replace(job / "state.tmp", job / "state.json")


def answered(name):
    while not (job / name).is_file():
        time.sleep(0.05)
    return json.loads((job / name).read_text(encoding="utf-8"))


asked = []


def studio():
    """What KKBP Studio Poses does when it finds a job."""
    wants = answered("job.json")
    asked.append(wants)
    if wants["card"]:
        (game / "Export_PMX" / "1_Studio_Somebody").mkdir(exist_ok=True)
    if wants["animations"]:
        (job / "groups.json").write_text(json.dumps([{"key": "1/2", "name": "Dance", "items": [[1, "Step"], [2, "Turn"]]}]), encoding="utf-8")
        state("choose")
        asked.append(answered("go.json"))
    (job / "maps.json").write_text(json.dumps(MAPS, ensure_ascii=False), encoding="utf-8")
    (job / "map-pictures").mkdir()
    (job / "map-pictures" / "5.jpg").write_bytes(picture())        # the others have none
    state("choose maps")
    ticked = [int(key) for key in answered("go-maps.json")["maps"].split("|") if key]
    asked.append(ticked)
    (job / "maps").mkdir()
    for number, name, _ in MAPS:
        if number in ticked and name != "Broken":
            state("maps", 1, 2, name)
            scenery(job / "maps" / str(number), name)
    (job / "maps" / "done.json").write_text(json.dumps({"good": [n for n in ticked if n != 9], "bad": [[n, "it did not load"] for n in ticked if n == 9]}), encoding="utf-8")
    state("done", 1, 1)


def look():
    inventory = launcher.Inventory(source, str(game), blender, str(library))
    inventory.over.wait()
    assert not inventory.error, inventory.error
    return inventory


def work(ticked, *answers, card=""):
    asked.clear()
    made = launcher.Work(source, {"game": str(game), "blender": blender, "parts": ticked, "poses": [], "card": card, "library": str(library)}, look())
    threading.Thread(target=studio, daemon=True).start()
    for kind, groups in answers:
        while not ((view := made.view())["groups"] and view["choosing"] == kind) and not made.error:
            time.sleep(0.05)
        assert made.error or view["pictures"] == (["5"] if kind == "maps" else []), view["pictures"]
        made.choice["groups"] = groups
        made.picked.set()
    while not (made.finished or made.error):
        time.sleep(0.1)
    assert not made.error, made.error
    return made


CHECK = """
import bpy, json, sys
out = {}
for file in sys.argv[sys.argv.index('--') + 1:]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with bpy.data.libraries.load(file, assets_only=True) as (there, here):
        here.collections = there.collections
    c, = here.collections
    image, = [i for i in bpy.data.images if i.source == 'FILE']
    out[c.name] = [sorted(o.name for o in c.all_objects), bool(image.packed_file), image.filepath, bool(c.preview and c.preview.image_size[0]), c.asset_data.catalog_id]
print('CHECK ' + json.dumps(out))
"""

try:
    first = work(["maps"], ("maps", ["0", "5", "9"]))
    assert asked[0]["card"] == "" and asked[0]["maps"] and not asked[0]["poses"], "the maps alone do not need a character"
    assert asked[-1] == [0, 5, 9] and set(first.files) == {"bridge", "motion", "library"}, (asked, set(first.files))
    assert first.notes[0].startswith("2 new maps") and "Broken: it did not load" in first.notes[1], first.notes
    assert not job.exists(), "nothing is left in the game"
    files = sorted((library / "Maps").iterdir())
    assert [f.name for f in files] == ["Bedroom.blend", "Town_ Night _ Rain.blend"], files
    (base / "check.py").write_text(CHECK, encoding="utf-8")
    said = subprocess.run([blender, "-b", "--factory-startup", "-P", str(base / "check.py"), "--", *map(str, files)], capture_output=True, text=True).stdout
    seen = json.loads(next(line for line in said.splitlines() if line.startswith("CHECK "))[6:])
    assert set(seen) == {"Bedroom", "Town: Night / Rain"}, seen
    for objects, packed, path, preview, catalog in seen.values():
        assert objects == ["Sun", "floor"] and packed and preview, seen
        assert Path(path) == library / "Maps" / "000_floor.png", "nothing points at the folder of the export"
        assert f"{catalog}:Maps:" in (library / "blender_assets.cats.txt").read_text(encoding="utf-8")
    view = look().view()
    assert view["maps"] == {"count": 3, "missing": 1} and view["in_blender"]["maps"] == 2, view

    launcher.Work.character_assets = lambda self, library: None        # that is another test; here, that both lists are asked for
    both = work(["animations", "maps"], ("animations", ["1/2"]), ("maps", []), card="somebody.png")
    assert asked[0]["card"] and asked[1] == {"groups": "1/2", "only": "1/2/1|1/2/2"} and asked[2] == [], asked
    assert not (game / "Export_PMX" / "1_Studio_Somebody").exists(), "nor the character exported for it"
finally:
    shutil.rmtree(base)
print("OK")
