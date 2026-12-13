"""HA adapter contract using real voluptuous schemas and synthetic HTTP replies."""

import asyncio
import base64
import hashlib
import hmac
import importlib.util
import secrets
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

DEVICE = "TEST"
KEY = base64.b64encode(secrets.token_bytes(32)).decode()
MAIN = "101:EMSR:ph:000"


def panel_request(screen=MAIN, key=0, view="-", *, secret=KEY, offset=0, locale="cp1"):
    data = f"{locale}:{int(time.time()) + offset}:{secrets.token_hex(8)}:{key}:{screen}:{view}"
    return (
        data
        + ":"
        + hmac.new(secret.encode(), data.encode(), hashlib.sha256).hexdigest()
    )


def status(screen, flags, indicator, age=0.5, source="cloud"):
    fields = [
        "0",
        "12:00",
        "C",
        screen,
        "420",
        "42",
        "0",
        "0",
        "4",
        "0",
        "0",
        "0",
        "0",
        "000",
        flags,
        indicator,
    ]
    return {
        "now": 100,
        "devices": [
            {
                "device_id": DEVICE,
                "bm_stat_received": 100 - age,
                "last_response_source": source,
                "bm_stat": "FW;TEST;1;" + "X".join(fields),
            }
        ],
    }


class HAError(Exception):
    pass


def load_adapter():
    """Import the actual integration once, with only HA dependencies stubbed."""

    def mod(**values):
        result = ModuleType("stub")
        result.__dict__.update(values)
        return result

    stubs = {
        "homeassistant.core": mod(SupportsResponse=SimpleNamespace(ONLY="only")),
        "homeassistant.exceptions": mod(HomeAssistantError=HAError),
        "homeassistant.helpers": mod(config_validation=SimpleNamespace(string=str)),
        "homeassistant.helpers.aiohttp_client": mod(
            async_get_clientsession=lambda hass: hass.session
        ),
    }

    source = (
        Path(__file__).parents[1] / "custom_components/braumeister_menu/__init__.py"
    )
    spec = importlib.util.spec_from_file_location("test_panel_ha", source)
    module = importlib.util.module_from_spec(spec)
    stubs[spec.name] = module
    with patch.dict("sys.modules", stubs):
        spec.loader.exec_module(module)
        softkeys = importlib.import_module(".crowpanel", module.__name__)
    # Skip only the polling interval. The tests still await every Bridge response.
    module.asyncio = SimpleNamespace(
        get_running_loop=asyncio.get_running_loop, Lock=asyncio.Lock, sleep=AsyncMock()
    )
    return module, softkeys


companion, panel = load_adapter()


async def adapter(snapshot, admin=True, panel_secret=None):
    calls, handlers = [], {}
    events = []
    queued_action = [None]

    class Response:
        status = 200

        def __init__(self, result):
            self.result = result

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def json(self):
            return self.result

    class Session:
        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            if method == "POST":
                queued_action[0] = kwargs["json"]["action"]
                return Response({"result": "queued"})
            if url.endswith("status"):
                return Response(snapshot)
            return Response(
                {"device_id": DEVICE, "action": queued_action[0], "result": "confirmed"}
            )

    hass = SimpleNamespace(
        session=Session(),
        bus=SimpleNamespace(async_fire=lambda *args: events.append(args)),
        auth=SimpleNamespace(
            async_get_user=AsyncMock(return_value=SimpleNamespace(is_admin=admin))
        ),
        services=SimpleNamespace(
            async_register=lambda domain, name, fn, **kw: handlers.update(
                {name: (fn, kw["schema"])}
            )
        ),
    )
    cfg = {"device_id": DEVICE}
    if panel_secret is not None:
        cfg["crowpanel_key"] = panel_secret
    await companion.async_setup(
        hass, companion.CONFIG_SCHEMA({"braumeister_menu": cfg})
    )

    async def call(service, action=None):
        fn, schema = handlers[service]
        is_panel = service == "crowpanel_key"
        data = {} if action is None else {("packet" if is_panel else "action"): action}
        return await fn(
            SimpleNamespace(
                service=service,
                data=schema(data),
                context=SimpleNamespace(user_id=None if is_panel else "user"),
            )
        )

    handlers["_events"] = events
    return call, calls, handlers, HAError
