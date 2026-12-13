"""Verify a paired CrowPanel's softkeys against the current bridge snapshot."""

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass

# Map positions reported by the real firmware. Never trust an action name sent by a client.
MENU = {
    ("101", "EMSR"): (
        "open_settings",
        "open_manual",
        "open_recipe_selection",
        "open_recipe_list",
    ),
    ("8101", "ADUS"): ("close_settings", None, None, None),
    ("6010", "ADUS"): ("close_recipe_list", None, None, None),
    ("4007", "ADUS"): (
        "cancel_temperature",
        "temperature_down",
        "temperature_up",
        "confirm_temperature",
    ),
}
PROMPTS = {
    "pump_on": ("Pumpe einschalten?", "Wasserstand und Gerät vor Ort prüfen."),
    "pump_off": ("Pumpe ausschalten?", "Die Heizung wird separat gesteuert."),
    "heater_on": (
        "Heizung einschalten?",
        "Wasserstand und Solltemperatur vor Ort prüfen.",
    ),
    "heater_off": ("Heizung ausschalten?", "Die Pumpe wird separat gesteuert."),
    "confirm_temperature": (
        "Solltemperatur übernehmen?",
        "Neuen Sollwert am Gerät prüfen.",
    ),
    "select_recipe": ("Rezept auswählen?", "Die nächste Abfrage erfolgt am Gerät."),
    "confirm_water_filled": (
        "Wasser eingefüllt?",
        "Pumpe und Heizung können anlaufen.",
    ),
    "start_delay_up": ("Startzeit erhöhen?", "Die Startvorwahl wird geändert."),
    "start_delay_down": ("Startzeit verringern?", "Die Startvorwahl wird geändert."),
    "confirm_start_delay": (
        "Startvorwahl übernehmen?",
        "Wasser eingefüllt? Pumpe und Heizung können anlaufen.",
    ),
    "cancel_water_prompt": (
        "Braustart abbrechen?",
        "Die Wasserabfrage wird verlassen.",
    ),
    "cancel_start_delay": (
        "Startvorwahl abbrechen?",
        "Der geplante Start wird abgebrochen.",
    ),
    "start_now": (
        "Jetzt starten?",
        "Wasser eingefüllt? Pumpe und Heizung können anlaufen.",
    ),
    "request_program_pause": (
        "Brauprogramm pausieren?",
        "Der laufende Vorgang wird unterbrochen.",
    ),
    "abort_program": (
        "Sud endgültig abbrechen?",
        "Das laufende Brauprogramm wird beendet.",
    ),
    "resume_program": ("Sud fortsetzen?", "Pumpe und Heizung können wieder anlaufen."),
    "acknowledge_mash_temperature": (
        "Einmaischtemperatur bestätigen?",
        "Das Brauprogramm geht zum nächsten Schritt.",
    ),
    "open_malt_confirmation": (
        "Malzabfrage öffnen?",
        "Den Zustand des Geräts vor Ort prüfen.",
    ),
    "confirm_malt_added": ("Malz eingefüllt?", "Pumpe und Heizung können anlaufen."),
    "acknowledge_rest_end": (
        "Rastende bestätigen?",
        "Das Brauprogramm geht zum nächsten Schritt.",
    ),
    "confirm_malt_pipe_removed": (
        "Malzrohr entnommen?",
        "Den Zustand des Geräts vor Ort prüfen.",
    ),
    "start_boil": ("Hopfenkochen starten?", "Pumpe und Heizung können anlaufen."),
    "confirm_lid_removed": (
        "Deckel entfernt?",
        "Den Zustand des Geräts vor Ort prüfen.",
    ),
    "acknowledge_hop_addition": (
        "Hopfengabe bestätigen?",
        "Das Brauprogramm geht zum nächsten Schritt.",
    ),
    "acknowledge_brew_complete": (
        "Sudende bestätigen?",
        "Das Brauprogramm geht zum nächsten Schritt.",
    ),
    "confirm_whirlpool": (
        "Whirlpool bestätigen?",
        "Den Zustand des Geräts vor Ort prüfen.",
    ),
    "finish_brewing": ("Brauen beenden?", "Das Brauprogramm wird abgeschlossen."),
}
CAPTIONS = {
    "pump_on": "Pumpe ein",
    "pump_off": "Pumpe aus",
    "heater_on": "Heizung ein",
    "heater_off": "Heizung aus",
    "start_now": "Jetzt starten",
    "request_program_pause": "Pause",
    "resume_program": "Fortsetzen",
    "abort_program": "Sud abbrechen",
    "start_boil": "Kochen",
    "finish_brewing": "Beenden",
    "confirm_lid_removed": "Deckel entfernt",
    "confirm_malt_added": "Malz eingefüllt",
    "confirm_water_filled": "Wasser bereit",
    "confirm_start_delay": "Startvorwahl",
}
PROMPTS_EN = {
    "pump_on": ("Turn on the pump?", "Check the water level at the brewer first."),
    "pump_off": ("Turn off the pump?", "The heater is controlled separately."),
    "heater_on": (
        "Turn on the heater?",
        "Check the water level and target at the brewer.",
    ),
    "heater_off": ("Turn off the heater?", "The pump is controlled separately."),
    "confirm_temperature": (
        "Apply the target temperature?",
        "Check the new target at the brewer.",
    ),
    "select_recipe": ("Select this recipe?", "Check the next step on the brewer."),
    "confirm_water_filled": (
        "Is the water in the kettle?",
        "The pump and heater may start.",
    ),
    "start_delay_up": (
        "Increase the start delay?",
        "The scheduled start time will change.",
    ),
    "start_delay_down": (
        "Reduce the start delay?",
        "The scheduled start time will change.",
    ),
    "confirm_start_delay": (
        "Apply the start delay?",
        "Check the water level. The pump and heater may start.",
    ),
    "cancel_water_prompt": ("Cancel brew setup?", "This closes the water prompt."),
    "cancel_start_delay": (
        "Cancel the scheduled start?",
        "The brew will no longer start on schedule.",
    ),
    "start_now": (
        "Start now?",
        "Check the water level. The pump and heater may start.",
    ),
    "request_program_pause": (
        "Pause the brew?",
        "This interrupts the step in progress.",
    ),
    "abort_program": ("Abort the brew?", "This ends the current brew program."),
    "resume_program": ("Resume brewing?", "The pump and heater may restart."),
    "acknowledge_mash_temperature": (
        "Confirm mash-in temperature?",
        "The program will advance to the next step.",
    ),
    "open_malt_confirmation": (
        "Open the malt prompt?",
        "Check the brewer before proceeding.",
    ),
    "confirm_malt_added": (
        "Has the malt been added?",
        "The pump and heater may start.",
    ),
    "acknowledge_rest_end": (
        "Confirm the end of the rest?",
        "The program will advance to the next step.",
    ),
    "confirm_malt_pipe_removed": (
        "Has the malt pipe been removed?",
        "Check the brewer before proceeding.",
    ),
    "start_boil": ("Start the boil?", "The pump and heater may start."),
    "confirm_lid_removed": (
        "Has the lid been removed?",
        "Check the brewer before proceeding.",
    ),
    "acknowledge_hop_addition": (
        "Have the hops been added?",
        "The program will advance to the next step.",
    ),
    "acknowledge_brew_complete": (
        "Confirm the end of the brew?",
        "The program will advance to the next step.",
    ),
    "confirm_whirlpool": ("Confirm whirlpool?", "Check the brewer before proceeding."),
    "finish_brewing": ("Finish brewing?", "This closes the brew program."),
}
CAPTIONS_EN = {
    "pump_on": "Pump on",
    "pump_off": "Pump off",
    "heater_on": "Heater on",
    "heater_off": "Heater off",
    "start_now": "Start now",
    "request_program_pause": "Pause",
    "resume_program": "Resume",
    "abort_program": "Abort brew",
    "start_boil": "Boil",
    "finish_brewing": "Finish",
    "confirm_lid_removed": "Lid removed",
    "confirm_malt_added": "Malt added",
    "confirm_water_filled": "Water ready",
    "confirm_start_delay": "Start delay",
}
# cp1 preserves the original German firmware protocol. The prefix is signed.
PACKET = re.compile(
    r"(cp1en|cp1):(\d{10}):([a-f0-9]{16}):([0-8]):(\d{3,4}:[A-Za-z0-9]{4}:[pPq][hHi]:[0-9A-Z]{3}):(-|[a-f0-9]{24}):([a-f0-9]{64})",
    re.ASCII,
)


