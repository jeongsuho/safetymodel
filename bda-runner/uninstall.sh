#!/bin/bash
# 실행 서버를 끄고 자동 시작 등록을 지운다. 그 뒤 이 폴더를 지우면 남는 것이 없다.
set -u
LABEL="kr.bda.practice-runner"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "실행 서버를 껐고 자동 시작 등록을 지웠습니다. 이 폴더를 지우면 모두 사라집니다."
