"""Server-side adapter for the local Braumeister Bridge menu API."""

import asyncio
from collections import OrderedDict
from dataclasses import dataclass

import voluptuous as vol
from aiohttp import ClientError, ClientTimeout
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .crowpanel import Panel

DOMAIN = "braumeister_menu"
PANEL_SERVICE = "crowpanel_key"
BASE_URL = "http://127.0.0.1:8642/api/"
SCREENS = {
    "open_settings": "101",
    "close_settings": "8101",
    "open_manual": "101",
    "close_manual": "4006",
    "open_recipe_list": "101",
    "close_recipe_list": "6010",
    "open_recipe_selection": "101",
    "cancel_recipe_selection": "2015",
    "recipe_down": "2015",
    "recipe_up": "2015",
    "select_recipe": "2015",
    "open_temperature_editor": "4006",
    "temperature_up": "4007",
    "temperature_down": "4007",
    "confirm_temperature": "4007",
    "cancel_temperature": "4007",
}
PROGRAM_RULES = {
    "acknowledge_brew_complete": {"3450": ({"ph"}, "010")},
    "acknowledge_hop_addition": {"3080": ({"qH"}, "010")},
    "confirm_whirlpool": {"3510": ({"ph"}, "000")},
    "finish_brewing": {"3610": ({"ph"}, "000")},
    "confirm_lid_removed": {"3010": ({"qH"}, "0DT")},
    "acknowledge_rest_end": {"2910": ({"PH", "Pi"}, "010")},
    "confirm_malt_pipe_removed": {"2930": ({"pi", "pH"}, "000")},
    "start_boil": {"2960": ({"pi", "pH"}, "000")},
    "acknowledge_mash_temperature": {"2510": ({"Pi", "qi"}, "010")},
    "open_malt_confirmation": {"2610": ({"ph"}, "000")},
    "confirm_malt_added": {"2705": ({"ph"}, "000")},
    "confirm_water_filled": {"2030": ({"ph"}, "000")},
    "start_now": {"2120": ({"ph"}, "000")},
    "start_delay_up": {"2030": ({"ph"}, "000"), "2111": ({"ph"}, "000")},
    "start_delay_down": {"2111": ({"ph"}, "000")},
    "confirm_start_delay": {"2111": ({"ph"}, "000")},
    "cancel_water_prompt": {"2030": ({"ph"}, "000"), "2111": ({"ph"}, "000")},
    "cancel_start_delay": {"2120": ({"ph"}, "000")},
    "request_program_pause": {
        "3010": ({"PH", "qH"}, "000"),
        "3450": ({"ph"}, "010"),
        "3080": ({"qH"}, "010"),
        "2910": ({"ph", "Ph", "pH", "PH", "pi", "Pi", "qh", "qH", "qi"}, "010"),
        **{code: ({"ph", "Ph", "pH", "PH", "pi", "Pi", "qh", "qH", "qi"}, "000") for code in ("2930", "2960")},
        "2510": ({"Pi", "PH", "Ph", "ph", "pH", "pi"}, "010"),
        **{code: ({"ph", "Ph", "pH", "PH", "pi", "Pi", "qh", "qH", "qi"}, "000")
           for code in ("2610", "2705", "2810", "2820")},
        "2300": ({"ph", "Ph"}, "000"),
        "2310": ({"ph", "Ph"}, "000"),
        "2410": ({"ph", "Ph", "pH", "PH", "pi", "Pi", "qh", "qH", "qi"}, "000"),
    },
    "abort_program": {"3010": ({"ph"}, "120"), **{code: ({"ph"}, "120") for code in ("2510", "2610", "2705", "2810", "2820", "2910", "2930", "2960")}, "2310": ({"ph"}, "120"), "2300": ({"ph"}, "120"), "2410": ({"ph"}, "120")},
    "resume_program": {"2300": ({"ph"}, "120"), "2310": ({"ph"}, "120"), "2810": ({"ph"}, "120"), "2820": ({"ph"}, "120"), "3080": ({"ph"}, "120"), "3450": ({"ph"}, "120"), "3010": ({"ph"}, "120")},
}
ACTUATOR_FLAGS = {
    "pump_on": {"ph", "pH", "pi"},
    "pump_off": {"Ph", "PH", "Pi"},
    "heater_on": {"ph", "Ph"},
    "heater_off": {"pH", "PH", "Pi", "pi"},
}
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Required(DOMAIN): {
            vol.Required("device_id"): cv.string,
            vol.Optional("switchbot_automation_id"): cv.string,
            vol.Optional("crowpanel_key"): vol.All(cv.string, vol.Match(r"^[A-Za-z0-9+/]{43}=\Z")),
        }
    },
    extra=vol.ALLOW_EXTRA,
)

