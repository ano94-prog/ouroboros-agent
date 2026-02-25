"""
connection_manager.py — Resilient Connection Manager for Trading Bots
=====================================================================
DROP-IN module that wraps any broker/exchange connection with:
  - Exponential backoff reconnect (internal to the bot)
  - Distinction between recoverable vs fatal errors
  - Health heartbeat logging (prevents false-positive watchdog triggers)
  - Circuit breaker pattern (stop hammering a dead API)
  - Thread-safe session management

USAGE:
    from connection_manager import ConnectionManager, ErrorClassifier

    mgr = ConnectionManager(
        name="kucoin_spot",
        connect_fn=my_connect_function,
        health_check_fn=my_health_check,
        log_path="/var/log/watchdog_spot.log",
    )
    mgr.run_with_resilience(my_bot_main_loop)
"""

import time
import logging
import signal
import sys
import threading
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, Optional
from logging.handlers import TimedRotatingFileHandler


# ─── Error Classification ───────────────────────────────────────────

class ErrorSeverity(Enum):
    TRANSIENT = "transient"       # Network blip, timeout, 429 — retry
    DEGRADED = "degraded"         # Partial failure — retry with backoff
    FATAL = "fatal"               # Auth failure, code bug — stop & alert


class ErrorClassifier:
    """
    Classifies exceptions into recoverable vs fatal.
    Customize per broker/exchange.
    """

    # Default classification rules — extend per bot
    TRANSIENT_PATTERNS = [
        "timeout", "timed out", "connection reset", "connection refused",
        "temporary failure", "429", "too many requests", "rate limit",
        "service unavailable", "503", "502", "504", "gateway",
        "network is unreachable", "name resolution", "ssl", "eof occurred",
        "broken pipe", "connection aborted", "read timed out",
    ]

    FATAL_PATTERNS = [
        "invalid api key", "authentication failed", "invalid signature",
        "permission denied", "account suspended", "ip banned",
        "invalid parameter", "syntax error", "module not found",
        "import error", "attribute error", "type error", "key error",
    ]

    @classmethod
    def classify(cls, error: Exception) -> ErrorSeverity:
        msg = str(error).lower()
        err_type = type(error).__name__.lower()

        # Check fatal first (more specific)
        for pattern in cls.FATAL_PATTERNS:
            if pattern in msg or pattern in err_type:
                return ErrorSeverity.FATAL

        # Check transient
        for pattern in cls.TRANSIENT_PATTERNS:
            if pattern in msg or pattern in err_type:
                return ErrorSeverity.TRANSIENT

        # Unknown errors default to degraded (retry with longer backoff)
        return ErrorSeverity.DEGRADED


# ─── Circuit Breaker ────────────────────────────────────────────────

