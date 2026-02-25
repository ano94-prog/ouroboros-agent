@echo off
title Setup .env Files
color 0A

echo ========================================
echo        TRADING BOTS - ENV SETUP
echo ========================================
echo.

set "ROOT=C:\Users\ANOUAR\Desktop\trading-bots-main"

:: ── KuCoin Trader .env ───────────────────────────────────────────────────────
echo [1/4] Writing kucoin_trader .env...
(
echo KUCOIN_API_KEY=69919d3118db160001954f8e
echo KUCOIN_API_SECRET=81e31b61-d133-40e1-b587-4fe0afbb5b7d
echo KUCOIN_API_PASSPHRASE=ANOir2020?!
echo TRADING_PAIR=BTC-USDT
echo TIMEFRAME=5m
echo EMA_FAST=7
echo EMA_SLOW=21
echo RISK_PER_TRADE=0.015
echo STOP_LOSS_PERCENT=0.015
echo TAKE_PROFIT_PERCENT=0.03
echo TRAILING_STOP_PERCENT=0.01
echo TELEGRAM_BOT_TOKEN=8369805165:AAFeo5LR2rOb_mlJUNkOswArv6BtF8Uck3E
echo TELEGRAM_CHAT_ID=7954609199
) > "%ROOT%\kucoin_trader\.env"
echo       Done.

:: ── KuCoin Futures .env ──────────────────────────────────────────────────────
echo [2/4] Writing Kucoin-futures-bot .env...
(
echo KUCOIN_FUTURES_API_KEY=699baf099bf6920001a944da
echo KUCOIN_FUTURES_API_SECRET=21aa2b54-b837-4fa0-b933-9ee61626423e
echo KUCOIN_FUTURES_PASSPHRASE=ANOir2020?!
echo TELEGRAM_BOT_TOKEN=7954609199:AAH7iVOm2V9ZgCgwP-zXlV7xJt6mF8fY7x8
echo TELEGRAM_CHAT_ID=7954609199
) > "%ROOT%\Kucoin-futures-bot\.env"
echo       Done.

:: ── Polymarket .env ──────────────────────────────────────────────────────────
echo [3/4] Writing polymarket-trading-bot .env...
(
echo PRIVATE_KEY=ff1ae9efa78124972203db44d55c2c0fa1c06d3370aaf9c6c3cb1a500e699971
echo POLY_API_KEY=019c8844-ff75-70d2-9d54-b8eefbc723e4
echo POLY_API_SECRET=uJ2upC6u-TU-bjZfIQM9ViSwzdODDKNAUmvkE22WrcI=
echo POLY_API_PASSPHRASE=beb8df33e5549c0f9f5f2f7160e20b32076cfe72502fbeee10e2925e96595c32
echo POLY_FUNDER=0x90AF743B072e8719725D6075EaC431511A0A753B
echo POLYGON_RPC=https://rpc.ankr.com/polygon/4d85d990dc51f2517046334cc767819d3f6f0e6b921d2bf8d94ea5822b6f7d14
echo STAKE_USDC=1
echo MAX_DRAWDOWN_PERCENT=30
echo DRY_RUN=false
echo STRATEGY=arbitrage
echo MARKET_SLUGS=all
echo UNDERDOG_MODE=false
echo PROXY=
echo ARB_THRESHOLD=0.995
echo GARCH_VOL_THRESHOLD=0.0015
echo GARCH_LOOKBACK=100
) > "%ROOT%\polymarket-trading-bot\.env"
echo       Done.

