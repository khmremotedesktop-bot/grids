@echo off
rem 3단계: 정리 폴더로 복사 (원본은 그대로). '<폴더>_인덱스' 폴더를 이 파일 위에 끌어다 놓기. CP949 + CRLF.
rem 정리 위치 기본값: 원본 폴더 옆 '<폴더>_정리'. 같은 드라이브에서 용량을 늘리지 않으려면 아래 줄 끝에 --link 를 붙이세요.
cd /d "%~dp0"
title 입찰도서 인덱스 - 폴더 정리
set "OUT=%~1"
if not "%OUT%"=="" goto run
set /p "OUT='_인덱스' 결과 폴더 경로를 붙여 넣고 Enter: "
:run
set "OUT=%OUT:"=%"
python -m bid_index organize "%OUT%"
pause
