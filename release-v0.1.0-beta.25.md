# Companion 0.1.0-beta.25

This prerelease adds guided brewing for the SwitchBot Universal Remote on a Braumeister 20 L Plus. It uses Bridge 0.5.1-beta.15 and the [SwitchBot Braumeister blueprint](https://github.com/DanielP-1337/homeassistant-switchbot-universal-remote-local/blob/c91336965c8ca8c729a288277b28c2b5b612e1fa/blueprints/automation/switchbot_braumeister.yaml).

In HACS, select `v0.1.0-beta.25` for **Braumeister Local Menu**. Set `switchbot_automation_id` to the quoted `id` of your blueprint automation under the existing `braumeister_menu` configuration. Check the configuration, restart Home Assistant Core and import or update the blueprint. The `braumeister_menu.guided_program_key` action appears when the binding is configured.

This release binds `SwitchBot_4960` to `input_select.fernbedienung_modus` in **Braumeister** mode. On a supported brew step, press Back once to request a pause and wait for the pause screen. Press OK twice to resume, or Back twice to end the program. At the boil-start prompt, press OK twice. Use separate presses about one second apart. The available actions depend on the current device screen.

At the water prompt, press OK once after verifying the fill level. This can start pump venting and subsequent heating. The Companion verifies the physical key event and fresh device status. The Bridge enforces its program and heating settings.

The automated tests exercise guided actions and refusal of unsupported or stale states. Live validation of the full guided sequence on the kettle is pending.
