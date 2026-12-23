"""標準 MIDI ファイルを読むための小さな道具（外部ライブラリなし）。"""
import struct


def _vlq(data, i):
    v = 0
    while True:
        b = data[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def read(path):
    """戻り値: dict(format, division, tracks=[dict(name, notes, metas)])
    notes: (開始tick, 長さtick, 音高, 強さ, チャンネル)
    """
    data = open(path, 'rb').read()
    assert data[:4] == b'MThd', 'MIDI ではない'
    hlen, fmt, ntrk, div = struct.unpack('>IHHH', data[4:14])
    i = 8 + hlen
    tracks = []
    for _ in range(ntrk):
        while data[i:i + 4] != b'MTrk':
            (ln,) = struct.unpack('>I', data[i + 4:i + 8])
            i += 8 + ln
        (ln,) = struct.unpack('>I', data[i + 4:i + 8])
        j = i + 8
        end = j + ln
        i = end
        t = 0
        status = 0
        on = {}
        tr = dict(name=None, notes=[], tempo=[], timesig=[], keysig=[], programs=[], other=[])
        while j < end:
            d, j = _vlq(data, j)
            t += d
            b = data[j]
            if b == 0xFF:
                typ = data[j + 1]
                ln2, j = _vlq(data, j + 2)
                body = data[j:j + ln2]
                j += ln2
                if typ == 0x03 and tr['name'] is None:
                    tr['name'] = body.decode('utf-8', 'replace')
                elif typ == 0x51:
                    tr['tempo'].append((t, 60000000 / int.from_bytes(body, 'big')))
                elif typ == 0x58:
                    tr['timesig'].append((t, body[0], 2 ** body[1]))
                elif typ == 0x59:
                    sf = struct.unpack('b', body[:1])[0]
                    tr['keysig'].append((t, sf, body[1]))
                elif typ in (0x01, 0x05, 0x06):
                    tr['other'].append((t, typ, body.decode('utf-8', 'replace')))
                continue
            if b in (0xF0, 0xF7):
                ln2, j = _vlq(data, j + 1)
                j += ln2
                continue
            if b & 0x80:
                status = b
                j += 1
            hi = status & 0xF0
            ch = status & 0x0F
            if hi in (0x80, 0x90):
                p, v = data[j], data[j + 1]
                j += 2
                if hi == 0x90 and v > 0:
                    on.setdefault((ch, p), []).append((t, v))
                else:
                    st = on.get((ch, p))
                    if st:
                        s, vel = st.pop(0)
                        tr['notes'].append((s, t - s, p, vel, ch))
            elif hi in (0xA0, 0xB0, 0xE0):
                j += 2
            elif hi == 0xC0:
                tr['programs'].append((t, ch, data[j]))
                j += 1
            elif hi == 0xD0:
                j += 1
            else:
                raise ValueError('不明な状態バイト %x' % b)
        tr['notes'].sort()
        tracks.append(tr)
    return dict(format=fmt, division=div, tracks=tracks)
