"""Check signed menu commands against a simulated HTTP bridge. No network."""

import time
from types import SimpleNamespace

import pytest
import voluptuous as vol

from bridge_stub import KEY, MAIN, adapter, panel, panel_request as request, status

MANUAL = "4006:APHT:ph:000"
PICKER = "2015:ADUS:ph:000"


@pytest.fixture
def clock(monkeypatch):
    """Advance the confirmation timer without changing the event loop's clock."""
    timer = SimpleNamespace(now=100.0)
    monkeypatch.setattr(
        panel, "time", SimpleNamespace(time=time.time, monotonic=lambda: timer.now)
    )
    return timer


def bridge(screen=MAIN, **args):
    code, buttons, actuators, editor = screen.split(":")
    data = status(code, actuators, editor, **args)
    device = data["devices"][0]
    fields = device["bm_stat"].split("X")
    fields[13] = buttons
    device["bm_stat"] = "X".join(fields)
    return data


def sent(calls):
    return [kw["json"]["action"] for method, url, kw in calls if method == "POST"]


async def test_opt_in_and_admin_are_separate():
    call, log, services, error = await adapter(bridge(), admin=False)
    assert "crowpanel_key" not in services
    call, log, services, error = await adapter(bridge(), admin=False, panel_secret=KEY)
    for service, action in [
        ("navigate", "open_manual"),
        ("program_control", "start_now"),
        ("set_actuator", "heater_on"),
    ]:
        with pytest.raises(error):
            await call(service, action)
    with pytest.raises(vol.Invalid):
        services["crowpanel_key"][1]({"packet": request(), "action": "heater_on"})
    assert not log


@pytest.mark.parametrize(
    "screen,mask,actions",
    [
        (
            MAIN,
            15,
            [
                "open_settings",
                "open_manual",
                "open_recipe_selection",
                "open_recipe_list",
            ],
        ),
        ("8101:ADUS:ph:000", 1, ["close_settings", None, None, None]),
        ("6010:ADUS:ph:000", 1, ["close_recipe_list", None, None, None]),
        (MANUAL, 15, ["close_manual", "confirm", "confirm", "open_temperature_editor"]),
        (PICKER, 7, ["cancel_recipe_selection", "recipe_down", "recipe_up", None]),
    ],
)
async def test_all_positions(screen, mask, actions):
    call, log, _services, err = await adapter(bridge(screen), panel_secret=KEY)
    state = await call("crowpanel_key", request(screen))
    assert state["result"] == "ready" and state["mask"] == mask and not sent(log)
    for position, action in enumerate(actions, 1):
        packet = request(screen, position, state["view"])
        log.clear()
        out = await call("crowpanel_key", packet)
        assert out["result"] == (
            "confirm" if action == "confirm" else "confirmed" if action else "read_only"
        )
        with pytest.raises(err):
            await call("crowpanel_key", packet)
        assert sent(log) == ([action] if action and action != "confirm" else [])


async def test_only_fresh_signed_messages():
    call, log, _, error = await adapter(bridge(), panel_secret=KEY)
    for packet in [
        request(secret="different"),
        request(offset=-7),
        request(offset=4),
        request(key=9),
        request().replace("EMSR", "APHT"),
        request() + ":1",
        request(key=77),
        "malformed",
    ]:
        with pytest.raises(error):
            await call("crowpanel_key", packet)
    assert not log


@pytest.mark.parametrize(
    "screen", [MANUAL, "101:ADUS:ph:000", "101:EMSR:Ph:000", "101:EMSR:ph:120"]
)
async def test_changed_screen(screen):
    snapshot = bridge()
    call, log, _, _error = await adapter(snapshot, panel_secret=KEY)
    view = (await call("crowpanel_key", request()))["view"]
    snapshot.update(bridge(screen))
    assert (await call("crowpanel_key", request(MAIN, 2, view)))[
        "result"
    ] == "state_changed"
    assert not sent(log)


