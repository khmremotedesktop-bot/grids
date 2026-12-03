@echo off
rem 입찰도서 정리 · 인덱스 - 1단계: 스캔 + 인덱스 엑셀. 이 파일은 CP949(ANSI) + CRLF로 저장합니다 (UTF-8이면 cmd가 한글 줄을 잘못 읽음).
cd /d "%~dp0"
title 입찰도서 인덱스 - 스캔
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo [오류] 파이썬 또는 pip를 찾을 수 없습니다. Python 3.10 이상을 설치해 주세요.
  pause
  exit /b 1
)
set "SRC=%~1"
if not "%SRC%"=="" goto run
echo 입찰도서 폴더를 이 파일 위에 끌어다 놓아도 됩니다.
set /p "SRC=입찰도서 폴더 경로를 붙여 넣고 Enter: "
:run
set "SRC=%SRC:"=%"
if not exist "%SRC%\" (
  echo [오류] 폴더가 아닙니다: %SRC%
  pause
  exit /b 1
)
python -m bid_index all "%SRC%"
echo.
echo 결과 폴더: "%SRC%_인덱스"
echo   - 입찰도서_인덱스.xlsx : 인덱스 (노란 '수정_' 열로 고칠 수 있음)
echo   - 보내기_스캔요약.zip  : 개발용으로 보낼 파일
start "" "%SRC%_인덱스"
pause
