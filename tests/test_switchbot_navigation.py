"""Exercise the registered HA services and bus listeners without a physical appliance."""

import asyncio
from collections import defaultdict
from enum import Enum
import importlib.util
from itertools import count
from pathlib import Path
import sys
import time
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bridge_stub import KEY, panel_request


AUTOMATION_ID = "1000000000001"
ENTITY = "automation.switchbot_universal_fernbedienung"
STEP = "sensor.aktueller_schritt"
NAVIGATION = [
    (158, "4006", "close_manual"),
    (158, "4007", "cancel_temperature"),
    (158, "2015", "cancel_recipe_selection"),
    (108, "4007", "temperature_down"),
    (108, "2015", "recipe_down"),
    (103, "4007", "temperature_up"),
    (103, "2015", "recipe_up"),
    (353, "101", "open_recipe_selection"),
    (353, "4006", "open_temperature_editor"),
    (353, "4007", "confirm_temperature"),
    (353, "2015", "select_recipe"),
]


class HAError(Exception):
    pass


class Origin(Enum):
    local = "LOCAL"
    remote = "REMOTE"


class Context:
    sequence = count()

    def __init__(self, parent_id=None, user_id=None):
        self.id = str(next(self.sequence))
        self.parent_id = parent_id
        self.user_id = user_id
        self.origin_event = None


def stub(name, **attrs):
    module = ModuleType(name)
    vars(module).update(attrs)
    return module


