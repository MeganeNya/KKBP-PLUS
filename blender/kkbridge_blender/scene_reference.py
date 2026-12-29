"""Read static Koikatsu Studio FK references without external dependencies.

Scene versions 0.0.9 through 1.0.4.2 are supported. Items, folders,
lights and cameras are traversed without importing their contents.
Unknown object formats are rejected, never skipped blindly.
"""
import struct
from pathlib import Path


class Reader:
    def __init__(self, data):
        self.data, self.pos = memoryview(data), 0

    def take(self, size):
        if size < 0 or self.pos + size > len(self.data):
            raise ValueError('The scene PNG is incomplete or has invalid lengths.')
        value = self.data[self.pos:self.pos + size]
        self.pos += size
        return value

    def number(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def integer(self):
        return self.number('<i')

    def count(self):
        size = self.integer()
        if not 0 <= size <= 100000:
            raise ValueError('The scene has an invalid counter.')
        return size

    def text(self):
        length = 0
        for shift in range(0, 35, 7):
            byte = self.number('B')
            length |= (byte & 127) << shift
            if not byte & 128:
                return bytes(self.take(length)).decode('utf8')
        raise ValueError('Invalid string in the PNG.')

    def vector(self):
        return list(struct.unpack('<3f', self.take(12)))


def unpack(data):
    """The small MessagePack subset used by card indices and name parameters."""
    reader = Reader(data)

    def parse(depth=0):
        if depth > 40:
            raise ValueError('Data nested too deeply in the PNG.')
        tag = reader.number('B')
        if tag < 128:
            return tag
        if tag >= 224:
            return tag - 256
        if 160 <= tag <= 191:
            return bytes(reader.take(tag & 31)).decode('utf8')
        if 144 <= tag <= 159:
            return array(tag & 15, depth)
        if 128 <= tag <= 143:
            return mapping(tag & 15, depth)
        if tag in (192, 194, 195):
            return {192: None, 194: False, 195: True}[tag]
        numbers = {202: '>f', 203: '>d', 204: 'B', 205: '>H', 206: '>I',
                   207: '>Q', 208: 'b', 209: '>h', 210: '>i', 211: '>q'}
        if tag in numbers:
            return reader.number(numbers[tag])
        lengths = {196: 'B', 197: '>H', 198: '>I', 217: 'B', 218: '>H',
                   219: '>I', 220: '>H', 221: '>I', 222: '>H', 223: '>I'}
        if tag in lengths:
            size = reader.number(lengths[tag])
            if tag in (220, 221):
                return array(size, depth)
            if tag in (222, 223):
                return mapping(size, depth)
            raw = bytes(reader.take(size))
            return raw.decode('utf8') if tag in (217, 218, 219) else raw
        if tag in (199, 200, 201, 212, 213, 214, 215, 216):
            size = ({212: 1, 213: 2, 214: 4, 215: 8, 216: 16}[tag]
                    if tag >= 212 else reader.number({199: 'B', 200: '>H', 201: '>I'}[tag]))
            reader.take(1 + size)
            return None
        raise ValueError('Incompatible MessagePack block in the PNG.')

    def array(size, depth):
        if size > 100000:
            raise ValueError('Block too large in the PNG.')
        return [parse(depth + 1) for _ in range(size)]

    def mapping(size, depth):
        if size > 100000:
            raise ValueError('Block too large in the PNG.')
        result = {}
        for _ in range(size):
            key, value = parse(depth + 1), parse(depth + 1)
            if isinstance(key, (str, int)):
                result[key] = value
        return result

    result = parse()
    if reader.pos != len(reader.data):
        raise ValueError('Invalid MessagePack length in the PNG.')
    return result


def card_name(reader):
    reader.take(4)  # product number
    header, version = reader.text(), reader.text()
    if header != '【KoiKatuChara】':
        raise ValueError('This PNG has no compatible Koikatsu characters.')
    reader.take(reader.integer())  # face thumbnail
    index = unpack(reader.take(reader.integer()))
    payload = reader.take(reader.number('<q'))
    for block in index.get('lstInfo', []):
        if block.get('name') == 'Parameter':
            start, size = block['pos'], block['size']
            if start < 0 or size < 0 or start + size > len(payload):
                raise ValueError('Invalid character index in the PNG.')
            parameter = unpack(payload[start:start + size])
            return ' '.join(parameter.get(k, '') for k in ('lastname', 'firstname')).strip()
    return 'Unnamed character'


def read_scene(filepath):
    path = Path(filepath)
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError('The PNG goes over the 256 MB this reader supports.')
    reader = Reader(path.read_bytes())
    if bytes(reader.take(8)) != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Select the original Koikatsu PNG.')
    while True:
        size = reader.number('>I')
        kind = bytes(reader.take(4))
        reader.take(size + 4)
        if kind == b'IEND':
            break
    if reader.pos == len(reader.data):
        raise ValueError('This PNG is only a picture: it does not have the Koikatsu scene.')
    version = tuple(int(v) for v in reader.text().split('.'))
    if not (version >= (0, 0, 9) and version <= (1, 0, 4, 2)):
        raise ValueError('PNG version not supported yet. Koikatsu up to 1.0.4.2 is supported.')
    characters = []

    def base():
        reader.take(4)
        position, rotation, scale = reader.vector(), reader.vector(), reader.vector()
        reader.take(5)
        return dict(position=position, rotation=rotation, scale=scale)

    def bones():
        result = {}
        for _ in range(reader.count()):
            key = reader.integer()
            reader.take(4)
            result[key] = dict(position=reader.vector(), rotation=reader.vector(), scale=reader.vector())
        return result

    def children(depth):
        for _ in range(reader.count()):
            object_data(reader.integer(), depth + 1)

    def pattern():
        reader.take(4)
        reader.text()
        reader.take(1)
        reader.text()
        reader.take(4)

    def object_data(kind, depth=0):
        if depth > 30:
            raise ValueError('Hierarchy too deep in the PNG.')
        data = base()
        if kind == 3:
            reader.text()
            children(depth)
            return
        if kind == 1:
            # Item payload has no length prefix: consume each documented field
            # so a nested or following character starts at the correct byte.
            reader.take(12 + 4)  # group, category, number, animation speed
            for _ in range(8):
                reader.text()  # color JSON strings
            for _ in range(3):
                pattern()
            reader.take(4)  # alpha
            reader.text()  # outline color
            reader.take(4)  # outline width
            reader.text()  # emission color
            reader.take(8)  # emission power and light cancellation
            pattern()  # panel texture
            reader.take(1)  # FK toggle
            for _ in range(reader.count()):
                reader.text()  # item bone keys are strings, unlike character keys
                reader.take(40)
            if version >= (1, 0, 1):
                reader.take(1)  # dynamic bones
            reader.take(4)  # animation normalized time
            children(depth)
            return
        if kind == 2:
            reader.take(4 + 16 + 12 + 3)  # ID, RGBA, intensity/range/angle, toggles
            return
        if kind == 5:
            reader.text()  # camera name
            reader.take(1)
            return
        if kind != 0:
            raise ValueError(f'The PNG has an object type that is not supported yet ({kind}). Characters, folders, objects, lights and cameras are supported.')
        data['sex'] = reader.integer()
        data['name'] = card_name(reader)
        data['bones'] = bones()
        bones()  # IK target data, not used as an FK reference
        for _ in range(reader.count()):
            reader.take(4)
            children(depth)
        reader.take(4 + 12 + 8 + 4 + 5 + 4 + 1 + 40)
        reader.take(1 + 5)
        data['enable_fk'] = bool(reader.number('B'))
        data['active_fk'] = [bool(reader.number('B')) for _ in range(7)]
        reader.take(8 + 8 + 2)
        reader.take(12 * reader.count() + 4)
        reader.take(1 + 4 + 1)
        reader.text()
        reader.take(8)
        reader.take(reader.integer())
        reader.take(reader.integer())
        reader.take(4)
        reader.take(8 * reader.count())
        reader.take(8 * reader.count())
        characters.append(data)

    for _ in range(reader.count()):
        reader.take(4)
        object_data(reader.integer())
    if not characters:
        raise ValueError('There are no characters in the PNG.')
    return characters
