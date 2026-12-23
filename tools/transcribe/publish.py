"""採譜した MIDI を曲データ（ryoka-content）の audio/transcribed/ に置く。

    python3 -I publish.py <ryoka-content の場所>

作業フォルダの midi/*.midi をそのまま写し、アプリと manifest 作りが読む index.json を書く。
index.json には曲ごとの確かさ（confidence）と、作らなかった曲とその理由を入れる。
"""
import json, os, shutil, sys

work = os.environ.get('RYOKA_TRANSCRIBE_WORK') or os.path.join(os.path.expanduser('~'), '.cache', 'ryoka-transcribe')
src = os.path.join(work, 'midi')
dst = os.path.join(sys.argv[1], 'audio', 'transcribed')
os.makedirs(dst, exist_ok=True)

index = json.load(open(os.path.join(src, 'index.json')))
verify = {}
vp = os.path.join(work, 'verify.json')
if os.path.exists(vp):
    verify = {v['id']: v for v in json.load(open(vp))}

songs, skipped = {}, {}
for it in sorted(index, key=lambda x: x['id']):
    sid = it['id']
    if 'skipped' in it:
        skipped[sid] = {'coverage': round(it['coverage'], 2), 'reason': 'too little of the singing could be turned into notes'}
        continue
    shutil.copyfile(os.path.join(src, sid + '.midi'), os.path.join(dst, sid + '.midi'))
    e = {
        'confidence': it['grade'],            # high / medium / low
        'coverage': round(it['coverage'], 2),  # 歌っている時間のうち音符にできた割合
        'notes': it['n_written'],
        'seconds': round(it['seconds'], 1),
        'octaveShift': it['octave_shift'],     # 聞き取りやすい高さへ上げた半音数（0 か 12）
        'songStartInRecording': round(it['song_start'], 2),  # 録音のどこから歌が始まるとみなしたか（秒）
    }
    v = verify.get(sid)
    if v:
        e['agreesWithRecording'] = round(v['sung_within_half'], 2)  # 同じ時刻の歌声と半音の半分以内で合う割合
    songs[sid] = e

# 前に置いたが今回は作らなかったファイルを残さない
for f in os.listdir(dst):
    if f.endswith('.midi') and f[:-5] not in songs:
        os.remove(os.path.join(dst, f))

out = {
    'about': 'Melodies transcribed automatically from the vocal recordings. Uncertain by nature. See docs/transcribed-melody.md.',
    'method': 'pyin-viterbi-v1',
    'songs': songs,
    'skipped': skipped,
}
with open(os.path.join(dst, 'index.json'), 'w') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
    f.write('\n')
print('置いた曲', len(songs), '作らなかった曲', len(skipped))
