#!/usr/bin/env python3
"""
Polymarket Trading Bot - Systemd Service Version
Integrated with AsyncConnectionManager for high resilience.
"""

import sys
import os
import asyncio
import httpx
import logging

# Add root directory to path to import connection_manager
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from connection_manager import AsyncConnectionManager
from bot import main as original_main

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(message)s")
logger = logging.getLogger("polymarket_bot")

CLOB_BASE = "https://clob.polymarket.com"

# Failover RPC endpoints
RPC_ENDPOINTS = [
    os.getenv("POLYGON_RPC_URL", "https://polygon-rpc.com"),
    "https://rpc.ankr.com/polygon",
    "https://polygon.llamarpc.com",
    "https://polygon-mainnet.public.blastapi.io"
]

_current_rpc_idx = 0

def get_rpc_url() -> str:
    """Round-robin RPC failover."""
    global _current_rpc_idx
    return RPC_ENDPOINTS[_current_rpc_idx % len(RPC_ENDPOINTS)]

def rotate_rpc():
    """Switch to next RPC on failure."""
    global _current_rpc_idx
    old = RPC_ENDPOINTS[_current_rpc_idx % len(RPC_ENDPOINTS)]
    _current_rpc_idx += 1
    new = RPC_ENDPOINTS[_current_rpc_idx % len(RPC_ENDPOINTS)]
    logger.warning(f"Rotating RPC from {old} to {new}")
    os.environ["POLYGON_RPC_URL"] = new

async def connect_polymarket():
    """Verify CLOB API is reachable."""
    async with httpx.AsyncClient() as client:
        # Verify CLOB API
        resp = await client.get(f"{CLOB_BASE}/markets", timeout=15, params={"limit": 1})
        if resp.status_code != 200:
            raise ConnectionError(f"CLOB API error: {resp.status_code}")

        # Verify RPC
        rpc = get_rpc_url()
        try:
            rpc_resp = await client.post(rpc, json={
                "jsonrpc": "2.0", "method": "eth_blockNumber",
                "params": [], "id": 1
            }, timeout=10)
            if rpc_resp.status_code != 200:
                rotate_rpc()
                raise ConnectionError(f"RPC {rpc} failed, rotating")
        except Exception as e:
            rotate_rpc()
            raise ConnectionError(f"RPC {rpc} failed, rotating: {e}")

        logger.info(f"Connected to Polymarket CLOB. Using RPC: {rpc}")

def health_check_polymarket() -> bool:
    """Lightweight health check via synchronous requests (handled gracefully by mgr)."""
    # AsyncConnectionManager wraps this in its own loop if needed, but since health checks
    # are often run synchronously by the manager's check loop, we can just use requests here
    import requests
    try:
        resp = requests.get(f"{CLOB_BASE}/markets", params={"limit": 1}, timeout=10)
        return resp.status_code == 200
    except Exception:
        return False

async def polymarket_trading_iteration():
    """One iteration of your Polymarket strategy."""
    try:
        # Overwrite the RPC URL so the bot picks up the currently active/healthy one
        os.environ["POLYGON_RPC_URL"] = get_rpc_url()
        
        # We run the original bot's main(). It runs until cancelled/crashed.
        await original_main()
    except httpx.ReadTimeout as e:
        logger.warning(f"httpx timeout, treating as DEGRADED: {e}")
        await asyncio.sleep(10)
    except Exception as e:
        # For JSONDecodeError or other unexpected errors, wait and let the manager retry 
        # instead of fatal crash.
        logger.warning(f"Polymarket API returned error, treating as DEGRADED: {e}")
        await asyncio.sleep(15)
        raise e  # Let ConnectionManager backoff trigger

if __name__ == "__main__":
    mgr = AsyncConnectionManager(
        name="polymarket",
        connect_fn=connect_polymarket,
        health_check_fn=health_check_polymarket,
        log_path="logs/watchdog_polymarket.log",
        max_retries=15,
        base_delay=5.0,
        max_delay=300.0,
        heartbeat_interval=60,
    )
    # The original bot runs in a continuous loop, so we just run it with resilience
    asyncio.run(mgr.run_with_resilience(polymarket_trading_iteration))
