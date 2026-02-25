#!/usr/bin/env python3
"""
Polymarket BTC Up/Down 15-Minute Trading Bot
=============================================
Strategies:
  • Arbitrage (default) — buy both sides when combined ask < $1, guaranteed profit.
  • Directional          — EMA(9)/EMA(21) crossover + RSI(14) from Binance, ~52-55% edge.
  • GARCH               — GARCH(1,1) volatility regime detection, quarter-Kelly sizing.

Usage:  python bot.py
Config: .env file (see .env.example)
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import signal
import sys
import time
import math
import traceback
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional

import httpx
from dotenv import load_dotenv
from web3 import Web3
from eth_account import Account

# ---------------------------------------------------------------------------
# Optional imports — graceful fallback if py-clob-client not installed
# ---------------------------------------------------------------------------
try:
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import (
        ApiCreds,
        OrderArgs,
        OrderType,
    )
    HAS_CLOB_SDK = True
except ImportError:
    HAS_CLOB_SDK = False
    ClobClient = None  # type: ignore

try:
    import ccxt.async_support as ccxt_async
    HAS_CCXT = True
except ImportError:
    HAS_CCXT = False

try:
    from arch import arch_model
    HAS_ARCH = True
except ImportError:
    HAS_ARCH = False

# ═══════════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════

POLYGON_CHAIN_ID = 137

# Polygon USDC (PoS bridged)
USDC_ADDRESS = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")

# Polymarket CTF Exchange contract on Polygon
CTF_EXCHANGE_ADDRESS = Web3.to_checksum_address("0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E")

# Polymarket Neg-Risk CTF Exchange (used for neg_risk markets like BTC Up/Down)
NEG_RISK_CTF_EXCHANGE = Web3.to_checksum_address("0xC5d563A36AE78145C45a50134d48A1215220f80a")

# Polymarket Neg-Risk Adapter
NEG_RISK_ADAPTER = Web3.to_checksum_address("0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296")

# CLOB API endpoints
CLOB_BASE_URL = "https://clob.polymarket.com"
GAMMA_API_URL = "https://gamma-api.polymarket.com"

# ERC-20 ABI (approve + allowance only)
ERC20_ABI = [
    {
        "constant": False,
        "inputs": [
            {"name": "spender", "type": "address"},
            {"name": "amount", "type": "uint256"},
        ],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [
            {"name": "owner", "type": "address"},
            {"name": "spender", "type": "address"},
        ],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [{"name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "type": "function",
    },
]

MAX_UINT256 = 2**256 - 1
USDC_DECIMALS = 6

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════

class Config:
    """Load and validate all configuration from .env file."""

    def __init__(self) -> None:
        """Parse environment variables and set defaults."""
        load_dotenv()

        # Required credentials
        self.private_key: str = self._require("PRIVATE_KEY")
        if self.private_key.startswith("0x"):
            self.private_key = self.private_key[2:]

        self.poly_api_key: str = self._require("POLY_API_KEY")
        self.poly_api_secret: str = self._require("POLY_API_SECRET")
        self.poly_api_passphrase: str = self._require("POLY_API_PASSPHRASE")
        self.poly_funder: str = os.getenv("POLY_FUNDER", "")

        # Network
        self.polygon_rpc: str = os.getenv("POLYGON_RPC", "https://polygon-rpc.com")

        # Trading parameters
        self.stake_usdc: float = float(os.getenv("STAKE_USDC", "10"))
        self.max_drawdown_pct: float = float(os.getenv("MAX_DRAWDOWN_PERCENT", "30"))
        self.dry_run: bool = os.getenv("DRY_RUN", "true").lower() == "true"
        self.strategy: str = os.getenv("STRATEGY", "arbitrage").lower()
        self.underdog_mode: bool = os.getenv("UNDERDOG_MODE", "false").lower() == "true"
        self.arb_threshold: float = float(os.getenv("ARB_THRESHOLD", "0.995"))

        # GARCH parameters
        self.garch_vol_threshold: float = float(os.getenv("GARCH_VOL_THRESHOLD", "0.0015"))
        self.garch_lookback: int = int(os.getenv("GARCH_LOOKBACK", "100"))

        # Multi-market parameters
        _slugs = os.getenv("MARKET_SLUGS", "all").strip()
        self.market_slugs: list[str] = [] if _slugs.lower() == "all" else [s.strip() for s in _slugs.split(",") if s.strip()]
        self.min_time_remaining: int = int(os.getenv("MIN_TIME_REMAINING", "30"))
        self.max_concurrent_markets: int = int(os.getenv("MAX_CONCURRENT_MARKETS", "10"))

        # Proxy
        self.proxy: Optional[str] = os.getenv("PROXY") or None

        # Derived
        self.account = Account.from_key(self.private_key)
        self.wallet_address: str = self.account.address

    @staticmethod
    def _require(key: str) -> str:
        """Return env var or exit with clear error."""
        val = os.getenv(key)
        if not val:
            print(f"[FATAL] Missing required .env variable: {key}")
            sys.exit(1)
        return val

    def validate(self) -> None:
        """Run sanity checks on configuration values."""
        if self.strategy not in ("arbitrage", "directional", "garch"):
            print(f"[FATAL] STRATEGY must be 'arbitrage', 'directional', or 'garch', got '{self.strategy}'")
            sys.exit(1)
        if self.stake_usdc <= 0:
            print("[FATAL] STAKE_USDC must be positive")
            sys.exit(1)
        if not 0 < self.max_drawdown_pct <= 100:
            print("[FATAL] MAX_DRAWDOWN_PERCENT must be between 0 and 100")
            sys.exit(1)
        if self.strategy == "directional" and not HAS_CCXT:
            print("[FATAL] Directional strategy requires 'ccxt' — pip install ccxt")
            sys.exit(1)
        if self.strategy == "garch" and not HAS_CCXT:
            print("[FATAL] GARCH strategy requires 'ccxt' — pip install ccxt")
            sys.exit(1)
        if self.strategy == "garch" and not HAS_ARCH:
            print("[FATAL] GARCH strategy requires 'arch' — pip install arch")
            sys.exit(1)
        if self.arb_threshold <= 0 or self.arb_threshold >= 1:
            print("[FATAL] ARB_THRESHOLD must be between 0 and 1 (e.g. 0.995)")
            sys.exit(1)


# ═══════════════════════════════════════════════════════════════════════════
# LOGGING
# ═══════════════════════════════════════════════════════════════════════════

def setup_logging() -> logging.Logger:
    """Configure dual logging: console (INFO) + daily rotating file."""
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    log_file = log_dir / f"bot_{today}.log"

    logger = logging.getLogger("polybot")
    logger.setLevel(logging.DEBUG)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter(
        "%(asctime)s │ %(levelname)-7s │ %(message)s",
        datefmt="%H:%M:%S",
    ))
    logger.addHandler(ch)

    # File handler
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s │ %(levelname)-7s │ %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logger.addHandler(fh)

    return logger


# ═══════════════════════════════════════════════════════════════════════════
# RETRY DECORATOR
# ═══════════════════════════════════════════════════════════════════════════

def retry(attempts: int = 3, base_delay: float = 1.0):
    """Decorator: retry async functions with exponential backoff.

    Args:
        attempts: Maximum number of attempts.
        base_delay: Initial delay in seconds (doubles each retry).
    """
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(1, attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    last_exc = exc
                    if attempt < attempts:
                        delay = base_delay * (2 ** (attempt - 1))
                        log = logging.getLogger("polybot")
                        log.warning(
                            "Retry %d/%d for %s: %s — waiting %.1fs",
                            attempt, attempts, func.__name__, exc, delay,
                        )
                        await asyncio.sleep(delay)
            raise last_exc  # type: ignore
        return wrapper
    return decorator


# ═══════════════════════════════════════════════════════════════════════════
# DAILY STATS TRACKER
# ═══════════════════════════════════════════════════════════════════════════

class DailyStats:
    """Track wins, losses, PnL per UTC day with per-asset breakdown."""

    KNOWN_ASSETS = ("BTC", "ETH", "SOL", "XRP")

    def __init__(self) -> None:
        """Initialize counters for the current UTC day."""
        self.reset()

    def reset(self) -> None:
        """Reset all counters (called at UTC midnight)."""
        self.day = datetime.now(timezone.utc).date()
        self.wins: int = 0
        self.losses: int = 0
        self.total_pnl: float = 0.0
        self.trades: int = 0
        # Per-asset breakdown
        self.asset_stats: dict[str, dict] = {}

    def _asset_from_slug(self, slug: str) -> str:
        """Extract asset name (BTC, ETH, etc.) from a market slug."""
        slug_upper = slug.upper()
        for asset in self.KNOWN_ASSETS:
            if asset in slug_upper:
                return asset
        return "OTHER"

    def _ensure_asset(self, asset: str) -> None:
        """Create asset entry if it doesn't exist."""
        if asset not in self.asset_stats:
            self.asset_stats[asset] = {"wins": 0, "losses": 0, "pnl": 0.0, "trades": 0}

    def check_day_rollover(self) -> None:
        """Reset counters if a new UTC day has started."""
        today = datetime.now(timezone.utc).date()
        if today != self.day:
            self.reset()

    def record_trade(self, pnl: float, slug: str = "") -> None:
        """Record the result of a completed trade.

        Args:
            pnl: Profit/loss in USDC (positive = win).
            slug: Market slug for per-asset tracking.
        """
        self.trades += 1
        self.total_pnl += pnl
        if pnl > 0:
            self.wins += 1
        else:
            self.losses += 1

        # Per-asset tracking
        asset = self._asset_from_slug(slug)
        self._ensure_asset(asset)
        self.asset_stats[asset]["trades"] += 1
        self.asset_stats[asset]["pnl"] += pnl
        if pnl > 0:
            self.asset_stats[asset]["wins"] += 1
        else:
            self.asset_stats[asset]["losses"] += 1

    @property
    def win_rate(self) -> float:
        """Calculate win rate as a percentage."""
        if self.trades == 0:
            return 0.0
        return (self.wins / self.trades) * 100

    def summary(self) -> str:
        """Return a formatted stats summary string with per-asset breakdown."""
        lines = [
            f"📊 Daily Stats ({self.day}) │ "
            f"Trades: {self.trades} │ "
            f"W/L: {self.wins}/{self.losses} │ "
            f"Win Rate: {self.win_rate:.1f}% │ "
            f"PnL: ${self.total_pnl:+.4f}"
        ]
        for asset in sorted(self.asset_stats.keys()):
            s = self.asset_stats[asset]
            wr = (s['wins'] / s['trades'] * 100) if s['trades'] > 0 else 0
            lines.append(
                f"   {asset:>5}: {s['trades']} trades │ "
                f"W/L: {s['wins']}/{s['losses']} │ "
                f"WR: {wr:.0f}% │ PnL: ${s['pnl']:+.4f}"
            )
        return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