class CircuitBreaker:
    """
    Prevents hammering a dead API.
    States: CLOSED (normal) → OPEN (broken) → HALF_OPEN (testing)
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout: float = 300):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout  # seconds before trying again
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = "CLOSED"
        self._lock = threading.Lock()

    def record_success(self):
        with self._lock:
            self.failure_count = 0
            self.state = "CLOSED"

    def record_failure(self):
        with self._lock:
            self.failure_count += 1
            self.last_failure_time = time.time()
            if self.failure_count >= self.failure_threshold:
                self.state = "OPEN"

    def can_proceed(self) -> bool:
        with self._lock:
            if self.state == "CLOSED":
                return True
            if self.state == "OPEN":
                elapsed = time.time() - self.last_failure_time
                if elapsed >= self.recovery_timeout:
                    self.state = "HALF_OPEN"
                    return True
                return False
            # HALF_OPEN — allow one attempt
            return True

    @property
    def is_open(self) -> bool:
        return self.state == "OPEN"


# ─── Heartbeat Logger ──────────────────────────────────────────────

class HeartbeatLogger:
    """
    Writes periodic heartbeat entries to the bot's log file.
    This prevents the watchdog from thinking the bot is dead
    during quiet market periods with no trades.
    """

    def __init__(self, logger: logging.Logger, interval: int = 60):
        self.logger = logger
        self.interval = interval  # seconds between heartbeats
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self):
        while not self._stop_event.is_set():
            self.logger.info(
                f"HEARTBEAT | alive | "
                f"ts={datetime.now(timezone.utc).isoformat()}"
            )
            self._stop_event.wait(self.interval)


# ─── Connection Manager ────────────────────────────────────────────

class ConnectionManager:
    """
    Wraps a bot's main loop with resilient connection handling.

    Parameters:
        name:             Bot identifier (for logging)
        connect_fn:       Callable that establishes the connection.
                          Should raise on failure.
        health_check_fn:  Callable that returns True if connection is healthy.
                          Called periodically and before each main loop iteration.
        disconnect_fn:    Optional cleanup callable (e.g., mt5.shutdown())
        log_path:         Path to bot-specific log file
        max_retries:      Max consecutive reconnect attempts before giving up
        base_delay:       Initial backoff delay in seconds
        max_delay:        Maximum backoff delay in seconds
        heartbeat_interval: Seconds between heartbeat log entries
    """

    def __init__(
        self,
        name: str,
        connect_fn: Callable,
        health_check_fn: Callable[[], bool],
        disconnect_fn: Optional[Callable] = None,
        log_path: str = "/var/log/bot_connection.log",
        max_retries: int = 20,
        base_delay: float = 5.0,
        max_delay: float = 600.0,
        heartbeat_interval: int = 60,
    ):
        self.name = name
        self.connect_fn = connect_fn
        self.health_check_fn = health_check_fn
        self.disconnect_fn = disconnect_fn or (lambda: None)
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay

        # Set up logging
        self.logger = self._setup_logger(log_path)

        # Components
        self.circuit_breaker = CircuitBreaker(failure_threshold=5, recovery_timeout=300)
        self.heartbeat = HeartbeatLogger(self.logger, interval=heartbeat_interval)
        self.classifier = ErrorClassifier()

        # State
        self._connected = False
        self._shutdown_requested = False
        self._consecutive_failures = 0

        # Graceful shutdown
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

    def _setup_logger(self, log_path: str) -> logging.Logger:
        logger = logging.getLogger(f"cm_{self.name}")
        logger.setLevel(logging.INFO)
        # Avoid duplicate handlers on re-init
        if not logger.handlers:
            handler = TimedRotatingFileHandler(
                log_path, when="D", interval=1, backupCount=7
            )
            formatter = logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)

            # Also log to stdout for systemd journal capture
            console = logging.StreamHandler(sys.stdout)
            console.setFormatter(formatter)
            logger.addHandler(console)
        return logger

    def _handle_signal(self, signum, frame):
        self.logger.info(f"[{self.name}] Received signal {signum}, shutting down gracefully")
        self._shutdown_requested = True

    def connect(self) -> bool:
        """Attempt connection with proper cleanup of previous session."""
        try:
            # CRITICAL: Always clean up before reconnecting
            # This prevents the MT5 leaked-connection problem
            try:
                self.disconnect_fn()
            except Exception:
                pass  # Ignore cleanup errors

            self.logger.info(f"[{self.name}] Connecting...")
            self.connect_fn()
            self._connected = True
            self._consecutive_failures = 0
            self.circuit_breaker.record_success()
            self.logger.info(f"[{self.name}] Connected successfully")
            return True

        except Exception as e:
            severity = self.classifier.classify(e)
            self._connected = False
            self.circuit_breaker.record_failure()
            self.logger.error(
                f"[{self.name}] Connection failed | "
                f"severity={severity.value} | error={e}"
            )
            if severity == ErrorSeverity.FATAL:
                self.logger.critical(
                    f"[{self.name}] FATAL error — will not retry. "
                    f"Manual intervention required: {e}"
                )
                raise  # Let it propagate — watchdog should NOT restart this
            return False

    def reconnect_with_backoff(self) -> bool:
        """
        Exponential backoff reconnection.
        This is the KEY fix: the bot handles reconnection internally
        instead of dying and relying on the watchdog.
        """
        for attempt in range(1, self.max_retries + 1):
            if self._shutdown_requested:
                return False

            # Check circuit breaker
            if not self.circuit_breaker.can_proceed():
                wait = self.circuit_breaker.recovery_timeout
                self.logger.warning(
                    f"[{self.name}] Circuit breaker OPEN — "
                    f"waiting {wait}s before next attempt"
                )
                time.sleep(wait)
                continue

            # Calculate delay with exponential backoff + jitter
            delay = min(self.base_delay * (2 ** (attempt - 1)), self.max_delay)
            # Add jitter (±25%) to prevent thundering herd
            import random
            jitter = delay * 0.25 * (2 * random.random() - 1)
            delay = max(1, delay + jitter)

            self.logger.info(
                f"[{self.name}] Reconnect attempt {attempt}/{self.max_retries} "
                f"in {delay:.1f}s"
            )
            time.sleep(delay)

            if self.connect():
                self.logger.info(
                    f"[{self.name}] Reconnected on attempt {attempt}"
                )
                return True

        self.logger.critical(
            f"[{self.name}] Failed to reconnect after {self.max_retries} attempts. "
            f"Exiting with code 2 (tells watchdog: extended cooldown needed)."
        )
        return False

    def run_with_resilience(self, main_loop_fn: Callable):
        """
        Wraps the bot's main loop with connection resilience.

        main_loop_fn should be a callable that:
          - Runs one iteration of the bot's logic
          - Raises exceptions on failure
          - Returns normally on success

        Example:
            def my_loop():
                data = fetch_prices()
                signals = analyze(data)
                if signals: execute_trade(signals)

            mgr.run_with_resilience(my_loop)
        """
        self.logger.info(f"[{self.name}] Starting resilient bot loop")
        self.heartbeat.start()

        try:
            # Initial connection
            if not self.connect():
                if not self.reconnect_with_backoff():
                    self.logger.critical(f"[{self.name}] Cannot establish initial connection")
                    sys.exit(2)  # Exit code 2 = extended cooldown

            # Main loop
            while not self._shutdown_requested:
                try:
                    # Health check before each iteration
                    if not self.health_check_fn():
                        self.logger.warning(f"[{self.name}] Health check failed")
                        self._connected = False
                        if not self.reconnect_with_backoff():
                            sys.exit(2)
                        continue

                    # Run one iteration of bot logic
                    main_loop_fn()
                    self._consecutive_failures = 0

                except KeyboardInterrupt:
                    break

                except Exception as e:
                    severity = self.classifier.classify(e)
                    self._consecutive_failures += 1

                    self.logger.error(
                        f"[{self.name}] Loop error #{self._consecutive_failures} | "
                        f"severity={severity.value} | {type(e).__name__}: {e}"
                    )

                    if severity == ErrorSeverity.FATAL:
                        self.logger.critical(
                            f"[{self.name}] Fatal error in main loop — exiting"
                        )
                        sys.exit(1)  # Exit code 1 = fatal, don't restart

                    if severity == ErrorSeverity.TRANSIENT:
                        # Brief pause, then retry — don't reconnect yet
                        time.sleep(min(5 * self._consecutive_failures, 60))
                        continue

                    if severity == ErrorSeverity.DEGRADED:
                        # Reconnect needed
                        if not self.reconnect_with_backoff():
                            sys.exit(2)

        finally:
            self.heartbeat.stop()
            try:
                self.disconnect_fn()
            except Exception:
                pass
            self.logger.info(f"[{self.name}] Shut down cleanly")


# ─── Exit Code Convention ──────────────────────────────────────────
#
# Exit Code  | Meaning                  | Watchdog Action
# -----------+--------------------------+----------------------------
#     0      | Clean shutdown            | Do NOT restart
#     1      | Fatal error (code bug)    | Do NOT restart, alert human
#     2      | Exhausted retries         | Restart after extended cooldown
#   137      | Killed by signal          | Restart normally
#
# Configure your watchdog to read these exit codes!
 
 

import asyncio

class AsyncConnectionManager(ConnectionManager):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    async def connect(self) -> bool:
        try:
            try:
                if asyncio.iscoroutinefunction(self.disconnect_fn):
                    await self.disconnect_fn()
                else:
                    self.disconnect_fn()
            except Exception:
                pass
            self.logger.info(f'[{self.name}] Connecting...')
            if asyncio.iscoroutinefunction(self.connect_fn):
                await self.connect_fn()
            else:
                self.connect_fn()
            self._connected = True
            self._consecutive_failures = 0
            self.circuit_breaker.record_success()
            self.logger.info(f'[{self.name}] Connected successfully')
            return True
        except Exception as e:
            severity = self.classifier.classify(e)
            self._connected = False
            self.circuit_breaker.record_failure()
            self.logger.error(f'[{self.name}] Connection failed | severity={severity.value} | error={e}')
            if severity == ErrorSeverity.FATAL:
                self.logger.critical(f'[{self.name}] FATAL error — will not retry. Manual intervention required: {e}')
                raise
            return False

    async def reconnect_with_backoff(self) -> bool:
        for attempt in range(1, self.max_retries + 1):
            if self._shutdown_requested:
                return False
            if not self.circuit_breaker.can_proceed():
                wait = self.circuit_breaker.recovery_timeout
                self.logger.warning(f'[{self.name}] Circuit breaker OPEN — waiting {wait}s before next attempt')
                await asyncio.sleep(wait)
                continue
            delay = min(self.base_delay * (2 ** (attempt - 1)), self.max_delay)
            import random
            jitter = delay * 0.25 * (2 * random.random() - 1)
            delay = max(1, delay + jitter)
            self.logger.info(f'[{self.name}] Reconnect attempt {attempt}/{self.max_retries} in {delay:.1f}s')
            await asyncio.sleep(delay)
            if await self.connect():
                self.logger.info(f'[{self.name}] Reconnected on attempt {attempt}')
                return True
        self.logger.critical(f'[{self.name}] Failed to reconnect after {self.max_retries} attempts. Exiting with code 2.')
        return False

    async def run_with_resilience(self, main_loop_fn):
        self.logger.info(f'[{self.name}] Starting resilient bot loop')
        self.heartbeat.start()
        try:
            if not await self.connect():
                if not await self.reconnect_with_backoff():
                    self.logger.critical(f'[{self.name}] Cannot establish initial connection')
                    sys.exit(2)
            while not self._shutdown_requested:
                try:
                    is_healthy = await self.health_check_fn() if asyncio.iscoroutinefunction(self.health_check_fn) else self.health_check_fn()
                    if not is_healthy:
                        self.logger.warning(f'[{self.name}] Health check failed')
                        self._connected = False
                        if not await self.reconnect_with_backoff():
                            sys.exit(2)
                        continue
                    if asyncio.iscoroutinefunction(main_loop_fn):
                        await main_loop_fn()
                    else:
                        main_loop_fn()
                    self._consecutive_failures = 0
                except KeyboardInterrupt:
                    break
                except Exception as e:
                    severity = self.classifier.classify(e)
                    self._consecutive_failures += 1
                    self.logger.error(f'[{self.name}] Loop error #{self._consecutive_failures} | severity={severity.value} | {type(e).__name__}: {e}')
                    if severity == ErrorSeverity.FATAL:
                        self.logger.critical(f'[{self.name}] Fatal error in main loop — exiting')
                        sys.exit(1)
                    if severity == ErrorSeverity.TRANSIENT:
                        await asyncio.sleep(min(5 * self._consecutive_failures, 60))
                        continue
                    if severity == ErrorSeverity.DEGRADED:
                        if not await self.reconnect_with_backoff():
                            sys.exit(2)
        finally:
            self.heartbeat.stop()
            try:
                if asyncio.iscoroutinefunction(self.disconnect_fn):
                    await self.disconnect_fn()
                else:
                    self.disconnect_fn()
            except Exception:
                pass
            self.logger.info(f'[{self.name}] Shut down cleanly')