class Rig:
    """HA's callback/context contract, with a bridge that records each request."""

    def __init__(self, monkeypatch):
        self.clock = 100.0
        self.mode = "Braumeister"
        self.entity = ENTITY
        self.handlers = {}
        self.listeners = defaultdict(list)
        self.requests = []
        self.queued = None
        self.status_gate = None
        self.set_screen("101")

        def lookup(domain, platform, unique_id):
            assert (domain, platform) == ("automation", "automation")
            return self.entity if unique_id == AUTOMATION_ID else None

        core = stub("homeassistant.core", EventOrigin=Origin, callback=lambda fn: fn,
                    SupportsResponse=SimpleNamespace(ONLY="only"))
        registry = SimpleNamespace(async_get=lambda hass: SimpleNamespace(async_get_entity_id=lookup))
        helpers = stub("homeassistant.helpers", config_validation=SimpleNamespace(string=str),
                       entity_registry=registry)
        for name, mod in {
            "homeassistant.core": core,
            "homeassistant.exceptions": stub("homeassistant.exceptions", HomeAssistantError=HAError),
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.aiohttp_client": stub("aio_client", async_get_clientsession=lambda hass: self),
        }.items():
            monkeypatch.setitem(sys.modules, name, mod)
        source = Path(__file__).parents[1] / "custom_components/braumeister_menu/__init__.py"
        spec = importlib.util.spec_from_file_location("companion_switchbot_under_test", source)
        self.module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, self.module)
        spec.loader.exec_module(self.module)
        self.module.asyncio = SimpleNamespace(
            get_running_loop=lambda: SimpleNamespace(time=lambda: self.clock),
            Lock=asyncio.Lock,
            sleep=AsyncMock(),
        )
        users = {"admin": SimpleNamespace(is_admin=True), "normal": SimpleNamespace(is_admin=False)}
        self.hass = SimpleNamespace(
            services=SimpleNamespace(async_register=self.register),
            auth=SimpleNamespace(async_get_user=AsyncMock(side_effect=users.get)),
            bus=SimpleNamespace(async_listen=self.listen, async_fire=self.fire),
            states=SimpleNamespace(
                is_state=lambda e, s: (e, s) == ("input_select.fernbedienung_modus", self.mode),
                get=lambda e: self.step if e == STEP else None,
            ),
        )

    async def setup(self, automation_id=AUTOMATION_ID, *, panel_key=None):
        settings = {"device_id": "TEST"}
        if panel_key is not None:
            settings["crowpanel_key"] = panel_key
        if automation_id is not None:
            settings["switchbot_automation_id"] = automation_id
        config = self.module.CONFIG_SCHEMA({"braumeister_menu": settings})
        assert await self.module.async_setup(self.hass, config)
        return self

    def register(self, domain, service, handler, *, schema, supports_response):
        assert domain == "braumeister_menu" and supports_response == "only"
        self.handlers[service] = (handler, schema)

    def listen(self, name, listener):
        self.listeners[name].append(listener)
        return lambda: self.listeners[name].remove(listener)

    def fire(self, name, data, *, context=None, origin=Origin.local):
        context = context or Context()
        event = SimpleNamespace(event_type=name, data=data, origin=origin, context=context)
        if context.origin_event is None:
            context.origin_event = event
        for listener in self.listeners[name]:
            listener(event)
        return context

    def key(self, code=353, *, name="SwitchBot_4960 Keyboard", kind="key_down", **kwargs):
        return self.fire("keyboard_remote_command_received",
                         {"key_code": code, "device_name": name, "type": kind}, **kwargs)

    def run(self, key, *, entity=None, context=None, origin=Origin.local):
        return self.fire("automation_triggered", {"entity_id": entity or self.entity},
                         context=context or Context(parent_id=key.id), origin=origin)

    def set_screen(self, screen, *, flags="ph", age=0.5, indicator="000", buttons="0"):
        fields = ["0"] * 16
        fields[3], fields[13], fields[14], fields[15] = screen, buttons, flags, indicator
        self.snapshot = {"now": 200, "devices": [{"device_id": "TEST", "bm_stat_received": 200 - age,
                         "last_response_source": "local", "bm_stat": "FW;TEST;1;" + "X".join(fields)}]}
        self.step = SimpleNamespace(state="online", attributes={"display_state_code": screen, "display_editor_flags": indicator})
        if hasattr(self, "hass"):
            self.fire("state_changed", {"entity_id": STEP, "new_state": self.step})

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        if method == "POST":
            self.queued = kwargs["json"]["action"]
            payload = {"result": "queued"}
        elif url.endswith("status"):
            payload = self.snapshot
        else:
            payload = {"device_id": "TEST", "action": self.queued, "result": "confirmed"}
        gate = self.status_gate if url.endswith("status") else None

        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def json(self):
                if gate:
                    await gate.wait()
                return payload

        return Response()

    async def call(self, context, action="open_recipe_selection", service="navigate"):
        handler, schema = self.handlers[service]
        data = schema({} if action is None else {"action": action})
        return await handler(SimpleNamespace(service=service, context=context, data=data))

    async def guided(self, code=353, *, context=None, display=None):
        handler, schema = self.handlers["guided_program_key"]
        fallback = f"{self.step.attributes['display_state_code']}:{self.step.attributes['display_editor_flags']}"
        return await handler(SimpleNamespace(service="guided_program_key", context=context or self.run(self.key(code)),
                             data=schema({"step_sensor": STEP, "expected_display": display or fallback})))

    async def panel(self, screen, key=0, view="-"):
        handler, schema = self.handlers["crowpanel_key"]
        data = schema({"packet": panel_request(screen, key, view)})
        return await handler(SimpleNamespace(service="crowpanel_key", context=Context(), data=data))

    @property
    def posted(self):
        return [r[2]["json"]["action"] for r in self.requests if r[0] == "POST"]


@pytest.fixture
async def remote(monkeypatch):
    return await Rig(monkeypatch).setup()


@pytest.mark.parametrize(("code", "screen", "action"), NAVIGATION)
@pytest.mark.parametrize("name", ["SwitchBot_4960 Keyboard", "SwitchBot_4960 Consumer Control", "SwitchBot_4960"])
async def test_exact_keyboard_action_posts_once(remote, name, code, screen, action):
    remote.set_screen(screen)
    context = remote.run(remote.key(code, name=name))
    assert (await remote.call(context, action))["result"] == "confirmed"
    assert [r[2]["json"] for r in remote.requests if r[0] == "POST"] == [{"device_id": "TEST", "action": action}]
    remote.hass.auth.async_get_user.assert_not_called()
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(context, action)


@pytest.mark.parametrize("kwargs", [
    {"name": "SwitchBot_4961 Keyboard"}, {"name": "SwitchBot_4960extra Keyboard"},
    {"kind": "key_up"}, {"kind": "key_hold"}, {"origin": Origin.remote},
    {"code": 116}, {"code": 139}, {"code": 28}, {"code": "353"}, {"code": []},
    {"context": Context(user_id="normal")}, {"context": Context(parent_id="other-run")},
])
async def test_unrelated_input_never_reaches_bridge(remote, kwargs):
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(remote.run(remote.key(**kwargs)))
    assert remote.requests == []