:: ── XAUUSD SMC Bot .env ──────────────────────────────────────────────────────
echo [4/4] Writing xauusd_smc_bot .env...
(
echo METAAPI_TOKEN=eyJhbGciOiJSUzUxMiIsInR5cCI6IkpXVCJ9.eyJfaWQiOiJiNzcxNzJjM2JmZTc3YTRiOTYxZjJhNDM2ODYxMzVjNCIsImFjY2Vzc1J1bGVzIjpbeyJpZCI6InRyYWRpbmctYWNjb3VudC1tYW5hZ2VtZW50LWFwaSIsIm1ldGhvZHMiOlsidHJhZGluZy1hY2NvdW50LW1hbmFnZW1lbnQtYXBpOnJlc3Q6cHVibGljOio6KiJdLCJyb2xlcyI6WyJyZWFkZXIiLCJ3cml0ZXIiXSwicmVzb3VyY2VzIjpbIio6JFVTRVJfSUQkOioiXX0seyJpZCI6Im1ldGFhcGktcmVzdC1hcGkiLCJtZXRob2RzIjpbIm1ldGFhcGktYXBpOnJlc3Q6cHVibGljOio6KiJdLCJyb2xlcyI6WyJyZWFkZXIiLCJ3cml0ZXIiXSwicmVzb3VyY2VzIjpbIio6JFVTRVJfSUQkOioiXX0seyJpZCI6Im1ldGFhcGktcnBjLWFwaSIsIm1ldGhvZHMiOlsibWV0YWFwaS1hcGk6d3M6cHVibGljOio6KiJdLCJyb2xlcyI6WyJyZWFkZXIiLCJ3cml0ZXIiXSwicmVzb3VyY2VzIjpbIio6JFVTRVJfSUQkOioiXX0seyJpZCI6Im1ldGFhcGktcmVhbC10aW1lLXN0cmVhbWluZy1hcGkiLCJtZXRob2RzIjpbIm1ldGFhcGktYXBpOndzOnB1YmxpYzoqOioiXSwicm9sZXMiOlsicmVhZGVyIiwid3JpdGVyIl0sInJlc291cmNlcyI6WyIqOiRVU0VSX0lEJDoqIl19LHsiaWQiOiJtZXRhc3RhdHMtYXBpIiwibWV0aG9kcyI6WyJtZXRhc3RhdHMtYXBpOnJlc3Q6cHVibGljOio6KiJdLCJyb2xlcyI6WyJyZWFkZXIiLCJ3cml0ZXIiXSwicmVzb3VyY2VzIjpbIio6JFVTRVJfSUQkOioiXX0seyJpZCI6InJpc2stbWFuYWdlbWVudC1hcGkiLCJtZXRob2RzIjpbInJpc2stbWFuYWdlbWVudC1hcGk6cmVzdDpwdWJsaWM6KjoqIl0sInJvbGVzIjpbInJlYWRlciIsIndyaXRlciJdLCJyZXNvdXJjZXMiOlsiKjokVVNFUl9JRCQ6KiJdfSx7ImlkIjoiY29weWZhY3RvcnktYXBpIiwibWV0aG9kcyI6WyJjb3B5ZmFjdG9yeS1hcGk6cmVzdDpwdWJsaWM6KjoqIl0sInJvbGVzIjpbInJlYWRlciIsIndyaXRlciJdLCJyZXNvdXJjZXMiOlsiKjokVVNFUl9JRCQ6KiJdfSx7ImlkIjoibXQtbWFuYWdlci1hcGkiLCJtZXRob2RzIjpbIm10LW1hbmFnZXItYXBpOnJlc3Q6ZGVhbGluZzoqOioiLCJtdC1tYW5hZ2VyLWFwaTpyZXN0OnB1YmxpYzoqOioiXSwicm9sZXMiOlsicmVhZGVyIiwid3JpdGVyIl0sInJlc291cmNlcyI6WyIqOiRVU0VSX0lEJDoqIl19LHsiaWQiOiJiaWxsaW5nLWFwaSIsIm1ldGhvZHMiOlsiYmlsbGluZy1hcGk6cmVzdDpwdWJsaWM6KjoqIl0sInJvbGVzIjpbInJlYWRlciJdLCJyZXNvdXJjZXMiOlsiKjokVVNFUl9JRCQ6KiJdfV0sImlnbm9yZVJhdGVMaW1pdHMiOmZhbHNlLCJ0b2tlbklkIjoiMjAyMTAyMTMiLCJpbXBlcnNvbmF0ZWQiOmZhbHNlLCJyZWFsVXNlcklkIjoiYjc3MTcyYzNiZmU3N2E0Yjk2MWYyYTQzNjg2MTM1YzQiLCJpYXQiOjE3NzEzMzU4OTMsImV4cCI6MTc3OTExMTg5M30.QoXhaRAdZhEx043-bDuFprv0KPURF9FJb7TeW-W1X5JDJ9FvBI2JeSH43nrTp1Xs_UkZIySJXRGuZSzSeXTL5ay-U7T1w-rfL1vvAQfHAMIuxLcMSak9FpSbqo77RqXAvuxnr-r74zB7NtvTUmCaIKnTPL5EK9wjYuC7Npr82unjuONSmlqylM01WIALIvaOvFVTrf48cufz1pA8a2_C_cLJwzm2F6Y1ciB0Bsbh3kB2f7MZuQC5AhDyFnLOioDEr9Hv_KvQkxeLjJNlqEGPmovU8qGF2I5OmhqJULCqP77rqHtZKHR4ZBiulwAQN9AnSxLMrb1AsvXRLGkLajZoZ7o8OUHojSybFQP7NziuKg86S5qr4K4XJFSJvSuuAdwZzh3Q7lKbmLJHAng3k2fnShzZIbCVjEFOFArMe5pfdte42Vw9hSyUwwYXE7WiJVQpEJKAt4g5zY7Pt94Tshpki8VoWJPRfswWxXaj5HPfm6FA0yVWD6LLZDO35wfm2ZDa05w7a1VN3yG8a6myb_eTYHZaOl2GHTzuSJcGV59pZDdxjQae4susj_HF0YY3gXR8zwWMCclTuQoSw4zuvvsc1odi79YGHw1DgDl4DkpzZM3N7a-b3UigYglJxcvQ_Z5jdNJdvjRRIw34LdohQc2T8TEg4x4DTyKPxD2wZHQcFKo
echo METAAPI_ACCOUNT_ID=9ddba2b8-9d8d-4171-aa70-114e109476bf
echo TELEGRAM_BOT_TOKEN=8369805165:AAFeo5LR2rOb_mlJUNkOswArv6BtF8Uck3E
echo TELEGRAM_CHAT_ID=7954609199
) > "%ROOT%\xauusd_smc_bot\.env"
echo       Done.

echo.
echo ========================================
echo  All .env files written successfully!
echo  DELETE THIS BAT FILE NOW for security.
echo ========================================
pause >nul
