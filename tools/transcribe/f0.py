"""歌唱の MP3 から、音の高さ（基本周波数）の時間変化を測って保存する。
使い方（コンテナの中）: python f0.py <曲ID> [<曲ID> ...]   省略すると全曲
出力: /work/out/f0/<曲ID>.npz  （times: 秒, midi: 音の高さ（半音単位。無声は NaN）, prob: 有声らしさ）
"""
import os, sys, glob
import numpy as np
import librosa

VOCAL = '/data/audio/vocal'
OUT = '/work/out/f0'
SR = 16000
HOP = 256          # 16ミリ秒ごと
FRAME = 1024
FMIN, FMAX = 70.0, 620.0   # 男声の低いレ（D2）〜 高いミ♭（D#5）あたりまで


def run(sid):
    dst = os.path.join(OUT, sid + '.npz')
    if os.path.exists(dst):
        return sid, 'あり'
    y, _ = librosa.load(os.path.join(VOCAL, sid + '.mp3'), sr=SR, mono=True)
    f0, flag, prob = librosa.pyin(y, fmin=FMIN, fmax=FMAX, sr=SR, frame_length=FRAME, hop_length=HOP)
    midi = 69 + 12 * np.log2(f0 / 440.0)
    midi[~flag] = np.nan
    rms = librosa.feature.rms(y=y, frame_length=FRAME, hop_length=HOP)[0]
    n = min(len(midi), len(rms))
    times = np.arange(n) * HOP / SR
    np.savez_compressed(dst, times=times, midi=midi[:n].astype(np.float32), prob=prob[:n].astype(np.float32),
                        rms=rms[:n].astype(np.float32), dur=len(y) / SR)
    return sid, '%.0f秒 有声%.0f%%' % (len(y) / SR, 100 * np.mean(flag))


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(p)[:-4] for p in glob.glob(VOCAL + '/*.mp3'))
    # 1つのプロセスで順番に処理する（同時に動かすと解析部品が落ちるため。並列は run.sh 側でコンテナを分けて行う）
    for sid in ids:
        try:
            print(*run(sid), flush=True)
        except Exception as e:
            print(sid, '失敗', repr(e), flush=True)