async def test_only_registered_automation_and_its_own_context_can_use_press(remote):
    key = remote.key()
    sibling = remote.run(key, entity="automation.another")
    with pytest.raises(HAError):
        await remote.call(sibling)
    run = remote.run(key)
    other = Context(parent_id=key.id)
    other.id = run.id
    for context in (Context(), key, sibling, other, remote.run(Context())):
        with pytest.raises(HAError, match="configured automation"):
            await remote.call(context)
    assert remote.requests == []
    assert (await remote.call(run))["result"] == "confirmed"


async def test_user_or_remote_run_and_reused_event_context_do_not_grant(remote):
    key = remote.key()
    other = remote.run(key, entity="automation.another")
    contexts = [remote.run(key, origin=Origin.remote),
                remote.run(key, context=Context(parent_id=key.id, user_id="normal")),
                remote.run(key, context=other)]
    prior = remote.fire("unrelated", {})
    contexts.append(remote.run(remote.key(context=prior)))
    for context in contexts:
        with pytest.raises(HAError):
            await remote.call(context)
    assert remote.requests == []


@pytest.mark.parametrize("wrong_action", [
    "recipe_up", "close_manual", "open_settings", "close_settings",
    "open_manual", "open_recipe_list", "close_recipe_list",
])
async def test_key_limits_and_unlisted_navigation(remote, wrong_action):
    context = remote.run(remote.key(353))
    with pytest.raises(HAError, match="key does not allow"):
        await remote.call(context, wrong_action)
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(context)
    assert remote.requests == []


async def test_other_programs_actuators_and_picker_require_admin(remote):
    context = remote.run(remote.key())
    for service, actions in (("program_control", remote.module.PROGRAM_RULES),
                             ("set_actuator", remote.module.ACTUATOR_FLAGS), ("get_recipe_picker", [None])):
        for action in actions:
            if service == "program_control" and action == "confirm_water_filled":
                continue
            with pytest.raises(HAError, match="administrator"):
                await remote.call(context, action, service=service)
    assert remote.requests == []


async def test_water_confirmation_needs_a_new_ok_in_its_own_automation_run(remote):
    remote.set_screen("2015")
    select = remote.run(remote.key(353))
    await remote.call(select, "select_recipe")
    remote.set_screen("2030")
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(select, "confirm_water_filled", "program_control")
    for wrong in (remote.run(remote.key(103)), remote.run(remote.key(158)),
                  remote.run(remote.key(353, kind="key_hold")), Context(user_id="normal"),
                  remote.run(remote.key(353), entity="automation.another"), Context()):
        with pytest.raises(HAError):
            await remote.call(wrong, "confirm_water_filled", "program_control")
    confirm = remote.run(remote.key(353))
    assert (await remote.call(confirm, "confirm_water_filled", "program_control"))["result"] == "confirmed"
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(confirm, "confirm_water_filled", "program_control")
    assert [r[2]["json"]["action"] for r in remote.requests if r[0] == "POST"] == [
        "select_recipe", "confirm_water_filled",
    ]


@pytest.mark.parametrize(("page", "flags", "age", "indicator", "ack"), [
    ("2015", "ph", 0, "000", "local"),
    ("2111", "ph", 0, "000", "local"),
    ("2120", "ph", 0, "000", "local"),
    ("2030", "Ph", 0, "000", "local"),
    ("2030", "pH", 0, "000", "local"),
    ("2030", "ph", 5, "000", "local"),
    ("2030", "ph", 0, "120", "local"),
    ("2030", "ph", 0, "000", None),
])
async def test_water_confirmation_requires_matching_live_status(remote, page, flags, age, indicator, ack):
    remote.set_screen(page, flags=flags, age=age, indicator=indicator)
    remote.snapshot["devices"][0]["last_response_source"] = ack
    with pytest.raises(HAError):
        await remote.call(remote.run(remote.key(353)), "confirm_water_filled", "program_control")
    assert [r[0] for r in remote.requests] == ["GET"]


async def test_stable_automation_id_survives_entity_rename(remote):
    remote.entity = "automation.neuer_name"
    assert (await remote.call(remote.run(remote.key())))["result"] == "confirmed"