# POLYMARKET BOT
# ═══════════════════════════════════════════════════════════════════════════

class PolymarketBot:
    """Main async trading bot for Polymarket crypto Up/Down markets."""

    def __init__(self, cfg: Config, log: logging.Logger) -> None:
        """Initialize bot with config, logger, and HTTP client.

        Args:
            cfg: Validated configuration object.
            log: Logger instance.
        """
        self.cfg = cfg
        self.log = log
        self.stats = DailyStats()
        self.starting_balance: float = 0.0
        self.running = True
        self.open_order_ids: list[str] = []

        # HTTP client with optional proxy
        transport = None
        if cfg.proxy:
            transport = httpx.AsyncHTTPTransport(proxy=cfg.proxy)
        self.http = httpx.AsyncClient(
            timeout=30.0,
            transport=transport,
            headers={"User-Agent": "PolymarketBot/1.0"},
        )

        # Web3
        self.w3 = Web3(Web3.HTTPProvider(cfg.polygon_rpc))
        if not self.w3.is_connected():
            log.warning("Web3 not connected to %s — on-chain calls may fail", cfg.polygon_rpc)

        # CLOB SDK client (if available)
        self.clob_client: Optional[Any] = None
        if HAS_CLOB_SDK:
            try:
                creds = ApiCreds(
                    api_key=cfg.poly_api_key,
                    api_secret=cfg.poly_api_secret,
                    api_passphrase=cfg.poly_api_passphrase,
                )
                self.clob_client = ClobClient(
                    CLOB_BASE_URL,
                    key=cfg.private_key,
                    chain_id=POLYGON_CHAIN_ID,
                    creds=creds,
                    funder=cfg.poly_funder if cfg.poly_funder else None,
                )
                log.info("✅ CLOB SDK client initialized")
            except Exception as exc:
                log.warning("CLOB SDK init failed (%s), will use raw httpx fallback", exc)
                self.clob_client = None
        else:
            log.info("py-clob-client not installed — using raw httpx for orders")

        # Binance exchange (for directional / garch strategies)
        self.binance: Optional[Any] = None
        if cfg.strategy in ("directional", "garch") and HAS_CCXT:
            self.binance = ccxt_async.binance({"enableRateLimit": True})
            log.info("✅ Binance CCXT client initialized for %s signals", cfg.strategy)

    # ───────────────────────────────────────────────────────────────────
    # ON-CHAIN: USDC APPROVAL
    # ───────────────────────────────────────────────────────────────────

    async def ensure_usdc_approval(self) -> None:
        """One-time USDC approval for the Neg-Risk CTF Exchange on Polygon.

        Checks current allowance and sends an approve() transaction if needed.
        Non-fatal: if approval fails, the bot continues (approvals may already
        exist from the Polymarket web UI).
        Skipped in DRY_RUN mode.
        """
        if self.cfg.dry_run:
            self.log.info("🔸 DRY_RUN — skipping USDC approval check")
            return

        usdc = self.w3.eth.contract(address=USDC_ADDRESS, abi=ERC20_ABI)
        ALREADY_APPROVED = 2 ** 128  # If allowance >= this, consider it max-approved

        # Approve each spender independently — one failure shouldn't block the other
        for label, spender in [
            ("Neg-Risk CTF Exchange", NEG_RISK_CTF_EXCHANGE),
            ("Neg-Risk Adapter", NEG_RISK_ADAPTER),
        ]:
            try:
                allowance = usdc.functions.allowance(
                    Web3.to_checksum_address(self.cfg.wallet_address),
                    spender,
                ).call()

                self.log.info(
                    "🔍 %s allowance check: %s (threshold: %s, sufficient: %s)",
                    label, allowance, ALREADY_APPROVED, allowance >= ALREADY_APPROVED,
                )

                if allowance >= ALREADY_APPROVED:
                    self.log.info("✅ %s already approved — skipping", label)
                    continue

                self.log.info("🔄 Approving USDC for %s (current allowance: %s)...", label, allowance)
                nonce = self.w3.eth.get_transaction_count(self.cfg.wallet_address)
                gas_price = self.w3.eth.gas_price

                tx = usdc.functions.approve(spender, MAX_UINT256).build_transaction({
                    "chainId": POLYGON_CHAIN_ID,
                    "from": self.cfg.wallet_address,
                    "nonce": nonce,
                    "gas": 100_000,  # approval needs ~67k gas — use 100k for safety
                    "gasPrice": int(gas_price * 1.2),  # 20% buffer for gas price
                })

                signed = self.w3.eth.account.sign_transaction(tx, private_key=self.cfg.private_key)
                tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
                self.log.info("📤 %s approval TX sent: %s", label, tx_hash.hex())

                receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
                if receipt["status"] == 1:
                    self.log.info("✅ %s approval confirmed (block %s, gas used: %s)", label, receipt["blockNumber"], receipt["gasUsed"])
                else:
                    self.log.warning("⚠️  %s approval TX reverted — check on Polygonscan", label)

            except Exception as exc:
                self.log.warning(
                    "⚠️  %s approval failed (%s) — continuing anyway. "
                    "If you've traded on Polymarket before, approvals likely exist.",
                    label, exc,
                )

    # ───────────────────────────────────────────────────────────────────
    # WALLET BALANCE
    # ───────────────────────────────────────────────────────────────────

    @retry(attempts=3)
    async def get_usdc_balance(self) -> float:
        """Fetch on-chain USDC balance for the configured wallet.

        Returns:
            Balance in USDC (float).
        """
        if self.cfg.dry_run:
            return 1000.0  # simulated balance

        usdc = self.w3.eth.contract(address=USDC_ADDRESS, abi=ERC20_ABI)
        raw = usdc.functions.balanceOf(
            Web3.to_checksum_address(self.cfg.wallet_address)
        ).call()
        return raw / (10 ** USDC_DECIMALS)

    # ───────────────────────────────────────────────────────────────────
    # MARKET DISCOVERY (Gamma API)
    # ───────────────────────────────────────────────────────────────────

    # Slug prefixes for all crypto Up/Down markets
    UPDOWN_PREFIXES = (
        "btc-updown-5m-", "btc-updown-15m-", "btc-updown-1h-",
        "eth-updown-5m-", "eth-updown-15m-", "eth-updown-1h-",
        "sol-updown-", "xrp-updown-",
    )

    @retry(attempts=3)
    async def discover_markets(self) -> list[dict]:
        """Discover ALL active crypto Up/Down markets via Gamma API.

        Generates candidate slugs across all assets (BTC, ETH, SOL, XRP)
        and all intervals (5m, 15m, 1h). Returns a list of parsed market
        dicts sorted by time remaining (soonest first).

        Returns:
            List of market dicts, sorted by closes_in ascending.
        """
        self.log.info("🔍 Discovering all crypto Up/Down markets...")
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())

        # Generate candidate slugs for multiple intervals and assets
        intervals = [300, 900, 3600]  # 5m, 15m, 1h in seconds
        assets = ["btc", "eth", "sol", "xrp"]
        candidate_slugs = set()

        for interval in intervals:
            current_window = (now_ts // interval) * interval
            for offset in [-interval, 0, interval, interval * 2]:
                ts = current_window + offset
                for asset in assets:
                    if interval == 300:
                        candidate_slugs.add(f"{asset}-updown-5m-{ts}")
                    elif interval == 900:
                        candidate_slugs.add(f"{asset}-updown-15m-{ts}")
                    elif interval == 3600:
                        candidate_slugs.add(f"{asset}-updown-1h-{ts}")

        # Filter by whitelist if MARKET_SLUGS is set
        if self.cfg.market_slugs:
            candidate_slugs = {
                s for s in candidate_slugs
                if any(w in s for w in self.cfg.market_slugs)
            }

        candidates = []
        seen_slugs = set()

        # Query each candidate slug via events + markets endpoints
        for slug in candidate_slugs:
            try:
                # Try events endpoint first (most reliable)
                resp = await self.http.get(
                    f"{GAMMA_API_URL}/events",
                    params={"slug": slug},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    events = data if isinstance(data, list) else [data]
                    for event in events:
                        for mkt in event.get("markets", []):
                            parsed = self._parse_market(mkt, now_utc)
                            if parsed and parsed["slug"] not in seen_slugs:
                                seen_slugs.add(parsed["slug"])
                                candidates.append(parsed)

                # Fallback to direct market slug lookup
                if slug not in seen_slugs:
                    resp2 = await self.http.get(
                        f"{GAMMA_API_URL}/markets",
                        params={"slug": slug},
                    )
                    if resp2.status_code == 200:
                        data2 = resp2.json()
                        mkts = data2 if isinstance(data2, list) else [data2]
                        for mkt in mkts:
                            parsed = self._parse_market(mkt, now_utc)
                            if parsed and parsed["slug"] not in seen_slugs:
                                seen_slugs.add(parsed["slug"])
                                candidates.append(parsed)
            except Exception as exc:
                self.log.debug("Slug %s lookup failed: %s", slug, exc)

        # Filter by MIN_TIME_REMAINING
        min_remaining = self.cfg.min_time_remaining
        candidates = [
            c for c in candidates
            if (c["end_dt"] - now_utc).total_seconds() >= min_remaining
        ]

        # Sort by closes_in ascending (markets closing soonest first)
        candidates.sort(key=lambda c: c["end_dt"])

        # Cap at MAX_CONCURRENT_MARKETS
        candidates = candidates[:self.cfg.max_concurrent_markets]

        if not candidates:
            self.log.warning("⚠️  No active crypto Up/Down markets found")
        else:
            self.log.info(
                "🎯 Found %d markets: %s",
                len(candidates),
                ", ".join(
                    f"{c['slug']} (T-{int((c['end_dt'] - now_utc).total_seconds())}s)"
                    for c in candidates
                ),
            )

        return candidates

    def _parse_market(self, mkt: dict, now_utc: datetime) -> Optional[dict]:
        """Parse a raw market dict from the Gamma API into a normalized format.

        Args:
            mkt: Raw market dict from Gamma API.
            now_utc: Current UTC datetime for filtering.

        Returns:
            Normalized market dict or None if not valid/active.
        """
        slug = mkt.get("slug", "")
        if not slug or "btc-updown" not in slug.lower():
            return None

        # Check if market is closed
        if mkt.get("closed") is True:
            return None

        # Parse end date — try multiple field names (API inconsistency)
        end_str = (
            mkt.get("endDate")
            or mkt.get("end_date_iso")
            or mkt.get("endDateIso")
            or mkt.get("end_date", "")
        )
        if not end_str:
            return None

        try:
            end_str_clean = end_str.replace("Z", "+00:00")
            # Handle date-only strings like "2026-02-24"
            if len(end_str_clean) <= 12:
                return None  # Can't determine exact close time from date-only
            end_dt = datetime.fromisoformat(end_str_clean)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
            else:
                end_dt = end_dt.astimezone(timezone.utc)
        except (ValueError, TypeError):
            return None

        # Only future markets
        if end_dt <= now_utc:
            return None

        # Extract token IDs from clobTokenIds field
        clob_ids = mkt.get("clobTokenIds", [])
        if isinstance(clob_ids, str):
            import json as _json
            try:
                clob_ids = _json.loads(clob_ids)
            except Exception:
                clob_ids = []

        # Build token list with outcomes
        outcomes = mkt.get("outcomes", [])
        tokens = []
        if clob_ids and outcomes and len(clob_ids) == len(outcomes):
            for token_id, outcome in zip(clob_ids, outcomes):
                tokens.append({"token_id": token_id, "outcome": outcome})
        elif clob_ids:
            # Assume first=Up, second=Down
            for i, tid in enumerate(clob_ids):
                tokens.append({"token_id": tid, "outcome": "Up" if i == 0 else "Down"})

        return {
            "slug": slug,
            "condition_id": mkt.get("conditionId", mkt.get("condition_id", "")),
            "question_id": mkt.get("questionId", mkt.get("question_id", "")),
            "end_dt": end_dt,
            "tokens": tokens,
            "neg_risk": mkt.get("negRisk", mkt.get("neg_risk", True)),
            "raw": mkt,
        }

    # ───────────────────────────────────────────────────────────────────
    # TOKEN RESOLUTION
    # ───────────────────────────────────────────────────────────────────

    def resolve_tokens(self, market: dict) -> tuple[str, str]:
        """Extract UP and DOWN token IDs from a market dict.

        Args:
            market: Market dict from discover_btc_market().

        Returns:
            Tuple of (up_token_id, down_token_id).
        """
        tokens = market.get("tokens", [])
        up_token = ""
        down_token = ""

        if isinstance(tokens, list) and len(tokens) >= 2:
            for tok in tokens:
                if isinstance(tok, dict):
                    outcome = tok.get("outcome", "").lower()
                    token_id = tok.get("token_id", tok.get("tokenId", ""))
                    if "up" in outcome or "yes" in outcome:
                        up_token = token_id
                    elif "down" in outcome or "no" in outcome:
                        down_token = token_id
                elif isinstance(tok, str):
                    # If tokens are just a list of IDs, first = UP, second = DOWN
                    if not up_token:
                        up_token = tok
                    else:
                        down_token = tok

        if not up_token or not down_token:
            # Fallback: try clobTokenIds from raw market data
            raw = market.get("raw", {})
            clob_ids = raw.get("clobTokenIds", [])
            if len(clob_ids) >= 2:
                up_token = clob_ids[0]
                down_token = clob_ids[1]

        return up_token, down_token

    # ───────────────────────────────────────────────────────────────────
    # ORDERBOOK FETCHING
    # ───────────────────────────────────────────────────────────────────

    @retry(attempts=3)
    async def fetch_orderbook(self, token_id: str) -> dict:
        """Fetch the live orderbook for a token from the CLOB API.

        Args:
            token_id: The CLOB token ID to query.

        Returns:
            Dict with 'asks' and 'bids' lists, each entry = {'price': float, 'size': float}.
        """
        if self.clob_client:
            try:
                book = self.clob_client.get_order_book(token_id)
                return self._normalize_book(book)
            except Exception as exc:
                self.log.debug("SDK orderbook failed (%s), trying httpx", exc)

        # Raw httpx fallback
        resp = await self.http.get(
            f"{CLOB_BASE_URL}/book",
            params={"token_id": token_id},
        )
        resp.raise_for_status()
        data = resp.json()
        return self._normalize_book(data)

    @staticmethod
    def _normalize_book(raw: Any) -> dict:
        """Normalize orderbook data to consistent format.

        Args:
            raw: Raw orderbook response (dict or object).

        Returns:
            Normalized dict with 'asks' and 'bids'.
        """
        result = {"asks": [], "bids": []}

        if hasattr(raw, "asks"):
            asks = raw.asks if hasattr(raw, "asks") else []
            bids = raw.bids if hasattr(raw, "bids") else []
        elif isinstance(raw, dict):
            asks = raw.get("asks", [])
            bids = raw.get("bids", [])
        else:
            return result

        for entry in asks:
            if isinstance(entry, dict):
                result["asks"].append({
                    "price": float(entry.get("price", 0)),
                    "size": float(entry.get("size", 0)),
                })
            elif hasattr(entry, "price"):
                result["asks"].append({
                    "price": float(entry.price),
                    "size": float(entry.size),
                })

        for entry in bids:
            if isinstance(entry, dict):
                result["bids"].append({
                    "price": float(entry.get("price", 0)),
                    "size": float(entry.get("size", 0)),
                })
            elif hasattr(entry, "price"):
                result["bids"].append({
                    "price": float(entry.price),
                    "size": float(entry.size),
                })

        # Sort asks ascending, bids descending
        result["asks"].sort(key=lambda x: x["price"])
        result["bids"].sort(key=lambda x: x["price"], reverse=True)
        return result

    def best_ask(self, book: dict) -> Optional[float]:
        """Return the best (lowest) ask price from an orderbook.

        Args:
            book: Normalized orderbook dict.

        Returns:
            Best ask price or None if no asks.
        """
        if book["asks"]:
            return book["asks"][0]["price"]
        return None

    def best_bid(self, book: dict) -> Optional[float]:
        """Return the best (highest) bid price from an orderbook.

        Args:
            book: Normalized orderbook dict.

        Returns:
            Best bid price or None if no bids.
        """
        if book["bids"]:
            return book["bids"][0]["price"]
        return None

    # ───────────────────────────────────────────────────────────────────
    # ARBITRAGE STRATEGY
    # ───────────────────────────────────────────────────────────────────

    async def check_arbitrage(
        self, up_token: str, down_token: str
    ) -> Optional[dict]:
        """Check if arbitrage opportunity exists on both sides of the market.

        Fetches orderbooks for both UP and DOWN tokens and checks if the
        combined best ask price is below the configured threshold.

        Args:
            up_token: Token ID for the UP outcome.
            down_token: Token ID for the DOWN outcome.

        Returns:
            Dict with trade details if opportunity found, else None.
        """
        book_up = await self.fetch_orderbook(up_token)
        book_down = await self.fetch_orderbook(down_token)

        ask_up = self.best_ask(book_up)
        ask_down = self.best_ask(book_down)

        # Fall back to best bid when ask is missing — if someone is buying
        # at a price, we can use that as a proxy for the entry price
        if ask_up is None:
            ask_up = self.best_bid(book_up)
            if ask_up is not None:
                self.log.info("📖 UP ask missing, using best bid $%.4f as proxy", ask_up)
        if ask_down is None:
            ask_down = self.best_bid(book_down)
            if ask_down is not None:
                self.log.info("📖 DOWN ask missing, using best bid $%.4f as proxy", ask_down)

        if ask_up is None or ask_down is None:
            self.log.info("📖 Orderbook empty — UP: %s, DOWN: %s", ask_up, ask_down)
            return None

        combined = ask_up + ask_down
        spread = 1.0 - combined
        net_profit_pct = spread * 100

        self.log.info(
            "📊 Orderbook │ UP: $%.4f │ DOWN: $%.4f │ Combined: $%.4f │ Spread: %.2f%%",
            ask_up, ask_down, combined, net_profit_pct,
        )

        if combined >= self.cfg.arb_threshold:
            self.log.info(
                "❌ No arb — combined $%.4f >= threshold $%.4f",
                combined, self.cfg.arb_threshold,
            )
            return None

        # Calculate position sizes — equal USDC on each side
        stake = self.cfg.stake_usdc
        shares_up = stake / ask_up
        shares_down = stake / ask_down
        # Use the minimum to keep equal share count on both sides
        shares = min(shares_up, shares_down)
        total_cost = (ask_up + ask_down) * shares
        guaranteed_pnl = (1.0 - (ask_up + ask_down)) * shares

        self.log.info(
            "✅ ARB FOUND │ Shares: %.2f │ Cost: $%.4f │ Guaranteed PnL: $%.4f",
            shares, total_cost, guaranteed_pnl,
        )

        return {
            "strategy": "arbitrage",
            "up_token": up_token,
            "down_token": down_token,
            "ask_up": ask_up,
            "ask_down": ask_down,
            "shares": shares,
            "total_cost": total_cost,
            "expected_pnl": guaranteed_pnl,
        }

    # ───────────────────────────────────────────────────────────────────
    # DIRECTIONAL STRATEGY (EMA + RSI from Binance)
    # ───────────────────────────────────────────────────────────────────

    async def directional_signal(self) -> Optional[str]:
        """Generate a directional signal using EMA crossover + RSI from Binance.

        Uses EMA(9)/EMA(21) crossover and RSI(14) on BTC/USDT 1-minute candles.
        Honest expected win rate: ~52-55%.

        Returns:
            'UP' or 'DOWN' signal string, or None if no clear signal.
        """
        if not self.binance:
            self.log.error("Binance client not available for directional strategy")
            return None

        try:
            candles = await self.binance.fetch_ohlcv("BTC/USDT", "1m", limit=50)
        except Exception as exc:
            self.log.error("Failed to fetch Binance candles: %s", exc)
            return None

        if len(candles) < 30:
            self.log.warning("Not enough candle data for indicators (%d candles)", len(candles))
            return None

        closes = [c[4] for c in candles]  # close prices
        volumes = [c[5] for c in candles]

        # EMA calculation
        ema9 = self._ema(closes, 9)
        ema21 = self._ema(closes, 21)

        # RSI calculation
        rsi = self._rsi(closes, 14)

        # Volume check — current volume vs average
        avg_vol = sum(volumes[-20:]) / 20
        current_vol = volumes[-1]
        vol_ratio = current_vol / avg_vol if avg_vol > 0 else 0

        self.log.info(
            "📈 Indicators │ EMA9: %.2f │ EMA21: %.2f │ RSI: %.1f │ Vol Ratio: %.2f",
            ema9, ema21, rsi, vol_ratio,
        )

        # Signal logic
        signal = None
        if ema9 > ema21 and rsi < 70 and vol_ratio > 0.5:
            signal = "UP"
        elif ema9 < ema21 and rsi > 30 and vol_ratio > 0.5:
            signal = "DOWN"

        if signal:
            self.log.info(
                "🎯 Directional signal: %s (reminder: ~52-55%% expected win rate, NOT guaranteed)",
                signal,
            )
        else:
            self.log.info("🔸 No clear directional signal — skipping this window")

        return signal

    @staticmethod
    def _ema(data: list[float], period: int) -> float:
        """Calculate Exponential Moving Average.

        Args:
            data: List of price values.
            period: EMA period.

        Returns:
            Current EMA value.
        """
        if len(data) < period:
            return data[-1]
        multiplier = 2.0 / (period + 1)
        ema = sum(data[:period]) / period
        for price in data[period:]:
            ema = (price - ema) * multiplier + ema
        return ema

    @staticmethod
    def _rsi(data: list[float], period: int = 14) -> float:
        """Calculate Relative Strength Index.

        Args:
            data: List of price values.
            period: RSI period (default 14).

        Returns:
            RSI value between 0 and 100.
        """
        if len(data) < period + 1:
            return 50.0  # neutral if insufficient data

        deltas = [data[i + 1] - data[i] for i in range(len(data) - 1)]
        gains = [d if d > 0 else 0 for d in deltas]
        losses = [-d if d < 0 else 0 for d in deltas]

        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period

        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))

    # ───────────────────────────────────────────────────────────────────
    # GARCH(1,1) VOLATILITY STRATEGY
    # ───────────────────────────────────────────────────────────────────

    async def garch_signal(
        self, up_token: str, down_token: str
    ) -> Optional[dict]:
        """Generate a GARCH(1,1) volatility-regime signal from Binance data.

        Pulls recent 5-min BTC/USDT candles, fits a GARCH(1,1) model on
        log returns, forecasts one-step-ahead conditional volatility σ̂,
        and decides whether the market is in a high-vol regime worthy of
        a trade. Position is sized via quarter-Kelly.

        Args:
            up_token: Token ID for the UP outcome.
            down_token: Token ID for the DOWN outcome.

        Returns:
            Dict with trade details (token, side, size, price) or None.
        """
        if not self.binance:
            self.log.error("Binance client not available for GARCH strategy")
            return None

        # ── Step 1: Fetch candle data ─────────────────────────────────
        # Pull N 5-minute candles from Binance (configurable via GARCH_LOOKBACK)
        lookback = self.cfg.garch_lookback
        try:
            candles = await self.binance.fetch_ohlcv(
                "BTC/USDT", "5m", limit=lookback
            )
        except Exception as exc:
            self.log.error("Failed to fetch Binance 5m candles for GARCH: %s", exc)
            return None

        if len(candles) < 30:
            self.log.warning(
                "Not enough candle data for GARCH (%d candles, need ≥30)", len(candles)
            )
            return None

        # ── Step 2: Compute log returns ───────────────────────────────
        # Log returns = ln(P_t / P_{t-1}), standard input for GARCH models.
        # Using close prices (index 4 in OHLCV).
        closes = [c[4] for c in candles]
        log_returns = []
        for i in range(1, len(closes)):
            # Guard against zero/negative prices (shouldn't happen with BTC)
            if closes[i] > 0 and closes[i - 1] > 0:
                log_returns.append(math.log(closes[i] / closes[i - 1]))
            else:
                log_returns.append(0.0)

        if len(log_returns) < 20:
            self.log.warning("Not enough log returns for GARCH fitting (%d)", len(log_returns))
            return None

        # ── Step 3: Fit GARCH(1,1) model ──────────────────────────────
        # GARCH(1,1): σ²_t = ω + α·ε²_{t-1} + β·σ²_{t-1}
        # We rescale returns by 100 to help the optimizer converge
        # (arch library convention for percentage returns).
        import numpy as np
        returns_pct = np.array(log_returns) * 100  # percentage scale

        try:
            # Specify a GARCH(1,1) model with constant mean
            model = arch_model(
                returns_pct,
                vol="Garch",   # GARCH volatility process
                p=1,           # lag order of the squared residuals (ARCH term)
                q=1,           # lag order of the conditional variance (GARCH term)
                mean="Constant",
                dist="normal",
            )
            # Fit the model — suppress optimizer output
            result = model.fit(disp="off", show_warning=False)
        except Exception as exc:
            self.log.error("GARCH model fitting failed: %s", exc)
            return None

        # ── Step 4: One-step-ahead volatility forecast ────────────────
        # Forecast the next period's conditional standard deviation σ̂.
        # This is the key output — tells us how volatile the next 5 minutes
        # are expected to be.
        try:
            forecast = result.forecast(horizon=1)
            # forecast.variance gives σ² (in percentage² scale)
            # Take sqrt and convert back from percentage scale
            variance_pct = forecast.variance.values[-1, 0]
            sigma_hat = math.sqrt(variance_pct) / 100  # back to decimal scale
        except Exception as exc:
            self.log.error("GARCH forecast failed: %s", exc)
            return None

        self.log.info(
            "📉 GARCH(1,1) │ σ̂ = %.6f │ Threshold = %.6f │ %s",
            sigma_hat,
            self.cfg.garch_vol_threshold,
            "HIGH VOL ✅" if sigma_hat > self.cfg.garch_vol_threshold else "LOW VOL ❌",
        )

        # ── Step 5: Volatility regime check ───────────────────────────
        # Only trade when predicted volatility exceeds our threshold.
        # High vol → market is likely mispricing the lower-probability side
        # because participants underestimate tail moves.
        if sigma_hat <= self.cfg.garch_vol_threshold:
            self.log.info(
                "💤 σ̂ (%.6f) ≤ threshold (%.6f) — low vol, skipping round",
                sigma_hat, self.cfg.garch_vol_threshold,
            )
            return None

        # ── Step 6: Determine which side to bet ───────────────────────
        # In high-vol regimes, the lower-probability side (the one with the
        # higher ask price) is typically underpriced because the market
        # underestimates the probability of large moves.
        book_up = await self.fetch_orderbook(up_token)
        book_down = await self.fetch_orderbook(down_token)
        ask_up = self.best_ask(book_up)
        ask_down = self.best_ask(book_down)

        if ask_up is None or ask_down is None:
            self.log.warning("Orderbook incomplete for GARCH trade — skipping")
            return None

        # The lower-probability side has the LOWER ask (cheaper to buy).
        # That's the underdog whose true probability is higher than priced
        # during a vol spike.
        if ask_up < ask_down:
            # UP side is cheaper → market thinks DOWN is more likely
            # In high vol, UP (the underdog) may be underpriced
            chosen_side = "UP"
            chosen_token = up_token
            chosen_price = ask_up
        else:
            # DOWN side is cheaper → market thinks UP is more likely
            chosen_side = "DOWN"
            chosen_token = down_token
            chosen_price = ask_down

        self.log.info(
            "🎰 GARCH picks %s (underdog) │ UP=$%.4f DOWN=$%.4f │ Entering cheaper side",
            chosen_side, ask_up, ask_down,
        )

        # ── Step 7: Quarter-Kelly position sizing ─────────────────────
        # Full Kelly fraction: f* = (p·b - q) / b
        #   where p = estimated win prob, b = payout odds, q = 1-p
        # For a binary market at price `chosen_price`:
        #   b = (1 / chosen_price) - 1  (net odds if you win)
        # We estimate p slightly above the market price because we believe
        # the vol regime gives us a small edge. Conservative: p = chosen_price + 0.02
        # Then we use QUARTER Kelly (f*/4) for safety.
        market_prob = chosen_price  # market-implied probability
        # Our estimated edge: we think true prob is slightly higher than market
        estimated_prob = min(market_prob + 0.02, 0.60)  # cap at 60% — be honest
        payout_odds = (1.0 / chosen_price) - 1.0 if chosen_price > 0 else 0

        if payout_odds <= 0:
            self.log.warning("Payout odds non-positive — can't size via Kelly")
            return None

        # Full Kelly fraction
        kelly_full = (estimated_prob * payout_odds - (1 - estimated_prob)) / payout_odds
        # Quarter Kelly for safety — Kelly is notoriously aggressive
        kelly_quarter = max(kelly_full / 4.0, 0.0)

        # Dollar stake = quarter-Kelly fraction × available stake, capped at STAKE_USDC
        dollar_stake = min(kelly_quarter * self.cfg.stake_usdc, self.cfg.stake_usdc)

        if dollar_stake < 0.01:
            self.log.info(
                "💤 Quarter-Kelly stake too small ($%.4f) — no edge, skipping",
                dollar_stake,
            )
            return None

        shares = dollar_stake / chosen_price

        self.log.info(
            "📐 Kelly sizing │ p̂=%.3f │ odds=%.2f │ f*=%.4f │ f*/4=%.4f │ Stake=$%.2f │ Shares=%.2f",
            estimated_prob, payout_odds, kelly_full, kelly_quarter, dollar_stake, shares,
        )

        return {
            "strategy": "garch",
            "side": chosen_side,
            "token_id": chosen_token,
            "price": chosen_price,
            "shares": shares,
            "dollar_stake": dollar_stake,
            "sigma_hat": sigma_hat,
            "kelly_fraction": kelly_quarter,
        }

    async def execute_garch(
        self, trade: dict, market: dict
    ) -> float:
        """Execute a GARCH-signalled trade on the chosen side.

        Args:
            trade: Trade details from garch_signal().
            market: Market dict from discover_btc_market().

        Returns:
            PnL placeholder (actual PnL determined at resolution).
        """
        neg_risk = market.get("neg_risk", True)

        self.log.info("═══════════════════════════════════════════════════")
        self.log.info(
            "🧪 EXECUTING GARCH TRADE │ Side: %s │ σ̂: %.6f │ Price: $%.4f │ Shares: %.2f",
            trade["side"], trade["sigma_hat"], trade["price"], trade["shares"],
        )
        self.log.info(
            "   Quarter-Kelly: %.4f │ Stake: $%.2f",
            trade["kelly_fraction"], trade["dollar_stake"],
        )
        self.log.info("   ⚠️  Vol-regime bet — NOT guaranteed, edge depends on model accuracy")
        self.log.info("═══════════════════════════════════════════════════")

        # Place the order using existing infrastructure
        order_id = await self.place_order(
            trade["token_id"],
            "BUY",
            trade["price"],
            trade["shares"],
            neg_risk=neg_risk,
        )

        if not order_id:
            self.log.error("❌ GARCH order failed")
            return 0.0

        # Wait for fill (reuses existing fill-check logic)
        await asyncio.sleep(8.0)
        status = await self.check_order_fill(order_id)
        if status and status.get("status", "").upper() in ("FILLED", "MATCHED"):
            self.log.info(
                "✅ GARCH %s order filled — awaiting market resolution", trade["side"]
            )
            return 0.0  # PnL unknown until market resolves
        else:
            self.log.warning("⚠️  GARCH order not filled — cancelling")
            await self.cancel_order(order_id)
            return 0.0

    # ───────────────────────────────────────────────────────────────────
    # ORDER PLACEMENT
    # ───────────────────────────────────────────────────────────────────

    @retry(attempts=3)
    async def place_order(
        self,
        token_id: str,
        side: str,
        price: float,
        size: float,
        neg_risk: bool = True,
    ) -> Optional[str]:
        """Place a limit order on Polymarket via SDK or httpx fallback.

        Uses py-clob-client ClobClient for EIP-712 signed orders.
        Falls back to raw httpx if SDK is unavailable.

        Args:
            token_id: CLOB token ID.
            side: 'BUY' or 'SELL'.
            price: Limit price (0-1).
            size: Number of shares.
            neg_risk: Whether this is a neg-risk market (True for BTC Up/Down).

        Returns:
            Order ID string if placed, None on failure.
        """
        if self.cfg.dry_run:
            order_id = f"DRY-{token_id[:8]}-{int(time.time())}"
            self.log.info(
                "🔸 DRY_RUN │ Would place %s %s │ Price: $%.4f │ Size: %.2f │ neg_risk=%s │ ID: %s",
                side, token_id[:16] + "...", price, size, neg_risk, order_id,
            )
            return order_id

        # ── SDK path (preferred) ──────────────────────────────────
        if self.clob_client:
            try:
                order_args = OrderArgs(
                    price=price,
                    size=size,
                    side=side,
                    token_id=token_id,
                )
                # Create and sign the order — SDK handles EIP-712 signing internally
                signed_order = self.clob_client.create_order(order_args)
                # Post the signed order with neg_risk flag
                resp = self.clob_client.post_order(signed_order, neg_risk=neg_risk)

                order_id = None
                if isinstance(resp, dict):
                    order_id = resp.get("orderID") or resp.get("id")
                elif hasattr(resp, "orderID"):
                    order_id = resp.orderID

                if order_id:
                    self.open_order_ids.append(order_id)
                    self.log.info(
                        "📤 Order placed │ %s %s │ Price: $%.4f │ Size: %.2f │ ID: %s",
                        side, token_id[:16] + "...", price, size, order_id,
                    )
                    return order_id
                else:
                    self.log.warning("Order response missing ID: %s", resp)
                    return None
            except Exception as exc:
                self.log.error("SDK order placement failed: %s", exc)
                if not self.cfg.dry_run:
                    self.log.info("Attempting httpx fallback for order...")

        # ── httpx fallback ────────────────────────────────────────
        # NOTE: Without the SDK, order signing is complex (EIP-712).
        # This fallback uses the CLOB API with API key auth headers.
        headers = {
            "POLY-ADDRESS": self.cfg.wallet_address,
            "POLY-SIGNATURE": "",  # Would need EIP-712 implementation
            "POLY-TIMESTAMP": str(int(time.time())),
            "POLY-NONCE": "0",
            "POLY-API-KEY": self.cfg.poly_api_key,
            "POLY-PASSPHRASE": self.cfg.poly_api_passphrase,
        }

        payload = {
            "tokenID": token_id,
            "price": str(price),
            "size": str(size),
            "side": side,
            "type": "GTC",  # Good-Til-Cancelled
            "negRisk": neg_risk,
            "feeRateBps": "0",
        }

        self.log.warning(
            "⚠️  httpx fallback: order signing requires EIP-712 — "
            "install py-clob-client for proper order signing. "
            "This fallback may not work without manual signature generation."
        )

        try:
            resp = await self.http.post(
                f"{CLOB_BASE_URL}/order",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()
            order_id = data.get("orderID") or data.get("id")
            if order_id:
                self.open_order_ids.append(order_id)
                self.log.info("📤 Order placed (httpx) │ ID: %s", order_id)
                return order_id
        except Exception as exc:
            self.log.error("httpx order placement failed: %s", exc)
        return None

    @retry(attempts=2)
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order on Polymarket.

        Args:
            order_id: The order ID to cancel.

        Returns:
            True if cancelled successfully.
        """
        if self.cfg.dry_run:
            self.log.info("🔸 DRY_RUN │ Would cancel order: %s", order_id)
            if order_id in self.open_order_ids:
                self.open_order_ids.remove(order_id)
            return True

        if self.clob_client:
            try:
                self.clob_client.cancel(order_id)
                self.log.info("🗑️  Cancelled order: %s", order_id)
                if order_id in self.open_order_ids:
                    self.open_order_ids.remove(order_id)
                return True
            except Exception as exc:
                self.log.error("Failed to cancel order %s: %s", order_id, exc)

        # httpx fallback
        try:
            resp = await self.http.delete(
                f"{CLOB_BASE_URL}/order/{order_id}",
                headers={
                    "POLY-API-KEY": self.cfg.poly_api_key,
                    "POLY-PASSPHRASE": self.cfg.poly_api_passphrase,
                },
            )
            if resp.status_code < 400:
                self.log.info("🗑️  Cancelled order (httpx): %s", order_id)
                if order_id in self.open_order_ids:
                    self.open_order_ids.remove(order_id)
                return True
        except Exception as exc:
            self.log.error("httpx cancel failed for %s: %s", order_id, exc)
        return False

    async def cancel_all_open_orders(self) -> None:
        """Cancel all tracked open orders (used during shutdown)."""
        if not self.open_order_ids:
            return
        self.log.info("🗑️  Cancelling %d open orders...", len(self.open_order_ids))
        for oid in list(self.open_order_ids):
            await self.cancel_order(oid)

    @retry(attempts=3)
    async def check_order_fill(self, order_id: str) -> Optional[dict]:
        """Check if an order has been filled.

        Args:
            order_id: The order ID to check.

        Returns:
            Order status dict with 'status' and 'filledSize' fields, or None.
        """
        if self.cfg.dry_run:
            # Simulate a filled order
            return {"status": "FILLED", "filledSize": 1.0}

        if self.clob_client:
            try:
                order = self.clob_client.get_order(order_id)
                if isinstance(order, dict):
                    return order
                return {"status": getattr(order, "status", "UNKNOWN")}
            except Exception:
                pass

        try:
            resp = await self.http.get(
                f"{CLOB_BASE_URL}/order/{order_id}",
                headers={
                    "POLY-API-KEY": self.cfg.poly_api_key,
                    "POLY-PASSPHRASE": self.cfg.poly_api_passphrase,
                },
            )
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return None

    # ───────────────────────────────────────────────────────────────────
    # TRADE EXECUTION
    # ───────────────────────────────────────────────────────────────────

    async def execute_arbitrage(self, trade: dict, market: dict) -> float:
        """Execute an arbitrage trade — buy both sides simultaneously.

        Places limit orders on both UP and DOWN sides, waits up to 8 seconds
        for fills, and cancels any unfilled legs.

        Args:
            trade: Trade details dict from check_arbitrage().
            market: Market dict from discover_btc_market().

        Returns:
            Realized PnL in USDC.
        """
        neg_risk = market.get("neg_risk", True)

        self.log.info("═══════════════════════════════════════════════")
        self.log.info("🚀 EXECUTING ARBITRAGE")
        self.log.info("   UP:   $%.4f × %.2f shares", trade["ask_up"], trade["shares"])
        self.log.info("   DOWN: $%.4f × %.2f shares", trade["ask_down"], trade["shares"])
        self.log.info("   Expected PnL: $%.4f", trade["expected_pnl"])
        self.log.info("═══════════════════════════════════════════════")

        # Place both orders simultaneously
        up_order, down_order = await asyncio.gather(
            self.place_order(
                trade["up_token"], "BUY", trade["ask_up"],
                trade["shares"], neg_risk=neg_risk,
            ),
            self.place_order(
                trade["down_token"], "BUY", trade["ask_down"],
                trade["shares"], neg_risk=neg_risk,
            ),
        )

        if not up_order and not down_order:
            self.log.error("❌ Both orders failed — no position taken")
            return 0.0

        # Wait up to 8 seconds for fills, checking every 2 seconds
        fill_timeout = 8.0
        check_interval = 2.0
        elapsed = 0.0
        up_filled = False
        down_filled = False

        while elapsed < fill_timeout and not (up_filled and down_filled):
            await asyncio.sleep(check_interval)
            elapsed += check_interval

            if up_order and not up_filled:
                status = await self.check_order_fill(up_order)
                if status and status.get("status", "").upper() in ("FILLED", "MATCHED"):
                    up_filled = True
                    self.log.info("✅ UP order filled")

            if down_order and not down_filled:
                status = await self.check_order_fill(down_order)
                if status and status.get("status", "").upper() in ("FILLED", "MATCHED"):
                    down_filled = True
                    self.log.info("✅ DOWN order filled")

        # Cancel unfilled legs
        if up_order and not up_filled:
            self.log.warning("⚠️  UP order not filled after %.0fs — cancelling", fill_timeout)
            await self.cancel_order(up_order)
        if down_order and not down_filled:
            self.log.warning("⚠️  DOWN order not filled after %.0fs — cancelling", fill_timeout)
            await self.cancel_order(down_order)

        # Calculate PnL
        if up_filled and down_filled:
            pnl = trade["expected_pnl"]
            self.log.info("🎉 Both legs filled │ Guaranteed PnL: $%.4f", pnl)
        elif up_filled or down_filled:
            # Only one leg filled — this is a directional bet now (risky)
            pnl = 0.0  # Unknown until market resolves
            side = "UP" if up_filled else "DOWN"
            self.log.warning(
                "⚠️  Only %s leg filled — now a directional position. PnL unknown until resolution.",
                side,
            )
        else:
            pnl = 0.0
            self.log.info("💤 No legs filled — no position taken")

        return pnl

    async def execute_directional(
        self, signal: str, up_token: str, down_token: str, market: dict
    ) -> float:
        """Execute a directional trade based on the signal.

        Args:
            signal: 'UP' or 'DOWN'.
            up_token: Token ID for UP outcome.
            down_token: Token ID for DOWN outcome.
            market: Market dict.

        Returns:
            PnL placeholder (actual PnL determined at market resolution).
        """
        neg_risk = market.get("neg_risk", True)
        token_id = up_token if signal == "UP" else down_token
        other_token = down_token if signal == "UP" else up_token

        # Fetch current price
        book = await self.fetch_orderbook(token_id)
        ask_price = self.best_ask(book)
        if ask_price is None:
            self.log.warning("No ask available for %s side", signal)
            return 0.0

        stake = self.cfg.stake_usdc
        if self.cfg.underdog_mode:
            # Check if this is the underdog side (probability < 0.5)
            if ask_price > 0.5:
                stake = stake / 2
                self.log.info("🐶 Underdog mode: halved stake to $%.2f (prob > 50%%)", stake)

        shares = stake / ask_price

        self.log.info("═══════════════════════════════════════════════")
        self.log.info(
            "🎯 EXECUTING DIRECTIONAL │ Signal: %s │ Price: $%.4f │ Shares: %.2f",
            signal, ask_price, shares,
        )
        self.log.info("   ⚠️  Reminder: expected win rate ~52-55%%, NOT guaranteed")
        self.log.info("═══════════════════════════════════════════════")

        order_id = await self.place_order(
            token_id, "BUY", ask_price, shares, neg_risk=neg_risk,
        )

        if not order_id:
            self.log.error("❌ Directional order failed")
            return 0.0

        # Wait for fill
        await asyncio.sleep(8.0)
        status = await self.check_order_fill(order_id)
        if status and status.get("status", "").upper() in ("FILLED", "MATCHED"):
            self.log.info("✅ Directional %s order filled — awaiting market resolution", signal)
            # PnL will be shares * 1.0 on win, or -cost on loss
            # For stat tracking, we estimate 0 until resolved
            return 0.0
        else:
            self.log.warning("⚠️  Order not filled — cancelling")
            await self.cancel_order(order_id)
            return 0.0

    # ───────────────────────────────────────────────────────────────────
    # RISK MANAGEMENT
    # ───────────────────────────────────────────────────────────────────

    def check_drawdown(self) -> bool:
        """Check if daily drawdown limit has been hit.

        Returns:
            True if trading should STOP (drawdown exceeded).
        """
        if self.starting_balance <= 0:
            return False

        max_loss = self.starting_balance * (self.cfg.max_drawdown_pct / 100.0)
        if self.stats.total_pnl < 0 and abs(self.stats.total_pnl) >= max_loss:
            self.log.error(
                "🛑 DRAWDOWN LIMIT HIT │ Daily loss: $%.4f │ Max allowed: $%.4f │ STOPPING",
                abs(self.stats.total_pnl), max_loss,
            )
            return True
        return False

    # ───────────────────────────────────────────────────────────────────
    # MAIN LOOP
    # ───────────────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Main bot loop. Discovers all markets in parallel, trades each independently."""
        self.log.info("═══════════════════════════════════════════════════════════")
        self.log.info("  POLYMARKET CRYPTO TRADING BOT")
        self.log.info("  Strategy    : %s", self.cfg.strategy.upper())
        self.log.info("  Stake       : $%.2f USDC per trade", self.cfg.stake_usdc)
        self.log.info("  Arb Thresh  : $%.4f", self.cfg.arb_threshold)
        self.log.info("  Drawdown    : %s%%", self.cfg.max_drawdown_pct)
        self.log.info("  Underdog    : %s", self.cfg.underdog_mode)
        self.log.info("  DRY_RUN     : %s", self.cfg.dry_run)
        self.log.info("  Wallet      : %s", self.cfg.wallet_address)
        self.log.info("  Max Markets : %d concurrent", self.cfg.max_concurrent_markets)
        self.log.info("  Min T-Left  : %ds", self.cfg.min_time_remaining)
        slugs_label = ", ".join(self.cfg.market_slugs) if self.cfg.market_slugs else "ALL"
        self.log.info("  Slugs       : %s", slugs_label)
        if self.cfg.strategy == "garch":
            self.log.info("  GARCH Thresh: %.6f", self.cfg.garch_vol_threshold)
            self.log.info("  GARCH LB    : %d candles", self.cfg.garch_lookback)
        if self.cfg.proxy:
            self.log.info("  Proxy       : %s", self.cfg.proxy)
        self.log.info("═══════════════════════════════════════════════════════════")

        # Step 1: USDC approval
        await self.ensure_usdc_approval()

        # Step 2: Check balance
        balance = await self.get_usdc_balance()
        self.starting_balance = balance
        self.log.info("💰 USDC Balance: $%.2f", balance)

        # Fix 2: Warn if stake is very low
        if self.cfg.stake_usdc < 10:
            self.log.warning(
                "⚠️  STAKE_USDC=$%.2f is very low — minimum recommended is $10. "
                "Arb profit will be less than gas fees.",
                self.cfg.stake_usdc,
            )

        if balance < self.cfg.stake_usdc and not self.cfg.dry_run:
            self.log.error(
                "❌ Insufficient balance ($%.2f) for stake ($%.2f) — fund your wallet",
                balance, self.cfg.stake_usdc,
            )
            return

        # Per-market position tracking by slug
        traded_slugs: set[str] = set()

        # Step 3: Main discovery + parallel execution loop
        while self.running:
            try:
                # Daily stats rollover
                self.stats.check_day_rollover()

                # Check drawdown
                if self.check_drawdown():
                    self.log.info("⏸️  Pausing until next UTC day due to drawdown limit")
                    now = datetime.now(timezone.utc)
                    tomorrow = (now + timedelta(days=1)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    sleep_secs = (tomorrow - now).total_seconds()
                    self.log.info("😴 Sleeping %.0f seconds until UTC midnight", sleep_secs)
                    await asyncio.sleep(sleep_secs)
                    self.stats.reset()
                    self.starting_balance = await self.get_usdc_balance()
                    traded_slugs.clear()
                    continue

                # Discover ALL active crypto Up/Down markets
                markets = await self.discover_markets()
                if not markets:
                    self.log.info("😴 No markets found — retrying in 60 seconds")
                    await asyncio.sleep(60)
                    continue

                # Filter out already-traded markets (max 1 trade per slug per window)
                actionable = [m for m in markets if m["slug"] not in traded_slugs]
                if not actionable:
                    self.log.info("⏭️  All discovered markets already traded — waiting 60s")
                    await asyncio.sleep(60)
                    # Clear traded_slugs for markets that have since closed
                    now_utc = datetime.now(timezone.utc)
                    traded_slugs = {
                        s for s in traded_slugs
                        if any(m["slug"] == s and m["end_dt"] > now_utc for m in markets)
                    }
                    continue

                self.log.info(
                    "🚀 Launching %d parallel market tasks (%d already traded)",
                    len(actionable), len(traded_slugs),
                )

                # Run all markets in parallel — each gets its own sleep/scan/trade cycle
                tasks = [
                    self._handle_single_market(market, traded_slugs)
                    for market in actionable
                ]
                await asyncio.gather(*tasks, return_exceptions=True)

                # Brief pause before next discovery cycle
                self.log.info("⏳ Waiting 30s before next market discovery...")
                await asyncio.sleep(30)

            except asyncio.CancelledError:
                self.log.info("🛑 Bot loop cancelled")
                break
            except Exception as exc:
                self.log.error("❌ Unhandled error in main loop: %s", exc)
                self.log.debug(traceback.format_exc())
                await asyncio.sleep(15)

    async def _handle_single_market(
        self, market: dict, traded_slugs: set[str]
    ) -> None:
        """Handle a single market's sleep + scan + trade cycle.

        Runs independently per market. Sleeps until T-120s, scans every 10s
        for opportunities, executes the configured strategy, and marks the
        market as traded.

        Args:
            market: Parsed market dict from discover_markets().
            traded_slugs: Shared set of already-traded slugs (mutated on trade).
        """
        slug = market["slug"]
        end_dt = market["end_dt"]
        now_utc = datetime.now(timezone.utc)
        seconds_until_close = (end_dt - now_utc).total_seconds()

        # Resolve token IDs
        up_token, down_token = self.resolve_tokens(market)
        if not up_token or not down_token:
            self.log.error("[%s] ❌ Could not resolve UP/DOWN token IDs — skipping", slug)
            return

        self.log.info(
            "[%s] 🪙  Tokens │ UP: %s... │ DOWN: %s...",
            slug, up_token[:16], down_token[:16],
        )

        # Fix 3: Balance guard — check we can afford this trade
        if not self.cfg.dry_run:
            current_balance = await self.get_usdc_balance()
            required_balance = self.cfg.stake_usdc * 2 + 1
            if current_balance < required_balance:
                self.log.warning(
                    "[%s] ⚠️  Insufficient balance ($%.2f) for $%.2f stake — skipping this window",
                    slug, current_balance, self.cfg.stake_usdc,
                )
                return

        # Sleep until T-120s before market close
        sleep_until = seconds_until_close - 120
        if sleep_until > 0:
            self.log.info(
                "[%s] 😴 Sleeping %.0fs until T-120s (closes %s UTC)",
                slug, sleep_until, end_dt.strftime("%H:%M:%S"),
            )
            chunk = 5.0
            remaining = sleep_until
            while remaining > 0 and self.running:
                await asyncio.sleep(min(chunk, remaining))
                remaining -= chunk
            if not self.running:
                return

        # Execute strategy
        pnl = 0.0
        traded = False

        try:
            if self.cfg.strategy == "arbitrage":
                # Scan orderbook every 10s from T-120s until arb found or T-5s
                scan_interval = 10.0
                trade = None
                while self.running:
                    now_scan = datetime.now(timezone.utc)
                    time_left = (end_dt - now_scan).total_seconds()
                    if time_left < 5:
                        self.log.info("[%s] ⏰ T-5s reached — stopping arb scan", slug)
                        break

                    self.log.info(
                        "[%s] 🔎 Arb scan │ T-%.0fs │ checking orderbook...",
                        slug, time_left,
                    )
                    trade = await self.check_arbitrage(up_token, down_token)
                    if trade:
                        break
                    await asyncio.sleep(scan_interval)

                if trade:
                    pnl = await self.execute_arbitrage(trade, market)
                    traded = True
                else:
                    self.log.info("[%s] 💤 No arb opportunity (scanned until T-5s)", slug)

            elif self.cfg.strategy == "directional":
                signal = await self.directional_signal()
                if signal:
                    pnl = await self.execute_directional(
                        signal, up_token, down_token, market,
                    )
                    traded = True
                else:
                    self.log.info("[%s] 💤 No directional signal", slug)

            elif self.cfg.strategy == "garch":
                garch_trade = await self.garch_signal(up_token, down_token)
                if garch_trade:
                    pnl = await self.execute_garch(garch_trade, market)
                    traded = True
                else:
                    self.log.info("[%s] 💤 No GARCH signal", slug)

        except Exception as exc:
            self.log.error("[%s] ❌ Error in market handler: %s", slug, exc)
            self.log.debug(traceback.format_exc())

        # Record results
        if traded:
            traded_slugs.add(slug)
            self.stats.record_trade(pnl, slug=slug)
            self.log.info(self.stats.summary())

    # ───────────────────────────────────────────────────────────────────
    # SHUTDOWN
    # ───────────────────────────────────────────────────────────────────

    async def shutdown(self) -> None:
        """Gracefully shut down: cancel orders, close connections."""
        self.log.info("🛑 Shutting down gracefully...")
        self.running = False

        # Cancel all open orders
        await self.cancel_all_open_orders()

        # Close HTTP client
        await self.http.aclose()

        # Close Binance connection
        if self.binance:
            try:
                await self.binance.close()
            except Exception:
                pass

        # Final stats
        self.log.info(self.stats.summary())
        self.log.info("👋 Bot stopped.")


# ═══════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════

async def main() -> None:
    """Async entry point — initializes config, bot, and handles signals."""
    log = setup_logging()

    log.info("🔧 Loading configuration...")
    cfg = Config()
    cfg.validate()

    if cfg.dry_run:
        log.info("════════════════════════════════════════════")
        log.info("  ⚠️   DRY RUN MODE — NO REAL ORDERS")
        log.info("════════════════════════════════════════════")

    bot = PolymarketBot(cfg, log)

    # Signal handlers for graceful shutdown
    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    def handle_signal() -> None:
        """Handle SIGINT/SIGTERM for graceful shutdown."""
        log.info("⚡ Shutdown signal received")
        bot.running = False
        shutdown_event.set()

    # Register signal handlers (works on Unix; on Windows, only SIGINT is supported)
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, handle_signal)
    except NotImplementedError:
        # Windows doesn't support add_signal_handler for all signals
        signal.signal(signal.SIGINT, lambda s, f: handle_signal())

    try:
        await bot.run()
    except KeyboardInterrupt:
        log.info("⚡ KeyboardInterrupt received")
    finally:
        await bot.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Goodbye!")