SWITCHBOT_INPUT_NAMES = (
    "SwitchBot_4960",
    "SwitchBot_4960 Keyboard",
    "SwitchBot_4960 Consumer Control",
)
SWITCHBOT_KEY_ACTIONS = {
    158: ("close_manual", "cancel_temperature", "cancel_recipe_selection"),
    108: ("temperature_down", "recipe_down"),
    103: ("temperature_up", "recipe_up"),
    353: (
        "open_recipe_selection", "open_temperature_editor", "confirm_temperature",
        "select_recipe", "confirm_water_filled",
    ),
}
GUIDED_SERVICE = "guided_program_key"
REMOTE_MODE = "input_select.fernbedienung_modus"
# Only the four display/navigation keys have a meaning in the guided program.
GUIDED_KEYS = {
    103: ("start_delay_up",),
    108: ("start_delay_down",),
    158: ("cancel_water_prompt", "cancel_start_delay", "request_program_pause", "abort_program"),
    353: (
        "confirm_water_filled", "confirm_start_delay", "start_now", "resume_program",
        "acknowledge_mash_temperature", "open_malt_confirmation", "confirm_malt_added",
        "acknowledge_rest_end", "confirm_malt_pipe_removed", "start_boil", "confirm_lid_removed",
        "acknowledge_hop_addition", "acknowledge_brew_complete", "confirm_whirlpool", "finish_brewing",
    ),
}
CONFIRM_TWICE = {
    "confirm_start_delay", "start_now", "resume_program", "abort_program", "confirm_malt_added",
    "confirm_malt_pipe_removed", "start_boil", "confirm_lid_removed",
}
MIN_CONFIRM_INTERVAL = 0.4
MAX_CONFIRM_INTERVAL = 8.0
KEY_PRESS_LIFETIME = 5.0
MAX_PENDING_KEY_PRESSES = 32


@dataclass(slots=True)
class _KeyPress:
    code: int
    serial: int
    time: float
    run_context: object | None = None


def _display(state):
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return f"{state.attributes.get('display_state_code')}:{state.attributes.get('display_editor_flags')}"


@dataclass(slots=True)
class _PendingConfirmation:
    action: str
    sensor: str
    display: str
    press: _KeyPress


class _RemoteConfirmations:
    """An extra tablet confirmation is a second physical press on the same display."""

    def __init__(self):
        self.serial = 0
        self.pending: _PendingConfirmation | None = None

    def note_press(self, code):
        self.serial += 1
        if self.pending and self.pending.press.code != code:
            self.pending = None

    def accept(self, press, action, sensor, display):
        previous = self.pending
        self.pending = None
        if action not in CONFIRM_TWICE:
            return True
        if (previous and (previous.action, previous.sensor, previous.display) == (action, sensor, display)
                and previous.press.code == press.code and previous.press.serial + 1 == press.serial
                and MIN_CONFIRM_INTERVAL <= press.time - previous.press.time <= MAX_CONFIRM_INTERVAL):
            return True
        self.pending = _PendingConfirmation(action, sensor, display, press)
        return False


def _program_rule(action, screen, indicator):
    if screen == "3010" and indicator == "0D0" and action in ("confirm_lid_removed", "request_program_pause"):
        return ({"qH"}, "0D0")
    return PROGRAM_RULES[action].get(screen)


def _guided_action(code, screen, indicator):
    matches = [
        action for action in GUIDED_KEYS.get(code, ())
        if (rule := _program_rule(action, screen, indicator)) and rule[1] == indicator
    ]
    return matches[0] if len(matches) == 1 else None


