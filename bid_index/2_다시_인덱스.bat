@echo off
rem 2단계: 인덱스 엑셀의 '수정_' 열을 고친 뒤 다시 분류. '<폴더>_인덱스' 폴더를 이 파일 위에 끌어다 놓기. CP949 + CRLF.
cd /d "%~dp0"
title 입찰도서 인덱스 - 고친 값 반영
set "OUT=%~1"
if not "%OUT%"=="" goto run
set /p "OUT='_인덱스' 결과 폴더 경로를 붙여 넣고 Enter: "
:run
set "OUT=%OUT:"=%"
python -m bid_index index "%OUT%"
start "" "%OUT%"
pause
