"""A logged-in Nubra environment, ready to use.

The Nubra SDK keeps its session (token, headers, instrument maps) in class-level
state, so a PROD client for market data and a UAT client for orders in one
process would share it. `Nubra.login` hides the workaround (ADR 0002): each
environment gets its own subclass of the SDK with its own copy of that state.
The SDK sets no timeout on its HTTP calls, and the run's one loop makes them,
so each module's calls get one here: a dead connection must not stop the run.
Everything else talks to a `Nubra` and never sees the SDK's classes."""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd
from nubra_python_sdk.marketdata.market_data import MarketData
from nubra_python_sdk.portfolio.portfolio_data import NubraPortfolio
from nubra_python_sdk.refdata.instruments import InstrumentData
from nubra_python_sdk.start_sdk import InitNubraSdk, NubraEnv
from nubra_python_sdk.trading.trading_data import NubraTrader

PAISE = 100.0
HTTP_TIMEOUT = 15.0  # seconds to connect, and between bytes of the answer


def seconds(timestamp: float) -> float:
    """A broker timestamp in s, ms, µs or ns, as unix seconds."""
    timestamp = float(timestamp)
    for above, divisor in ((1e17, 1e9), (1e14, 1e6), (1e11, 1e3)):
        if timestamp > above:
            return timestamp / divisor
    return timestamp


def isolated_sdk(name: str, token_store: str) -> type[InitNubraSdk]:
    """A subclass of the SDK with its own copy of every piece of its class-level state."""
    own_state = {"TOKEN_STORE": token_store, "BEARER_TOKEN": None}
    for attribute, value in vars(InitNubraSdk).items():
        if isinstance(value, dict):
            own_state[attribute] = copy.deepcopy(value) if attribute in ("HEADERS", "FLAG") else {}
        elif isinstance(value, pd.DataFrame):
            own_state[attribute] = pd.DataFrame()
    sdk = type(name, (InitNubraSdk,), own_state)
    sdk.STATE_KEYS = tuple(own_state)
    return sdk


def bound(module: type, sdk: type) -> type:
    """An SDK module class (MarketData, NubraTrader, ...) that sees [sdk]'s
    session. Call after login: the headers dict is shared, so the token follows."""
    session = {key: getattr(sdk, key) for key in sdk.STATE_KEYS}
    return type(f"{sdk.__name__}{module.__name__}", (module,), session)


def with_timeout[M](module: M) -> M:
    """[module] with [HTTP_TIMEOUT] on each of its HTTP calls."""
    session = module.client.session
    request = session.request
    session.request = lambda method, url, **kwargs: request(method, url, **{"timeout": HTTP_TIMEOUT, **kwargs})
    return module


ProdSdk = isolated_sdk("ProdSdk", "auth_prod.db")
UatSdk = isolated_sdk("UatSdk", "auth_uat.db")


@dataclass(frozen=True, slots=True)
class Nubra:
    """One environment's client and the SDK modules bound to its session."""
    client: InitNubraSdk
    market_data: MarketData
    trader: NubraTrader
    portfolio: NubraPortfolio

    @classmethod
    def login(cls, home: Path, environment: Literal["prod", "uat"]) -> Nubra:
        """Log in to PROD or UAT; [home] holds the .env and the token stores.
        The first login of the day asks for an OTP."""
        sdk, nubra_env = (ProdSdk, NubraEnv.PROD) if environment == "prod" else (UatSdk, NubraEnv.UAT)
        working_directory = os.getcwd()
        os.chdir(home)  # the SDK reads .env and keeps its token store in the working directory
        try:
            client = sdk(nubra_env, env_creds=True)
        finally:
            os.chdir(working_directory)
        return cls(client, *(with_timeout(bound(module, sdk)(client))
                             for module in (MarketData, NubraTrader, NubraPortfolio)))

    def instrument_master(self, refresh: bool = False) -> pd.DataFrame:
        """Nubra's list of tradable instruments; [refresh] fetches the day's list again."""
        if refresh:
            self.client._get_instruments()
        return InstrumentData(self.client).get_instruments_dataframe()