async def test_no_stale_or_other_device():
    snapshot = bridge()
    call, log, _, error = await adapter(snapshot, panel_secret=KEY)
    view = (await call("crowpanel_key", request()))["view"]
    for age in [-2, 5, 45]:
        snapshot.update(bridge(age=age))
        with pytest.raises(error):
            await call("crowpanel_key", request(MAIN, 1, view))
    snapshot.update(bridge())
    snapshot["devices"][0]["device_id"] = "VIRTUAL"
    with pytest.raises(error):
        await call("crowpanel_key", request(MAIN, 4, view))
    assert not sent(log)


async def test_wrong_view_pump_running_unknown_state():
    snapshot = bridge()
    call, log, _, _error = await adapter(snapshot, panel_secret=KEY)
    assert (await call("crowpanel_key", request(MAIN, 1, "0" * 24)))[
        "result"
    ] == "state_changed"
    for screen in [
        "4006:APHT:qH:120",
        "4006:APHT:Pi:111",
        "2030:ADUS:pH:000",
        "4007:ADUS:ph:120",
        "9000:EMSR:ph:000",
        "101:EMSR:ph:010",
    ]:
        snapshot.update(bridge(screen))
        for key in range(5):
            assert (await call("crowpanel_key", request(screen, key)))[
                "result"
            ] == "read_only"
    assert not sent(log)


async def test_recipe_change():
    snapshot = bridge(PICKER)
    d = snapshot["devices"][0]
    d["rz"] = "X".join(["0"] * 20) + ".Stout;"
    call, log, _, _error = await adapter(snapshot, panel_secret=KEY)
    info = await call("crowpanel_key", request(PICKER))
    assert info["label"] == "1 · Stout"
    d["rz"] = d["rz"].replace("Stout", "Festbier")
    assert (await call("crowpanel_key", request(PICKER, 2, info["view"])))[
        "result"
    ] == "state_changed"
    assert not sent(log)


@pytest.mark.parametrize(
    "screen,button,action",
    [
        (MANUAL, 2, "pump_on"),
        (MANUAL, 3, "heater_on"),
        ("4006:APHT:PH:000", 2, "pump_off"),
        ("4006:APHT:Pi:000", 3, "heater_off"),
        ("4007:ADUS:ph:00T", 4, "confirm_temperature"),
        ("2030:ADUS:ph:000", 4, "confirm_water_filled"),
        ("2300:A000:Ph:000", 1, "request_program_pause"),
        ("2300:A00F:ph:120", 4, "resume_program"),
        ("2300:A00F:ph:120", 1, "abort_program"),
        ("2960:A00S:pH:000", 4, "start_boil"),
        ("3010:ADUS:qH:0DT", 4, "confirm_lid_removed"),
        ("2120:A00S:ph:000", 4, "start_now"),
        ("2111:ADUS:ph:000", 3, "start_delay_up"),
        ("2705:ADUS:ph:000", 4, "confirm_malt_added"),
        ("3450:A00S:ph:010", 4, "acknowledge_brew_complete"),
        (PICKER, 4, "select_recipe"),
    ],
)
async def test_two_different_taps_only(screen, button, action, clock):
    snapshot = bridge(screen)
    if screen == PICKER:
        snapshot["devices"][0]["rz"] = "X".join(["0"] * 20) + ".Stout;"
    call, log, _, _error = await adapter(snapshot, panel_secret=KEY)
    route = "crowpanel_key"
    info = await call(route, request(screen))
    assert info["mask"] & (1 << (button - 1))
    refused = await call(route, request(screen, button + 4, info["view"]))
    assert refused["result"] == "state_changed"
    confirm = await call(route, request(screen, button, info["view"]))
    assert confirm["result"] == "confirm" and confirm["title"] and confirm["hint"]
    assert not sent(log)
    clock.now += 0.57
    assert (await call(route, request(screen, button + 4, confirm["view"])))[
        "result"
    ] == "confirmed"
    assert (await call(route, request(screen, button + 4, confirm["view"])))[
        "result"
    ] == "state_changed"
    assert sent(log) == [action]