@pytest.mark.parametrize("automation_id", [None, "another-id"])
async def test_missing_or_wrong_opt_in(monkeypatch, automation_id):
    rig = await Rig(monkeypatch).setup(automation_id)
    with pytest.raises(HAError):
        await rig.call(rig.run(rig.key()))
    assert rig.requests == []


async def test_admin_and_direct_nonadmin_calls(remote):
    for user_id in ("normal", "removed"):
        with pytest.raises(HAError, match="administrator"):
            await remote.call(Context(user_id=user_id))
    assert remote.requests == []
    assert (await remote.call(Context(user_id="admin")))["result"] == "confirmed"


async def test_expiry_mode_and_capacity(remote):
    context = remote.run(remote.key())
    remote.clock += 5
    with pytest.raises(HAError, match="expired"):
        await remote.call(context)
    remote.mode = "Licht"
    with pytest.raises(HAError, match="Braumeister mode"):
        await remote.call(remote.run(remote.key()))
    old = remote.run(remote.key())
    for _ in range(remote.module.MAX_PENDING_KEY_PRESSES):
        remote.key()
    with pytest.raises(HAError, match="configured automation"):
        await remote.call(old)
    assert remote.requests == []


@pytest.mark.parametrize(("code", "action", "screen", "flags", "age", "indicator"), [
    (353, "open_recipe_selection", "101", "ph", 5, "000"),
    (353, "open_recipe_selection", "101", "Ph", 0, "000"),
    (353, "open_recipe_selection", "101", "pH", 0, "000"),
    (353, "open_recipe_selection", "2015", "ph", 0, "000"),
    (353, "select_recipe", "2015", "ph", 0, "120"),
])
async def test_bridge_preconditions_still_apply(remote, code, action, screen, flags, age, indicator):
    remote.set_screen(screen, flags=flags, age=age, indicator=indicator)
    with pytest.raises(HAError):
        await remote.call(remote.run(remote.key(code)), action)
    assert [r[0] for r in remote.requests] == ["GET"]


async def test_parallel_runs_are_bound_to_individual_presses(remote):
    down, up = remote.key(108), remote.key(103)
    run_up, run_down = remote.run(up), remote.run(down)
    remote.set_screen("2015")
    assert (await remote.call(run_down, "recipe_down"))["result"] == "confirmed"
    assert (await remote.call(run_up, "recipe_up"))["result"] == "confirmed"


async def test_overlapping_bridge_actions_do_not_queue_twice(remote):
    remote.status_gate = asyncio.Event()
    active = asyncio.create_task(remote.call(remote.run(remote.key())))
    await asyncio.sleep(0)
    try:
        with pytest.raises(HAError, match="already pending"):
            await remote.call(remote.run(remote.key()))
    finally:
        remote.status_gate.set()
    assert (await active)["result"] == "confirmed"
    assert [r[0] for r in remote.requests].count("POST") == 1


@pytest.mark.parametrize(("screen", "flags", "indicator", "code", "action", "twice"), [
    ("2030","ph","000",158,"cancel_water_prompt",False),
    ("2030","ph","000",103,"start_delay_up",False),
    ("2030","ph","000",353,"confirm_water_filled",False),
    ("2111","ph","000",108,"start_delay_down",False),
    ("2111","ph","000",353,"confirm_start_delay",True),
    ("2120","ph","000",158,"cancel_start_delay",False),
    ("2120","ph","000",353,"start_now",True),
    ("2300","Ph","000",158,"request_program_pause",False),
    ("2510","qi","010",353,"acknowledge_mash_temperature",False),
    ("2610","ph","000",353,"open_malt_confirmation",False),
    ("2705","ph","000",353,"confirm_malt_added",True),
    ("2910","Pi","010",353,"acknowledge_rest_end",False),
    ("2930","pH","000",353,"confirm_malt_pipe_removed",True),
    ("2960","pi","000",353,"start_boil",True),
    ("3010","qH","0DT",353,"confirm_lid_removed",True),
    ("3010","qH","0D0",353,"confirm_lid_removed",True),
    ("3010","qH","0D0",158,"request_program_pause",False),
    ("3080","qH","010",353,"acknowledge_hop_addition",False),
    ("3450","ph","010",353,"acknowledge_brew_complete",False),
    ("3510","ph","000",353,"confirm_whirlpool",False),
    ("3610","ph","000",353,"finish_brewing",False),
    *[(s,"ph","120",353,"resume_program",True) for s in ("2300","2310","2810","2820","3010","3080","3450")],
    *[(s,"ph","120",158,"abort_program",True) for s in (
        "2300","2310","2410","2510","2610","2705","2810","2820","2910","2930","2960","3010")],
])
async def test_guided_actions_match_tablet(remote, screen, flags, indicator, code, action, twice):
    remote.set_screen(screen,flags=flags,indicator=indicator)
    reply=await remote.guided(code)
    if twice:
        assert reply == {"result":"confirmation_required","action":action}
        assert remote.posted == []
        remote.clock += 1
        reply=await remote.guided(code)
    assert reply == {"result":"confirmed","action":action}
    assert remote.posted == [action]


