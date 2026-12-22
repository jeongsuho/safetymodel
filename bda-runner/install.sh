#!/bin/bash
# 빅분기 실기 실습 현황판 · 실행 환경 설치 (맥 전용)
# 하는 일: ① 이 폴더 안에 파이썬 환경(venv)을 만들고 판다스 등을 설치 ② 로그인하면 실행 서버가 저절로 켜지게 등록 ③ 접속 주소 출력
# 지우는 법: ./uninstall.sh 를 실행한 뒤 이 폴더를 지우면 끝. 이 폴더 밖에 남는 것은 등록 파일 하나뿐이다.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd -P)"
cd "$DIR"
PORT="${BDA_PORT:-8765}"
LABEL="kr.bda.practice-runner"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "$(uname)" != "Darwin" ]; then echo "이 설치 파일은 맥 전용입니다."; exit 1; fi
case "$DIR" in
  "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*)
    echo "이 폴더는 맥의 개인정보 보호 대상(데스크탑·문서·다운로드)이라 자동 시작이 막힐 수 있습니다."
    echo "폴더를 홈 폴더 바로 아래(예: ~/bda-runner)로 옮긴 뒤 다시 실행하세요."; exit 1;;
esac

# ① 파이썬 3.10~3.12 찾기 (넘파이 1.26과 사이파이 1.14가 함께 깔리는 범위)
pick_python() {
  for c in python3.12 python3.11 python3.10 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)' 2>/dev/null; then
      command -v "$c"; return 0
    fi
  done
  return 1
}
if [ ! -x venv/bin/python ]; then
  if PYBIN="$(pick_python)"; then
    echo "파이썬: $PYBIN"; "$PYBIN" -m venv venv
  elif command -v uv >/dev/null 2>&1; then
    echo "파이썬: uv로 3.12를 준비합니다"; uv venv --python 3.12 venv
  else
    echo "파이썬 3.10~3.12를 찾지 못했습니다. 아래 둘 중 하나를 한 뒤 다시 실행하세요."
    echo "  · Homebrew가 있으면:  brew install python@3.12"
    echo "  · 없으면 python.org에서 3.12 설치 파일을 받아 설치"; exit 1
  fi
fi

PKGS="pandas==2.2.2 numpy==1.26.4 scikit-learn==1.5.2 scipy==1.14.1 statsmodels==0.14.1"
if venv/bin/python -m pip --version >/dev/null 2>&1; then
  venv/bin/python -m pip install --quiet --upgrade pip
  venv/bin/python -m pip install --quiet $PKGS
  venv/bin/python -m pip install --quiet lightgbm==4.5.0 xgboost==2.1.2 || echo "(lightgbm·xgboost는 건너뜁니다. 없어도 모든 문제를 풀 수 있습니다.)"
else
  uv pip install --quiet --python venv/bin/python $PKGS
  uv pip install --quiet --python venv/bin/python lightgbm==4.5.0 xgboost==2.1.2 || echo "(lightgbm·xgboost는 건너뜁니다.)"
fi
venv/bin/python -c 'import pandas, numpy, sklearn, scipy, statsmodels; print("패키지 준비 끝: pandas", pandas.__version__, "· scikit-learn", sklearn.__version__)'
venv/bin/python -m compileall -q venv/lib >/dev/null 2>&1 || true   # 실행할 때마다 다시 번역하지 않게 미리 해 둔다

# ② 로그인하면 저절로 켜지게 등록
mkdir -p state "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$DIR/venv/bin/python</string><string>$DIR/server.py</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key><dict><key>BDA_PORT</key><string>$PORT</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DIR/state/server.log</string>
  <key>StandardErrorPath</key><string>$DIR/state/server.log</string>
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

# ③ 켜졌는지 확인하고 주소 알려 주기
for _ in $(seq 1 60); do
  [ -f state/token.txt ] && curl -fsS -o /dev/null "http://127.0.0.1:$PORT/?k=$(cat state/token.txt)" 2>/dev/null && break
  sleep 1
done
if ! curl -fsS -o /dev/null "http://127.0.0.1:$PORT/?k=$(cat state/token.txt 2>/dev/null)" 2>/dev/null; then
  echo "서버가 켜지지 않았습니다. 기록을 확인하세요: $DIR/state/server.log"; tail -20 state/server.log 2>/dev/null || true; exit 1
fi
TOKEN="$(cat state/token.txt)"
NAME="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
echo
grep -E "실행 서버 시작|격리" state/server.log | tail -2
echo
echo "설치가 끝났습니다. 같은 와이파이에 있는 기기에서 아래 주소를 한 번 열면 됩니다(그 뒤로는 ?k= 뒤를 빼도 열립니다)."
echo "  http://$NAME.local:$PORT/?k=$TOKEN"
[ -n "$IP" ] && echo "  http://$IP:$PORT/?k=$TOKEN   (위 주소가 안 열릴 때)"
echo
echo "주의: ?k= 뒤의 글자는 열쇠입니다. 남에게 보내지 마세요. 공유기에서 이 포트를 바깥으로 열지 마세요."