@pytest.mark.parametrize(
    "case",
    [
        "other_button",
        "missing_ack",
        "changed_target",
        "too_fast",
        "expired",
        "cancel",
        "wrong_view",
        "different_flags",
    ],
)
async def test_no_accidental_confirmation(case, clock):
    snapshot = bridge(MANUAL)
    call, log, _, _error = await adapter(snapshot, panel_secret=KEY)
    route = "crowpanel_key"
    info = await call(route, request(MANUAL))
    confirm = await call(route, request(MANUAL, 3, info["view"]))
    key, token = 7, confirm["view"]
    if case == "other_button":
        key = 6
    if case == "cancel":
        await call(route, request(MANUAL))
    if case == "missing_ack":
        snapshot.update(bridge(MANUAL, source="unknown"))
    if case == "different_flags":
        snapshot.update(bridge("4006:APHT:Ph:000"))
    if case == "wrong_view":
        token = info["view"]
    if case == "changed_target":
        d = snapshot["devices"][0]
        d["bm_stat"] = d["bm_stat"].replace("X420X", "X600X")
    if case != "too_fast":
        clock.now += 8.05 if case == "expired" else 0.57
    out = await call(route, request(MANUAL, key, token))
    assert out["result"] != "confirmed" and not sent(log)


async def test_signed_english_view_and_confirmation():
    call, log, _, error = await adapter(bridge(MANUAL), panel_secret=KEY)
    route = "crowpanel_key"
    packet = request(MANUAL, locale="cp1en")
    with pytest.raises(error):
        await call(route, packet.replace("cp1en", "cp1"))
    view = await call(route, packet)
    assert view["captions"][1:3] == ["Pump on", "Heater on"]
    assert view["label"] == "Target 42 °C"
    prompt = await call(route, request(MANUAL, 3, view["view"], locale="cp1en"))
    assert prompt["title"] == "Turn on the heater?"
    assert prompt["hint"].startswith("Target 42 °C")
    assert not sent(log)
    assert (await call(route, request(MANUAL, 7, prompt["view"])))[
        "result"
    ] == "state_changed"
    assert not sent(log)


async def test_cancel_expired_or_replaced_view_cannot_switch_heater():
    call, log, _, _ = await adapter(bridge(MANUAL), panel_secret=KEY)
    route = "crowpanel_key"
    view = await call(route, request(MANUAL))
    assert view["captions"][2] == "Heizung ein"
    prompt = await call(route, request(MANUAL, 3, view["view"]))
    assert prompt["title"] == "Heizung einschalten?"
    await call(route, request(MANUAL))
    assert (await call(route, request(MANUAL, 7, prompt["view"])))[
        "result"
    ] == "state_changed"
    assert not sent(log)


def test_both_languages_cover_the_same_actions():
    assert panel.PROMPTS_EN.keys() == panel.PROMPTS.keys()
    assert panel.CAPTIONS_EN.keys() == panel.CAPTIONS.keys()
    for lang in (panel.PROMPTS_EN, panel.PROMPTS):
        for title, hint in lang.values():
            assert title and title == title.strip()
            assert hint and hint == hint.strip()


@pytest.mark.parametrize("bad", ["", " " + KEY, KEY + " ", KEY + "\n", "short"])
async def test_bad_pairing_key_is_rejected(bad):
    with pytest.raises(vol.Invalid):
        await adapter(bridge(), panel_secret=bad)


async def test_restart_keeps_pairing_but_discards_pending_confirmation(clock):
    before, initial_log, _, _ = await adapter(bridge(MANUAL), panel_secret=KEY)
    route = "crowpanel_key"
    view = await before(route, request(MANUAL))
    prompt = await before(route, request(MANUAL, 3, view["view"]))
    assert prompt["result"] == "confirm"
    clock.now += 1
    after, log, _, _ = await adapter(bridge(MANUAL), panel_secret=KEY)
    assert (await after(route, request(MANUAL, 7, prompt["view"])))[
        "result"
    ] == "state_changed"
    assert (await after(route, request(MANUAL)))["captions"][2] == "Heizung ein"
    assert (await after(route, request(MANUAL, locale="cp1en")))["captions"][
        2
    ] == "Heater on"
    assert not sent(initial_log) and not sent(log)