@pytest.mark.parametrize(("screen","flags","indicator","code"), [
    ("2410","ph","120",353), ("2510","ph","120",353), ("3450","ph","120",158),
    ("3080","ph","120",158), ("3010","qH","00T",353), ("3010","qH","0DT",158),
    ("3070","qH","000",158), ("2030","ph","000",108), ("2705","ph","000",108),
    ("2500","ph","120",158), ("2960","pi","999",353), ("2300","Ph","000",353),
])
async def test_unmapped_guided_keys_never_queue(remote,screen,flags,indicator,code):
    remote.set_screen(screen,flags=flags,indicator=indicator)
    assert await remote.guided(code) == {"result":"unmapped"}
    assert remote.posted == []


@pytest.mark.parametrize("intervening", ["too_fast","too_late","other_key","mode","display","unavailable","tablet"])
async def test_confirmation_is_canceled_or_rearmed(remote,intervening):
    remote.set_screen("2960",flags="pi")
    assert (await remote.guided())["result"] == "confirmation_required"
    remote.clock += {"too_fast":0.05,"too_late":8.1}.get(intervening,1)
    if intervening=="other_key":
        remote.key(139)
    elif intervening in ("display", "unavailable"):
        if intervening=="display":
            remote.set_screen("2930",flags="pi")
        else:
            remote.fire("state_changed", {"entity_id": STEP, "new_state": None})
        remote.set_screen("2960",flags="pi")
    elif intervening=="mode":
        remote.fire("state_changed", {"entity_id": "input_select.fernbedienung_modus",
                    "new_state": SimpleNamespace(state="Licht")})
    elif intervening=="tablet":
        with pytest.raises(HAError):
            await remote.call(Context(user_id="admin"), "open_recipe_selection")
    assert (await remote.guided())["result"] == "confirmation_required"
    assert remote.posted == []


async def test_same_display_repoll_keeps_confirmation_and_key_cannot_be_replayed(remote):
    remote.set_screen("2960",flags="pi")
    first=remote.run(remote.key())
    assert (await remote.guided(context=first))["result"] == "confirmation_required"
    remote.clock += 1
    with pytest.raises(HAError):
        await remote.guided(context=first)
    remote.set_screen("2960",flags="pH")
    assert (await remote.guided())["result"] == "confirmed"
    assert remote.posted == ["start_boil"]


async def test_pause_abort_and_resume_are_distinct_intentions(remote):
    remote.set_screen("2300",flags="Ph")
    assert (await remote.guided(158))["action"] == "request_program_pause"
    remote.set_screen("2300",indicator="120")
    remote.clock += 1
    assert (await remote.guided(158))["result"] == "confirmation_required"
    remote.clock += 1
    assert (await remote.guided(353)) == {"result":"confirmation_required","action":"resume_program"}
    remote.clock += 1
    assert (await remote.guided(353))["result"] == "confirmed"
    assert remote.posted == ["request_program_pause","resume_program"]


async def test_stale_expected_display_never_changes_the_intent(remote):
    remote.set_screen("2960",flags="pi")
    assert (await remote.guided(display="2910:010"))["result"] == "state_changed"
    remote.step.attributes["display_editor_flags"] = "120"
    assert (await remote.guided(display="2960:000"))["result"] == "state_changed"
    assert remote.posted == []


