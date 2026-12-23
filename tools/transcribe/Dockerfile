# 歌の録音（MP3）から旋律を起こすための解析環境。常駐させず、使うときだけ動かす。
FROM python:3.12-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV NUMBA_CACHE_DIR=/tmp/numba
WORKDIR /tool
