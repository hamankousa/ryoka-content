"""できあがった MIDI ファイルの通し検証。使い方（コンテナの中）: python verify.py [-l] [録音ID ...]
 1. MIDI ファイルを読み（採譜プログラムとは別の読み取り）、音にする（倍音つきの単純な音）。
 2. その音の高さを、歌と同じ測定器（pYIN）で測り直す。→ ファイルの中身が意図した音になっているかの確認。
 3. 測り直した高さを、元の歌の高さと同じ時刻どうしで比べる（MIDI で詰めた時間は元に戻す）。
    オクターブ上げと、歌の「半音の目盛りからのずれ」を差し引いたうえで、±0.5 半音以内・±1 半音以内の時間の割合を出す
    （オクターブの違いは問わない）。
 -l を付けると、聴き比べ用の音（左＝歌、右＝MIDI）を out/listen/<ID>.mp3 に書く（歌の時間に合わせてある）。
出力: 1曲ごとに out/verify/<ID>.json
"""
import os, sys, glob, json
import numpy as np
import librosa
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midi

MID = '/work/out/midi'
SR, HOP = 16000, 256


def synth(notes, dur, sr=SR):
    """音符の列 [(始まり秒, 終わり秒, 高さ)] を、倍音4つの単純な音にする。"""
    y = np.zeros(int(dur * sr) + sr)
    for t0, t1, p in notes:
        f = 440.0 * 2 ** ((p - 69) / 12)
        n = int((t1 - t0) * sr)
        if n < 8:
            continue
        t = np.arange(n) / sr
        w = sum((0.6 ** h) * np.sin(2 * np.pi * f * (h + 1) * t) for h in range(4))
        env = np.minimum(1.0, np.minimum(t / 0.01, (t[-1] - t) / 0.02 + 1e-3)) * np.exp(-t * 1.2)
        a = int(t0 * sr)
        y[a:a + n] += 0.25 * w * env
    return y


def check(sid, listen=False):
    idx = INDEX[sid]
    m = midi.read(os.path.join(MID, sid + '.midi'))
    div = m['division']
    tps = div * 2.0                                    # 毎分120拍 → 1秒＝division×2
    notes = sorted((s / tps, (s + d) / tps, p) for s, d, p, v, ch in m['tracks'][0]['notes'])
    dur = notes[-1][1] + 0.5
    # 1,2: 音にして測り直す
    y = synth(notes, dur)
    f0, flag, _ = librosa.pyin(y, fmin=70.0, fmax=1000.0, sr=SR, frame_length=1024, hop_length=HOP)
    got = 69 + 12 * np.log2(f0 / 440.0)
    got[~flag] = np.nan
    want = np.full(len(got), np.nan)
    for t0, t1, p in notes:
        want[int(round(t0 * SR / HOP)) + 2:int(round(t1 * SR / HOP)) - 2] = p
    both = ~np.isnan(got) & ~np.isnan(want)
    file_ok = float(np.mean(np.abs(got[both] - want[both]) < 0.3)) if both.sum() else 0.0
    file_cov = float(both.sum() / max(1, (~np.isnan(want)).sum()))
    # 3: 元の歌と比べる。MIDI の時刻 → 歌の時刻（詰めたぶんを戻す）
    z = np.load('/work/out/f0/%s.npz' % sid)
    sung = z['midi'].astype(float)
    tune = np.load('/work/out/%s/%s.tune.npy' % ('guided' if idx['basis'] == 'score' else 'notes', sid))
    tm = idx['time_map']

    def to_song(t):
        k = 0
        for i, (src, dst) in enumerate(tm):
            if t >= dst - 1e-6:
                k = i
        return tm[k][0] + (t - tm[k][1])
    n = min(len(sung), len(tune))
    roll = np.full(n, np.nan)
    for t0, t1, p in notes:
        a, b = int(round(to_song(t0) / 0.016)), int(round(to_song(t1) / 0.016))
        roll[a:min(b, n)] = p - idx['octave_shift']
    v = ~np.isnan(sung[:n])
    inn = ~np.isnan(roll)
    d = sung[:n] - tune[:n] - roll
    d = d - 12 * np.round(d / 12)                      # 歌の測定は1オクターブ取り違えることがあるので、オクターブの違いは問わない
    close = np.abs(d) < 0.5
    near = np.abs(d) < 1.0
    res = dict(id=sid, n=len(notes), file_exact=round(file_ok, 4), file_measured=round(file_cov, 3),
               sung_within_half=round(float(np.sum(close & v & inn) / max(1, np.sum(v & inn))), 3),
               sung_within_one=round(float(np.sum(near & v & inn) / max(1, np.sum(v & inn))), 3),
               note_time_voiced=round(float(np.sum(v & inn) / max(1, inn.sum())), 3))
    if listen:
        os.makedirs('/work/out/listen', exist_ok=True)
        src, _ = librosa.load('/data/audio/vocal/%s.mp3' % sid, sr=22050, mono=True)
        song_notes = [(to_song(t0), to_song(t1), p) for t0, t1, p in notes]
        syn = synth(song_notes, len(src) / 22050, sr=22050)[:len(src)]
        st = np.stack([src / (np.max(np.abs(src)) + 1e-9) * 0.8, syn / (np.max(np.abs(syn)) + 1e-9) * 0.6], axis=1)
        sf.write('/work/out/listen/%s.mp3' % sid, st, 22050)
    return res


if __name__ == '__main__':
    args = sys.argv[1:]
    listen = '-l' in args
    args = [a for a in args if a != '-l']
    INDEX = {i['id']: i for i in json.load(open(os.path.join(MID, 'index.json'))) if 'skipped' not in i}
    ids = args or sorted(INDEX)
    os.makedirs('/work/out/verify', exist_ok=True)
    rows = []
    for sid in ids:
        try:
            r = check(sid, listen)
        except Exception as e:
            import traceback
            print(sid, '失敗', repr(e), traceback.format_exc().splitlines()[-3:], flush=True)
            continue
        rows.append(r)
        json.dump(r, open('/work/out/verify/%s.json' % sid, 'w'), ensure_ascii=False)
        print('%-6s 音符 %4d  ファイルの音が意図どおり %.1f%%  歌と±0.5半音以内 %.1f%%（±1以内 %.1f%%）' % (
            sid, r['n'], 100 * r['file_exact'], 100 * r['sung_within_half'], 100 * r['sung_within_one']), flush=True)
    if rows:
        print('合計 %d  ファイルの音が意図どおり: 最小 %.1f%% 中央値 %.1f%%  ｜ 歌と±0.5半音以内: 最小 %.1f%% 中央値 %.1f%%' % (
            len(rows), 100 * min(r['file_exact'] for r in rows), 100 * np.median([r['file_exact'] for r in rows]),
            100 * min(r['sung_within_half'] for r in rows), 100 * np.median([r['sung_within_half'] for r in rows])))
