#!/bin/bash
export KUCOIN_API_KEY="69919d3118db160001954f8e"
export KUCOIN_API_SECRET="81e31b61-d133-40e1-b587-4fe0afbb5b7d"
export KUCOIN_API_PASSPHRASE="ANOir2020?!"
cd /root/kucoin_grid
exec python3 grid_bot.py >> grid_bot.log 2>&1