@pytest.mark.parametrize("reason", ["stale","actuators","unacknowledged","wrong_mode","foreign_remote","foreign_run","user","no_key"])
async def test_guided_program_permissions_and_device_checks(remote,reason):
    remote.set_screen("2960",flags="Ph" if reason=="actuators" else "pi",age=5 if reason=="stale" else 0)
    if reason=="unacknowledged":
        remote.snapshot["devices"][0]["last_response_source"] = None
    if reason=="wrong_mode":
        remote.mode="Fire TV"
    if reason=="foreign_remote":
        context=remote.run(remote.key(name="SwitchBot_OTHER"))
    elif reason=="foreign_run":
        context=remote.run(remote.key(),entity="automation.another")
    elif reason in ("user","no_key"):
        context=Context(user_id="admin" if reason=="user" else None)
    else:
        context=remote.run(remote.key())
    with pytest.raises(HAError):
        await remote.guided(context=context)
    assert remote.posted == []


async def test_superseded_input_cannot_arm_or_send(remote):
    remote.set_screen("2960",flags="pi")
    remote.status_gate=asyncio.Event()
    first=asyncio.create_task(remote.guided())
    await asyncio.sleep(0)
    remote.key(158)
    remote.status_gate.set()
    assert (await first)["result"] == "state_changed"
    remote.clock+=1
    assert (await remote.guided())["result"] == "confirmation_required"
    assert remote.posted == []


async def test_both_bindings_preserve_navigation_and_admin_checks(monkeypatch):
    rig = await Rig(monkeypatch).setup(panel_key=KEY)
    rig.set_screen("101", buttons="EMSR")
    run = rig.run(rig.key())
    view = await rig.panel("101:EMSR:ph:000")
    assert view["mask"] == 15
    with pytest.raises(HAError):
        await rig.call(Context(user_id="normal"))
    assert (await rig.call(run))["result"] == "confirmed"
    rig.set_screen("2015", buttons="ADUS")
    view = await rig.panel("2015:ADUS:ph:000")
    assert (await rig.panel("2015:ADUS:ph:000", 1, view["view"]))["result"] == "confirmed"
    assert rig.posted == ["open_recipe_selection", "cancel_recipe_selection"]


async def test_panel_poll_preserves_switchbot_confirmation(monkeypatch):
    rig = await Rig(monkeypatch).setup(panel_key=KEY)
    rig.set_screen("2960", flags="pH", buttons="A00S")
    assert (await rig.guided())["result"] == "confirmation_required"
    assert (await rig.panel("2960:A00S:pH:000"))["result"] == "ready"
    rig.clock += 1
    assert (await rig.guided())["result"] == "confirmed"
    assert rig.posted == ["start_boil"]


async def test_switching_controllers_requires_new_confirmation(monkeypatch):
    rig = await Rig(monkeypatch).setup(panel_key=KEY)
    rig.set_screen("2960", flags="pH", buttons="A00S")
    screen = "2960:A00S:pH:000"
    timer = SimpleNamespace(time=time.time, monotonic=lambda: rig.clock)
    monkeypatch.setattr(sys.modules[rig.module.__name__ + ".crowpanel"], "time", timer)
    assert (await rig.guided())["result"] == "confirmation_required"
    view = await rig.panel(screen)
    prompt = await rig.panel(screen, 4, view["view"])
    assert prompt["result"] == "confirm"
    rig.clock += 1
    assert (await rig.guided())["result"] == "confirmation_required"
    assert (await rig.panel(screen, 8, prompt["view"]))["result"] == "state_changed"
    assert rig.posted == []


async def test_busy_panel_tap_is_consumed_without_queueing_a_second_command(monkeypatch):
    rig = await Rig(monkeypatch).setup(panel_key=KEY)
    rig.set_screen("101", buttons="EMSR")
    screen = "101:EMSR:ph:000"
    view = await rig.panel(screen)
    handler, schema = rig.handlers["crowpanel_key"]
    data = schema({"packet": panel_request(screen, 2, view["view"])})
    tap = SimpleNamespace(service="crowpanel_key", context=Context(), data=data)
    rig.status_gate = asyncio.Event()
    first = asyncio.create_task(rig.call(rig.run(rig.key())))
    await asyncio.sleep(0)
    try:
        assert await handler(tap) == {"result": "busy"}
    finally:
        rig.status_gate.set()
        await first
    with pytest.raises(HAError, match="Invalid or expired"):
        await handler(tap)
    assert rig.posted == ["open_recipe_selection"]
