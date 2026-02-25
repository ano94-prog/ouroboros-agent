@echo off
title Trading Bots Launcher
color 0A

echo ========================================
echo       TRADING BOTS LAUNCHER
echo ========================================
echo.

set "ROOT=C:\Users\ANOUAR\Desktop\trading-bots-main"
set "LOGS=%ROOT%\logs"
set "PYTHON=python"

:: Create logs folder if it doesn't exist
if not exist "%LOGS%" mkdir "%LOGS%"

echo Logs will be saved to: %LOGS%
echo.

echo [1/6] Starting KuCoin Trader Bot...
start "KuCoin Trader" cmd /c "cd /d "%ROOT%\kucoin_trader" && %PYTHON% -u cron_bot.py >> "%LOGS%\kucoin_trader.log" 2>&1"
timeout /t 2 /nobreak >nul

echo [2/6] Starting KuCoin Futures Bot...
start "KuCoin Futures" cmd /c "cd /d "%ROOT%\Kucoin-futures-bot" && %PYTHON% -u cron_futures.py >> "%LOGS%\kucoin_futures.log" 2>&1"
timeout /t 2 /nobreak >nul

echo [3/6] Starting KuCoin DCA Bot...
start "KuCoin DCA" cmd /c "cd /d "%ROOT%\kucoin_dca" && %PYTHON% -u dca_bot.py >> "%LOGS%\kucoin_dca.log" 2>&1"
timeout /t 2 /nobreak >nul

echo [4/6] Starting KuCoin Grid Bot...
start "KuCoin Grid" cmd /c "cd /d "%ROOT%\kucoin_grid" && %PYTHON% -u grid_bot.py >> "%LOGS%\kucoin_grid.log" 2>&1"
timeout /t 2 /nobreak >nul

echo [5/6] Starting Polymarket Bot...
start "Polymarket" cmd /c "cd /d "%ROOT%\polymarket-trading-bot" && %PYTHON% -u bot.py >> "%LOGS%\polymarket.log" 2>&1"
timeout /t 2 /nobreak >nul

echo [6/6] Starting XAUUSD SMC Bot...
start "XAUUSD SMC" cmd /c "cd /d "%ROOT%\xauusd_smc_bot" && %PYTHON% -u bot.py >> "%LOGS%\xauusd_smc.log" 2>&1"
timeout /t 2 /nobreak >nul

echo.
echo ========================================
echo  All 6 bots launched!
echo.
echo  Check logs in: %LOGS%
echo.
echo  Scan ALL logs for errors:
echo  findstr /i "error exception traceback" "%LOGS%\*.log"
echo ========================================
pause >nul