@dataclass(frozen=True, slots=True)
class Press:
    key: int
    screen: str
    view: str
    timestamp: int
    english: bool


class Panel:
    """One installation key, one narrowly scoped service. No generic action input."""

    def __init__(self, secret, actuator_flags, guided_action, program_rule):
        self._actuators = actuator_flags
        self._guided_action = guided_action
        self._rule = program_rule
        self._pending = None
        self._secret = secret.encode("ascii")
        self._recent = {}

    def invalidate(self):
        self._pending = None

    def verify(self, packet):
        if not isinstance(packet, str) or not (m := PACKET.fullmatch(packet)):
            return None
        version, timestamp, nonce, key, screen, view, signature = m.groups()
        message = packet.rsplit(":", 1)[0].encode("ascii")
        if not hmac.compare_digest(
            hmac.digest(self._secret, message, "sha256").hex(), signature
        ):
            return None
        now = time.time()
        if not -2 <= now - int(timestamp) < 5:
            return None
        self._recent = {n: expiry for n, expiry in self._recent.items() if expiry > now}
        if nonce in self._recent or len(self._recent) >= 64:
            return None
        # Consume even an unsuccessful request. Never retry a press.
        self._recent[nonce] = now + 10
        return Press(int(key), screen, view, int(timestamp), version == "cp1en")

    def _options(self, fields, picker, ack):
        code, buttons, flags, indicator = (fields[i] for i in (3, 13, 14, 15))
        if (code, buttons) == ("4006", "APHT") and indicator == "000":

            def actuator(kind):
                return next(
                    (
                        a
                        for a, allowed in self._actuators.items()
                        if ack
                        and a.startswith(kind)
                        and flags in allowed
                        and a in PROMPTS
                    ),
                    None,
                )

            return (
                "close_manual" if flags == "ph" else None,
                actuator("pump_"),
                actuator("heater_"),
                "open_temperature_editor" if flags == "ph" else None,
            )
        if (
            code == "2015"
            and buttons == "ADUS"
            and flags == "ph"
            and indicator == "000"
        ):
            return (
                "cancel_recipe_selection",
                "recipe_down",
                "recipe_up",
                "select_recipe" if picker else None,
            )
        if (code, buttons) in MENU:
            if flags == "ph" and (
                indicator == "000" or (code == "4007" and indicator == "00T")
            ):
                return MENU[code, buttons]
            return None
        if not (ack and code.startswith(("2", "3")) and len(code) == 4):
            return None
        options = []
        # The existing HA adapter resolves each guided key for this specific phase and indicator.
        for keycode, character, allowed in zip(
            (158, 108, 103, 353), buttons, ("A", "D", "U", "SF")
        ):
            action = self._guided_action(keycode, code, indicator)
            rule = self._rule(action, code, indicator) if action else None
            if (
                not rule
                or flags not in rule[0]
                or action not in PROMPTS
                or character not in allowed
                or (character == "F" and action != "resume_program")
            ):
                action = None
            options.append(action)
        return tuple(options)

    def resolve(self, press, fields, picker, ack):
        """Return a single allowlisted action, or a read-only reply."""
        pending, self._pending = self._pending, None
        if (
            len(fields) < 16
            or not -2 <= time.time() - press.timestamp < 5
            or press.screen != ":".join(fields[i] for i in (3, 13, 14, 15))
        ):
            return {"result": "state_changed"}
        options = self._options(fields, picker, ack)
        if not options or not any(options):
            return {"result": "read_only"}
        captions = CAPTIONS_EN if press.english else CAPTIONS
        prompts = PROMPTS_EN if press.english else PROMPTS
        label = ""
        if fields[3] == "2015" and picker:
            label = (
                str(picker["slot"] + 1)
                + " · "
                + picker["recipes"][str(picker["slot"])][:42]
            )
        if (
            fields[3] in ("4006", "4007")
            and fields[4].isdigit()
            and fields[2] in ("C", "F")
        ):
            target = f"{int(fields[4]) / 10:g} °{fields[2]}"
            label = (
                "Target " + target
                if press.english
                else "Sollwert " + target.replace(".", ",")
            )
        # A change in the selected recipe, target, rest, hop or delay invalidates a second tap.
        delay = fields[17] if fields[3] == "2111" and len(fields) > 17 else ""
        context = (
            press.english,
            press.screen,
            fields[2],
            fields[4],
            fields[9:12],
            label,
            options,
            delay,
        )
        revision = hashlib.sha256(repr(context).encode()).hexdigest()[:24]
        if press.key == 0:
            return {
                "result": "ready",
                "view": revision,
                "label": label,
                "captions": [captions.get(a, "") for a in options],
                "mask": sum(1 << i for i, action in enumerate(options) if action),
            }
        key = (press.key - 1) % 4
        action = options[key]
        if not action:
            return {"result": "read_only"}
        if press.key > 4:
            if (
                not pending
                or action not in PROMPTS
                or (action, key, revision, press.view) != pending[:4]
                or not 0.5 <= time.monotonic() - pending[4] < 8
            ):
                return {"result": "state_changed"}
            return action
        if press.view != revision:
            return {"result": "state_changed"}
        if action in PROMPTS:
            if action not in prompts:
                return {"result": "read_only"}
            token = secrets.token_hex(12)
            self._pending = (action, key, revision, token, time.monotonic())
            title, hint = prompts[action]
            if (
                action in ("heater_on", "confirm_temperature", "select_recipe")
                and label
            ):
                hint = label + " · " + hint if action == "heater_on" else label
            return {"result": "confirm", "view": token, "title": title, "hint": hint}
        return action