def _setup_switchbot_navigation(hass, automation_id, confirmations):
    """Consume one matching menu action from the configured keyboard-triggered run."""
    from homeassistant.core import EventOrigin, callback
    from homeassistant.helpers import entity_registry

    registry = entity_registry.async_get(hass)
    loop = asyncio.get_running_loop()
    presses: OrderedDict[str, _KeyPress] = OrderedDict()

    @callback
    def remember_key(event):
        # keyboard_remote emits a new local event for each evdev key press.
        context = event.context
        code = event.data.get("key_code")
        if (
            event.origin is not EventOrigin.local
            or context.user_id is not None
            or context.parent_id is not None
            or context.origin_event is not event
            or event.data.get("device_name") not in SWITCHBOT_INPUT_NAMES
            or event.data.get("type") != "key_down"
            or not isinstance(code, int)
        ):
            return
        confirmations.note_press(code)  # Mode, power and unrelated keys also interrupt confirmation.
        if code not in SWITCHBOT_KEY_ACTIONS:
            return
        if len(presses) >= MAX_PENDING_KEY_PRESSES:
            presses.popitem(last=False)
        presses[context.id] = _KeyPress(code, confirmations.serial, loop.time())

    @callback
    def bind_run(event):
        # HA gives each run its own Context, with the triggering event as its parent.
        context = event.context
        press = presses.get(context.parent_id)
        if (
            press is None
            or press.run_context is not None
            or event.origin is not EventOrigin.local
            or context.user_id is not None
            or context.origin_event is not event
        ):
            return
        entity_id = registry.async_get_entity_id("automation", "automation", automation_id)
        if entity_id is not None and event.data.get("entity_id") == entity_id:
            press.run_context = context

    def consume(call):
        context = call.context
        press = presses.get(context.parent_id)
        if press is None or press.run_context is not context:
            raise HomeAssistantError("Menu navigation requires a SwitchBot_4960 key press in the configured automation")
        # Consume before the first await, including on a refused or interrupted action.
        del presses[context.parent_id]
        if loop.time() - press.time >= KEY_PRESS_LIFETIME:
            raise HomeAssistantError("The SwitchBot key press expired")
        if call.service != GUIDED_SERVICE and call.data["action"] not in SWITCHBOT_KEY_ACTIONS[press.code]:
            raise HomeAssistantError("This SwitchBot key does not allow the requested menu action")
        if not hass.states.is_state(REMOTE_MODE, "Braumeister"):
            raise HomeAssistantError("The SwitchBot remote must be in Braumeister mode")
        return press

    @callback
    def display_changed(event):
        pending = confirmations.pending
        if pending is None:
            return
        entity = event.data.get("entity_id")
        new = event.data.get("new_state")
        if ((entity == pending.sensor and _display(new) != pending.display)
                or (entity == REMOTE_MODE and (new is None or new.state != "Braumeister"))):
            confirmations.pending = None

    hass.bus.async_listen("keyboard_remote_command_received", remember_key)
    hass.bus.async_listen("automation_triggered", bind_run)
    hass.bus.async_listen("state_changed", display_changed)
    return consume


