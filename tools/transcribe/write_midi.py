"""採譜した音符（作業フォルダの notes/<録音ID>.json）を MIDI ファイルにする。
使い方: python3 -I write_midi.py [録音ID ...]     省略すると全部（代替の録音 __alt_ を除く）
出力: 作業フォルダの midi/<録音ID>.midi と midi/index.json（録音ごとの数字と、作らなかった理由）

決めごと
 - 歌われた調のまま。ただし男声の実際の高さは楽譜より1オクターブ低いので、楽譜の MIDI と同じ高さの範囲に
   なるよう、オクターブ単位で上げる（旋律の真ん中が 58〜69 に入るように）。
 - 歌の前の語りは採譜の段階で除いてある。最初の音が 0.5 秒で鳴るよう前を詰める。
   途中の長い空白（高さが取れなかったところや、番の間）は最長 4 秒に詰める。
 - 確かさの低い音は少し弱く鳴らす。
 - 歌っている時間の 4 割未満しか音符にできなかった録音は、旋律として成り立たないので作らない。
"""
import os, sys, glob, json, struct

WORK = os.environ.get('RYOKA_TRANSCRIBE_WORK') or os.path.join(os.path.expanduser('~'), '.cache', 'ryoka-transcribe')
NOTES = os.path.join(WORK, 'notes')
OUT = os.path.join(WORK, 'midi')
DIV = 480                  # 四分音符1つ＝480
TEMPO = 500000             # 四分音符1つ＝0.5秒（毎分120拍）→ 1秒＝960
TPS = DIV * 1000000 // TEMPO
LEAD = 0.5                 # 最初の音までの間（秒）
MAX_GAP = 4.0              # 途中の空白の上限（秒）
MIN_COVERAGE = 0.4
MIN_NOTES = 20
VEL_SURE, VEL_UNSURE = 92, 68


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.append((n & 0x7f) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def meta(kind, data):
    return bytes([0xff, kind]) + vlq(len(data)) + data


def grade(r):
    """確かさの区分（楽譜は使わない。歌っている時間のうち音符にできた割合で決める）"""
    c = r.get('coverage', 0)
    return 'high' if c >= 0.75 else 'medium' if c >= 0.6 else 'low'


def build(r):
    """戻り値: (MIDI のバイト列, 情報) 。作らないときは (None, 情報)"""
    info = dict(id=r['id'], coverage=r.get('coverage'), n_notes=r.get('n_notes', 0), song_start=r.get('song_start'))
    if r.get('status') != 'ok':
        return None, dict(info, skipped=r.get('status', '採譜できない'))
    if r['n_notes'] < MIN_NOTES:
        return None, dict(info, skipped='音符が少なすぎる')
    if r.get('coverage', 0) < MIN_COVERAGE:
        return None, dict(info, skipped='歌っている時間の4割未満しか音符にできない')
    notes = sorted(([n[0], n[1], n[2], n[3]] for n in r['notes']), key=lambda n: n[0])
    # オクターブ: 時間で重みを付けた中央値が 58〜69 に入るように
    tot = sum(n[1] - n[0] for n in notes)
    acc, med = 0.0, notes[0][2]
    for n in sorted(notes, key=lambda n: n[2]):
        acc += n[1] - n[0]
        if acc >= tot / 2:
            med = n[2]
            break
    shift = 0
    while med + shift < 58:
        shift += 12
    while med + shift > 69:
        shift -= 12
    # 時間の詰め
    offset = notes[0][0] - LEAD
    last_end = notes[0][0]
    tmap = [[round(notes[0][0], 3), LEAD]]
    events = []
    out_notes = []
    for i, (t0, t1, p, conf) in enumerate(notes):
        gap = t0 - last_end
        if gap > MAX_GAP:
            offset += gap - MAX_GAP
            tmap.append([round(t0, 3), round(t0 - offset, 3)])
        if i + 1 < len(notes):
            t1 = min(t1, notes[i + 1][0])
        if t1 - t0 < 0.05:
            continue
        a = int(round((t0 - offset) * TPS))
        b = max(a + 1, int(round((t1 - offset) * TPS)))
        pitch = min(127, max(0, p + shift))
        vel = VEL_SURE if conf >= 0.7 else VEL_UNSURE
        events.append((a, 1, bytes([0x90, pitch, vel])))
        events.append((b, 0, bytes([0x80, pitch, 0])))
        out_notes.append([round(a / TPS, 3), round(b / TPS, 3), pitch])
        last_end = max(last_end, t1)
    events.sort(key=lambda e: (e[0], e[1]))
    end_tick = events[-1][0] + TPS // 2
    track = b''
    track += vlq(0) + meta(0x03, b'Vocal transcription (automatic, uncertain)')
    track += vlq(0) + meta(0x01, b'Made from the vocal recording by pitch tracking. Sung key, octave shifted %+d.' % shift)
    track += vlq(0) + meta(0x51, struct.pack('>I', TEMPO)[1:])
    track += vlq(0) + bytes([0xc0, 0])
    tick = 0
    for t, _, data in events:
        track += vlq(t - tick) + data
        tick = t
    track += vlq(end_tick - tick) + meta(0x2f, b'')
    data = b'MThd' + struct.pack('>IHHH', 6, 0, 1, DIV) + b'MTrk' + struct.pack('>I', len(track)) + track
    info.update(octave_shift=shift, seconds=round(end_tick / TPS, 2), n_written=len(out_notes), bytes=len(data),
                grade=grade(r), time_map=tmap, praat_agree=r.get('praat_agree'), mean_conf=r.get('mean_conf'),
                scale_share=r.get('scale_share'), low=min(n[2] for n in out_notes), high=max(n[2] for n in out_notes))
    return data, info


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(f)[:-5] for f in glob.glob(os.path.join(NOTES, '*.json'))
                                 if '__alt_' not in f and not f.endswith('.eval.json'))
    index = []
    for sid in ids:
        r = json.load(open(os.path.join(NOTES, sid + '.json')))
        data, info = build(r)
        dst = os.path.join(OUT, sid + '.midi')
        if data is None:
            if os.path.exists(dst):
                os.remove(dst)
            print(sid, '作らない:', info['skipped'], '（音符にできた割合 %s）' % info.get('coverage'))
        else:
            open(dst, 'wb').write(data)
        index.append(info)
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), ensure_ascii=False, indent=1)
    made = [i for i in index if 'skipped' not in i]
    print('作った %d  作らなかった %d' % (len(made), len(index) - len(made)))
    for g in ('high', 'medium', 'low'):
        print(' 確かさ %s: %d' % (g, sum(1 for i in made if i['grade'] == g)))
    print(' 長さ（秒）最短 %.0f 最長 %.0f  大きさ（バイト）最大 %d' % (min(i['seconds'] for i in made), max(i['seconds'] for i in made), max(i['bytes'] for i in made)))
