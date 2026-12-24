"""採譜した MIDI を曲データ（ryoka-content）の audio/transcribed/ に置く。

    python3 -I publish.py <ryoka-content の場所>

作業フォルダの midi/*.midi をそのまま写し、アプリと manifest 作りが読む index.json を書く。
index.json には曲ごとの確かさ（confidence）と、作らなかった曲とその理由を入れる。
"""
import glob, json, os, shutil, sys

work = os.environ.get('RYOKA_TRANSCRIBE_WORK') or os.path.join(os.path.expanduser('~'), '.cache', 'ryoka-transcribe')
src = os.path.join(work, 'midi')
dst = os.path.join(sys.argv[1], 'audio', 'transcribed')
os.makedirs(dst, exist_ok=True)

index = json.load(open(os.path.join(src, 'index.json')))
verify = {}
for p in glob.glob(os.path.join(work, 'verify', '*.json')):
    v = json.load(open(p))
    verify[v['id']] = v

songs, skipped = {}, {}
for it in sorted(index, key=lambda x: x['id']):
    sid = it['id']
    if 'skipped' in it:
        skipped[sid] = {'coverage': round(it['coverage'] or 0, 2), 'reason': 'too little of the singing could be turned into notes'}
        continue
    shutil.copyfile(os.path.join(src, sid + '.midi'), os.path.join(dst, sid + '.midi'))
    e = {
        'confidence': it['grade'],            # high / medium / low
        'basis': it['basis'],                  # score=楽譜の音を歌に合わせた / recording=録音だけから起こした
        'coverage': round(it['coverage'], 2),  # 歌っている時間のうち音符がある割合
        'notes': it['n_written'],
        'seconds': round(it['seconds'], 1),
        'octaveShift': it['octave_shift'],     # 聞き取りやすい高さへ上げた半音数（0 か 12）
        'songStartInRecording': round(it['song_start'], 2),  # 録音のどこから歌が始まるとみなしたか（秒）
    }
    v = verify.get(sid)
    if v:
        e['agreesWithRecording'] = round(v['sung_within_one'], 2)  # 同じ時刻の歌声と半音以内で合う時間の割合
    songs[sid] = e

# 前に置いたが今回は作らなかったファイルを残さない
for f in os.listdir(dst):
    if f.endswith('.midi') and f[:-5] not in songs:
        os.remove(os.path.join(dst, f))

out = {
    'about': 'Melodies of the vocal recordings: the notes of the score fitted to the singing automatically, and changed where the singing clearly differs. Uncertain by nature. See docs/transcribed-melody.md.',
    'method': 'score-fitted-v2',
    'songs': songs,
    'skipped': skipped,
}
with open(os.path.join(dst, 'index.json'), 'w') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
    f.write('\n')
print('置いた曲', len(songs), '作らなかった曲', len(skipped))
