"""python3 tests/test_drop.py: what the launcher does with the files that are dropped on it. It makes its own cards and game."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import zlib

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "launcher"))
import launcher
import sunshine as sun


def png(after=b"", colour=0):
    chunk = lambda name, data: len(data).to_bytes(4, "big") + name + data + zlib.crc32(name + data).to_bytes(4, "big")
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0\0\0\1\0\0\0\1\x08\0\0\0\0") + chunk(b"IDAT", zlib.compress(bytes([0, colour]))) + chunk(b"IEND", b"")) + after


def card(name, rest=b""):
    return b"d\0\0\0" + bytes([len(name) + 6]) + "【".encode() + name + "】".encode() + b"\x050.0.0" + rest


GIRL, BOY, CLOTHES = card(b"KoiKatuChara", b"\xa3sex\x01"), card(b"KoiKatuCharaSP", b"\xa3sex\x00"), card(b"KoiKatuClothes")
SCENE = b"\x071.0.4.2\x01\0\0\0" + card(b"KoiKatuChara")
for data, kind in ((GIRL, "character"), (BOY, "character"), (CLOTHES, "outfit"), (SCENE, "scene"), (card(b"KoiKatuCharaSun"), "sunshine"), (card(b"SVChara"), "other"), (b"", "picture")):
    whole = png(data)
    assert whole[launcher.picture_end(whole):] == data and launcher.card_kind(data) == kind, (kind, launcher.card_kind(data))
assert launcher.picture_end(b"\x89PNG\r\n\x1a\nbroken") > 0



def sunshine(outfits, personality=5, colour=0, cut=0):
    """A card of Koikatsu Sunshine with what the converter looks at."""
    text, small = sun.write_text, lambda value: sun.write_number(value)
    items = [sun.write_bytes(sun.write_map({"ModID": text("a.mod"), "Property": text(name)})) for name in ("outfit0.ChaFileClothes.ClothesTop", "outfit1.ChaFileClothes.ClothesTop")]
    blocks = {"Custom": b"face, body and hair", "Coordinate": sun.write_list([sun.write_bytes(b"outfit %d" % n) for n in range(outfits)]),
              "Parameter": sun.write_map({"version": text("0.0.6"), "sex": small(1), "personality": small(personality), "voiceRate": b"\xca\x3f\x00\x00\x00", "interest": sun.write_map({})}),
              "Status": sun.write_map({"coordinateType": small(3), "backCoordinateType": small(2), "shoesType": small(1)}), "About": b"only there",
              "KKEx": sun.write_map({"another.mod": sun.write_list([small(1), sun.write_map({"picture": sun.write_bytes(bytes(70000))})]),
                                     sun.RESOLVER: sun.write_list([small(0), sun.write_map({"info": sun.write_list(items)})])})}
    rows, place = [], 0
    for name, block in blocks.items():
        rows.append(sun.write_map({"name": text(name), "version": text("0.0.6" if name == "Parameter" else "0.0.0"), "pos": small(place), "size": small(len(block))}))
        place += len(block)
    index = sun.write_map({"lstInfo": sun.write_list(rows)})
    whole = png(card(b"KoiKatuCharaSun", b"\4\0\0\0face" + len(index).to_bytes(4, "little") + index + place.to_bytes(8, "little") + b"".join(blocks.values())), colour)
    return whole[:len(whole) - cut]


def opened(whole):
    """{block: (version, bytes)} of a card, as the game looks for them."""
    data = whole[launcher.picture_end(whole):]
    assert data.startswith(card(b"KoiKatuChara", b"\4\0\0\0face")), data[:60]
    at = len(card(b"KoiKatuChara")) + 8
    size = int.from_bytes(data[at:at + 4], "little")
    rows, start = [sun.read_map(row) for row in sun.inside(sun.read_map(data[at + 4:at + 4 + size])["lstInfo"])], at + 4 + size + 8
    assert int.from_bytes(data[start - 8:start], "little") == len(data) - start
    return {sun.held(row["name"]).decode(): (sun.held(row["version"]).decode(), data[start + sun.number(row["pos"]):][:sun.number(row["size"])]) for row in rows}


for outfits, personality, now in ((4, 5, 5), (11, 42, 0)):
    whole = sunshine(outfits, personality)
    found = opened(sun.to_koikatsu(whole, launcher.picture_end(whole)))
    person, state, mods = (sun.read_map(found[name][1]) for name in ("Parameter", "Status", "KKEx"))
    assert set(found) == {"Custom", "Coordinate", "Parameter", "Status", "KKEx"} and found["Custom"][1] == b"face, body and hair"
    assert found["Parameter"][0] == "0.0.5" and sun.held(person["version"]) == b"0.0.5" and "interest" not in person and person["voiceRate"] == b"\xca\x3f\x00\x00\x00"
    assert sun.number(person["personality"]) == now and sun.number(state["coordinateType"]) == sun.number(state["backCoordinateType"]) == 0 and sun.number(state["shoesType"]) == 1
    assert [sun.held(one) for one in sun.inside(found["Coordinate"][1])] == [b"outfit %d" % n for n in range(outfits)] + [b"outfit 0"] * max(0, 7 - outfits)
    items = [sun.held(sun.read_map(sun.held(one))["Property"]).decode() for one in sun.inside(sun.read_map(sun.inside(mods[sun.RESOLVER])[1])["info"])]
    assert items == [f"outfit{n}.ChaFileClothes.ClothesTop" for n in (0, 1, *range(outfits, 7))] and len(mods["another.mod"]) > 70000

with tempfile.TemporaryDirectory() as temp:
    game = Path(temp) / "game"
    for folder in ("BepInEx/plugins", "UserData/chara/female/Mine", "UserData/chara/male", "UserData/coordinate", "UserData/studio/scene/Mine"):
        (game / folder).mkdir(parents=True)
    for file in ("CharaStudio.exe", "BepInEx/plugins/KKAPI.dll", "BepInEx/plugins/KKBP_Exporter.dll"):
        (game / file).touch()
    (game / "UserData/chara/female/Mine/Old name.png").write_bytes(png(GIRL))
    (game / "UserData/studio/scene/Mine/Old scene.png").write_bytes(png(SCENE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), launcher.Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(path, data, key=launcher.KEY):
        return json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.server_port}/{path}", data, {"X-Key": key})).read())

    def keep(name, data):
        answer = post("keep?" + urllib.parse.urlencode({"game": str(game), "name": name}), data)
        return answer.get("path", answer.get("error", "")).replace("\\", "/").rpartition("UserData/")[2]

    marks = [data[:96].decode("latin-1") for data in (GIRL, CLOTHES, SCENE, b"")]
    assert post("dropped", json.dumps({"game": str(game), "marks": marks}).encode()) == ["character", "outfit", "scene", "picture"]
    assert keep("Chika.png", png(GIRL)) == "chara/female/Mine/Old name.png"                     # the game has it, with another name
    assert keep("Chika.png", png(GIRL, 9)) == "chara/female/KKBP Plus/Chika.png"
    assert keep("Chika.png", png(GIRL, 7)) == "chara/female/KKBP Plus/Chika 2.png"              # the same name, and another card
    assert keep("copy of Chika.png", png(GIRL, 9)) == "chara/female/KKBP Plus/Chika.png"
    assert keep("Boy.png", png(BOY)) == "chara/male/KKBP Plus/Boy.png"
    assert keep("Coat.png", png(CLOTHES)) == "KKBP Plus/Coat.png"                               # inside coordinate, as on_outfits gives it
    assert keep("../../../a:b.png", png(CLOTHES, 3)) == "KKBP Plus/a_b.png"                     # never out of its folder
    assert keep("Summer.png", sunshine(4)) == keep("Summer again.png", sunshine(4)) == "chara/female/KKBP Plus/Summer.png"      # converted, and only once
    assert opened((game / "UserData/chara/female/KKBP Plus/Summer.png").read_bytes())
    assert "could not be converted" in keep("Broken.png", sunshine(4, cut=90000))
    assert "is not a chara card" in keep("photo.png", png())
    assert keep("scene.png", png(SCENE)) == "Mine/Old scene.png"                                # inside the scenes, as on_scenes gives it
    assert keep("New scene.png", png(SCENE, 5)) == "KKBP Plus/New scene.png" and (game / "UserData/studio/scene/KKBP Plus/New scene.png").is_file()   # whatever the capitals of Studio
    (game.parent / "library/Scenes").mkdir(parents=True)
    kept = {"Old scene.blend": {"file": "Mine/Old scene.png", "size": len(png(SCENE))}}
    (game.parent / "library/Scenes/scenes.json").write_text(json.dumps(kept))
    (game.parent / "library/Scenes/Old scene.blend").touch()
    scenes = post("scenes", json.dumps({"path": str(game), "library": str(game.parent / "library")}).encode())
    assert {(s["path"], s["folder"], s["there"]) for s in scenes} == {("Mine/Old scene.png", "Mine", True), ("KKBP Plus/New scene.png", "KKBP Plus", False)}, scenes
    assert sorted(f.name for f in game.rglob("*.png")) == ["Boy.png", "Chika 2.png", "Chika.png", "Coat.png", "New scene.png", "Old name.png", "Old scene.png", "Summer.png", "a_b.png"] and not list(game.rglob("*.new"))
    try:
        post("keep?" + urllib.parse.urlencode({"game": str(game), "name": "x.png"}), png(GIRL), "another")
        raise SystemExit("another page could use it")
    except urllib.error.HTTPError as error:
        assert error.code == 403
    server.shutdown()
print("OK")