async def async_setup(hass, config):
    """Register a response-only HA action for one configured device."""
    device_id = config[DOMAIN]["device_id"]
    session = async_get_clientsession(hass)
    lock = asyncio.Lock()
    consume_switchbot_key = None
    confirmations = _RemoteConfirmations()
    if automation_id := config[DOMAIN].get("switchbot_automation_id"):
        consume_switchbot_key = _setup_switchbot_navigation(hass, automation_id, confirmations)

    async def request(method, path, **kwargs):
        async with session.request(
            method, BASE_URL + path, timeout=ClientTimeout(total=2),
            allow_redirects=False, **kwargs,
        ) as response:
            if response.status not in (200, 202):
                raise HomeAssistantError(f"Bridge rejected the request (HTTP {response.status})")
            return await response.json()

    panel = None
    if secret := config[DOMAIN].get("crowpanel_key"):
        panel = Panel(secret, ACTUATOR_FLAGS, _guided_action, _program_rule)

    async def panel_key(call):
        # Authentication and replay checks precede any I/O. The service has no action or target field.
        press = panel.verify(call.data["packet"])
        if press is None:
            raise HomeAssistantError("Invalid or expired panel request")
        if lock.locked():
            return {"result": "busy"}
        return await navigate(call, panel_press=press)

    async def navigate(call, *, panel_press=None):
        action = call.data.get("action")
        guided = consume_switchbot_key is not None and call.service == GUIDED_SERVICE
        if panel_press is not None:
            if panel is None or call.service != PANEL_SERVICE:
                raise HomeAssistantError("Unpaired panel")
        elif guided:
            press = consume_switchbot_key(call)
            sensor = call.data["step_sensor"]
            expected = call.data["expected_display"]
        elif (
            consume_switchbot_key is not None
            and call.context.user_id is None
            and (
                call.service == "navigate"
                or (call.service == "program_control" and action == "confirm_water_filled")
            )
        ):
            consume_switchbot_key(call)
        else:
            user = await hass.auth.async_get_user(call.context.user_id) if call.context.user_id else None
            if user is None or not user.is_admin:
                raise HomeAssistantError("An administrator must initiate menu navigation")
        if panel_press is None and panel is not None:
            panel.invalidate()
        # A panel refresh must not cancel a SwitchBot double press. A tap does.
        if not guided and (panel_press is None or panel_press.key != 0):
            confirmations.pending = None
        if lock.locked():
            raise HomeAssistantError("A menu action is already pending")
        async with lock:
            try:
                status = await request("GET", "status")
                for device in status["devices"]:
                    if device["device_id"].lower() == device_id.lower():
                        break
                else:
                    raise HomeAssistantError("Configured Braumeister is not visible to the bridge")
                parts = device.get("bm_stat", "").split(";", 4)
                fields = parts[3].split("X") if len(parts) >= 4 else []
                age = status["now"] - device.get("bm_stat_received", 0)
                if not 0 <= age < 5:
                    raise HomeAssistantError("The bridge has no fresh device status (less than 5 seconds old)")
                if panel_press is not None:
                    ack = device.get("last_response_source") in ("cloud", "local_control", "local")
                    resolved = panel.resolve(panel_press, fields, recipe_picker(device), ack)
                    if isinstance(resolved, dict):
                        return resolved
                    action = resolved
                if guided:
                    if (len(fields) < 16 or f"{fields[3]}:{fields[15]}" != expected
                            or _display(hass.states.get(sensor)) != expected
                            or not hass.states.is_state(REMOTE_MODE, "Braumeister")
                            or confirmations.serial != press.serial
                            or asyncio.get_running_loop().time() - press.time >= KEY_PRESS_LIFETIME):
                        confirmations.pending = None
                        return {"result": "state_changed"}
                    action = _guided_action(press.code, fields[3], fields[15])
                    if action is None:
                        confirmations.pending = None
                        return {"result": "unmapped"}
                actuator = action in ACTUATOR_FLAGS
                program = action in PROGRAM_RULES
                screen = fields[3] if program and len(fields) >= 16 else "4006" if actuator else SCREENS.get(action)
                program_rule = _program_rule(action, screen, fields[15]) if program and len(fields) >= 16 else None
                flags = program_rule[0] if program_rule else ACTUATOR_FLAGS[action] if actuator else {"ph"}
                if len(fields) < 15 or fields[3] != screen:
                    raise HomeAssistantError("The device is not on the screen required for this action")
                context = f"action={action}, screen={fields[3]}, actuators={fields[14]}, indicator={fields[15] if len(fields) > 15 else 'missing'}"
                if program and (program_rule is None or len(fields) < 16 or fields[15] != program_rule[1]):
                    raise HomeAssistantError(f"The current program screen or pause indicator does not allow this action ({context})")
                if fields[14] not in flags:
                    raise HomeAssistantError(f"The current pump and heater state does not allow this action ({context})")
                if action == "select_recipe" and (len(fields) < 16 or fields[15] != "000"):
                    raise HomeAssistantError("Recipe selection must not be interrupted")
                if (actuator or program) and device.get("last_response_source") not in ("cloud", "local_control", "local"):
                    raise HomeAssistantError("The bridge has no recent acknowledged device response")
                if guided and not confirmations.accept(press, action, sensor, expected):
                    return {"result": "confirmation_required", "action": action}

                actual_id = device["device_id"]
                queued = await request("POST", "control", json={"device_id": actual_id, "action": action})
                if queued.get("result") != "queued":
                    return {"result": "unconfirmed"}
                deadline = asyncio.get_running_loop().time() + 12
                while asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(0.4)
                    outcome = await request("GET", "control")
                    if (outcome.get("device_id"), outcome.get("action")) != (actual_id, action):
                        break
                    if outcome.get("result") in ("confirmed", "expired", "unconfirmed", "state_changed"):
                        result = {"result": outcome["result"]}
                        if guided:
                            result["action"] = action
                        if result["result"] == "confirmed" and action in (
                            "open_recipe_selection", "recipe_down", "recipe_up",
                        ):
                            snapshot = await request("GET", "status")
                            for entry in snapshot["devices"]:
                                if entry["device_id"] == actual_id:
                                    result["picker"] = recipe_picker(entry)
                                    break
                        if result.get("result") == "confirmed":
                            hass.bus.async_fire("braumeister_menu_updated", {"device_id": actual_id})
                        return result
                return {"result": "unconfirmed"}
            except (ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
                raise HomeAssistantError("Could not verify the bridge action") from err

    async def get_recipe_picker(call):
        """Read the existing Bridge snapshot without queuing a device command."""
        user = await hass.auth.async_get_user(call.context.user_id) if call.context.user_id else None
        if user is None or not user.is_admin:
            raise HomeAssistantError("An administrator must request the recipe picker")
        try:
            snapshot = await request("GET", "status")
            for device in snapshot["devices"]:
                if device["device_id"].lower() == device_id.lower():
                    age = snapshot["now"] - device.get("bm_stat_received", 0)
                    return {"picker": recipe_picker(device) if 0 <= age < 5 else None}
            return {"picker": None}
        except (ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
            raise HomeAssistantError("Could not read the recipe picker") from err

    if panel is not None:
        hass.services.async_register(
            DOMAIN, PANEL_SERVICE, panel_key,
            schema=vol.Schema({vol.Required("packet"): vol.All(cv.string, vol.Length(max=180))}),
            supports_response=SupportsResponse.ONLY,
        )
    hass.services.async_register(
        DOMAIN, "get_recipe_picker", get_recipe_picker,
        schema=vol.Schema({}), supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "navigate", navigate,
        schema=vol.Schema({vol.Required("action"): vol.In(SCREENS)}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "set_actuator", navigate,
        schema=vol.Schema({vol.Required("action"): vol.In(ACTUATOR_FLAGS)}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "program_control", navigate,
        schema=vol.Schema({vol.Required("action"): vol.In(PROGRAM_RULES)}),
        supports_response=SupportsResponse.ONLY,
    )
    if consume_switchbot_key is not None:
        hass.services.async_register(
            DOMAIN, GUIDED_SERVICE, navigate,
            schema=vol.Schema({
                vol.Required("step_sensor"): vol.Match(r"^sensor\.[a-z0-9_]+$"),
                vol.Required("expected_display"): vol.Match(r"^[23][0-9]{3}:[0-9A-Z]{3}$"),
            }),
            supports_response=SupportsResponse.ONLY,
        )
    return True


def recipe_picker(device):
    """Return only recipe names and the highlighted slot to the dashboard."""
    parts = device.get("bm_stat", "").split(";", 4)
    fields = parts[3].split("X", 15) if len(parts) >= 4 else []
    if len(fields) < 15 or fields[3] != "2015":
        return None
    recipes = {}
    for line in device.get("rz", "").splitlines():
        head, separator, name = line.split(";", 1)[0].strip().partition(".")
        values = head.split("X")
        if separator and name.strip() and len(values) == 20 and all(v.lstrip("-").isdigit() for v in values):
            slot = int(values[0])
            if slot in range(9):
                recipes[str(slot)] = name.strip()
    if fields[9] not in recipes:
        return None
    return {"slot": int(fields[9]), "recipes": recipes}
