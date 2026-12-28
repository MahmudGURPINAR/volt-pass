@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "ROOT=%~dp0"
set "VENV_PY=%ROOT%.venv\Scripts\python.exe"
set "FRONTEND_DIR=%ROOT%frontend"

echo ============================================================
echo   VOLT PASS - Canli Etkinlik Biletleme ve Kapi Kontrolu
echo ============================================================
echo.

if not exist "%VENV_PY%" (
    echo [1/4] Python sanal ortami (.venv) olusturuluyor...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv "%ROOT%.venv"
    ) else (
        python -m venv "%ROOT%.venv"
    )
    if not exist "%VENV_PY%" (
        echo [HATA] Python 3.12+ bulunamadi. Lutfen Python kurup tekrar deneyin.
        pause
        exit /b 1
    )
)

"%VENV_PY%" -c "import fastapi, uvicorn, pydantic, segno" >nul 2>nul
if not %errorlevel%==0 (
    echo [2/4] Backend Python bagimliliklari kuruluyor...
    "%VENV_PY%" -m pip install -r "%ROOT%requirements.txt"
    if not %errorlevel%==0 (
        echo [HATA] Backend bagimliliklari kurulamadi.
        pause
        exit /b 1
    )
) else (
    echo [2/4] Backend bagimliliklari hazir.
)

if not exist "%FRONTEND_DIR%\node_modules" (
    echo [3/4] Frontend Node.js bagimliliklari kuruluyor...
    where npm >nul 2>nul
    if not %errorlevel%==0 (
        echo [HATA] Node.js / npm bulunamadi. Lutfen Node.js 20+ kurup tekrar deneyin.
        pause
        exit /b 1
    )
    call npm --prefix "%FRONTEND_DIR%" install
    if not %errorlevel%==0 (
        echo [HATA] Frontend bagimliliklari kurulamadi.
        pause
        exit /b 1
    )
) else (
    echo [3/4] Frontend bagimliliklari hazir.
)

echo [4/4] Servisler baslatiliyor...
start "VOLT PASS Backend (8020)" /D "%ROOT%" cmd /k ""%VENV_PY%" -m uvicorn backend.main:app --host 127.0.0.1 --port 8020"
start "VOLT PASS Frontend (5175)" /D "%FRONTEND_DIR%" cmd /k "npm run dev"

timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:5175"

echo.
echo   Arayuz : http://127.0.0.1:5175
echo   API    : http://127.0.0.1:8020/docs
echo.
echo   Kapatmak icin acilan Backend ve Frontend pencerelerini kapatabilirsiniz.
endlocal
