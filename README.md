# Braumeister Local Menu

[Companion v0.1.0-beta.26](release-v0.1.0-beta.26.md) adds optional [CrowPanel controls](#crowpanel-controls) for one Braumeister 20L Plus. Existing dashboard and [SwitchBot](#switchbot-guided-brewing) installations can keep their configuration. The [release notes for beta 25](release-v0.1.0-beta.25.md) describe the compatible Bridge and SwitchBot blueprint.

**Disclaimer:** This project is an independent open-source development and is not affiliated with, funded by, or endorsed by Speidel Tank- und Behälterbau GmbH or any of its affiliates. "Braumeister" and "MySpeidel" are trademarks of their respective owners.

This Home Assistant integration connects the [Braumeister Display Card](https://github.com/DanielP-1337/braumeister-display-card) to the [upstream Braumeister Bridge](https://github.com/omphteliba/ha-speidel-braumeister/tree/main/braumeister_bridge). It requires a bridge build that includes the local control API from [Bridge PR #20](https://github.com/omphteliba/ha-speidel-braumeister/pull/20) and Display Card v0.7.0-beta.1 or later.

## Install the Companion

1. In HACS, open **Custom repositories**, add this repository as an **Integration**, and select **v0.1.0-beta.26**. For an existing CrowPanel setup, follow the [upgrade instructions](#upgrade-an-already-paired-panel).
2. With the Bridge running and the Braumeister online, open the Home Assistant Terminal or connect to Home Assistant over SSH. Run the command in that shell, where `127.0.0.1` can reach the Bridge.

   ```sh
   curl -fsS --max-time 5 http://127.0.0.1:8642/api/status |\
     jq -r '.devices[].device_id'
   ```

   The command prints one ID per device known to the Bridge. If it prints nothing, wait for the Braumeister to send a status update and try again. If it lists multiple IDs, use the one for the Braumeister whose entities you mapped in the card.
3. In Home Assistant's `configuration.yaml`, add the following block at the top level. Replace the placeholder with the ID printed by the command and keep the quotes.

   ```yaml
   braumeister_menu:
     device_id: "YOUR_BRIDGE_DEVICE_ID"
   ```

4. Check the configuration and restart Home Assistant Core. Under **Developer tools → Actions**, search for `braumeister_menu.navigate` to verify that the integration loaded.
5. Set `menu_control: true` in the card YAML and enable `control_enabled` in the Bridge for testing.
6. As an HA administrator, open Settings on the dashboard and verify the screen on the device. Use Cancel to return to the main menu.

The integration calls the Bridge on `127.0.0.1:8642` from HA Core and waits for the result. It submits each action once and checks fresh device status. Menu navigation requires both actuators to be off. Actuator and program controls have separate rules for each supported screen. Recipe picker highlights refresh after confirmed card actions.

The dashboard control path was tested end to end on a Braumeister 20L Plus. Menu navigation also worked while the browser was signed out of MySpeidel.

Testing Home Assistant and the Bridge with internet access blocked is still pending. The tested Bridge control path delivers a local key only after a matching poll receives the expected MySpeidel acknowledgment. A fully offline LAN with Home Assistant, the Bridge, and the Braumeister is a potential target. See the upstream discussion in [Bridge PR #20](https://github.com/omphteliba/ha-speidel-braumeister/pull/20).

## CrowPanel controls

The [CrowPanel ESPHome dashboard](https://github.com/DanielP-1337/crowpanel-home-assistant#braumeister-on-the-second-page) can mirror the four keys on a physical 20L Plus. It supports the original German firmware and the US English profile. Viewing the brewer and using the Chrome emulator require no pairing key.

**Which controller is supported?** The four-key workflow was developed for a 20L Plus running `1.1.27`. A [PLUS 50 L owner](https://github.com/omphteliba/ha-speidel-braumeister/issues/7#issuecomment-7652699954) confirmed a local V2 display image and a temperature sensor in Home Assistant on `2.0.4-rc.0`. [Upstream PR #44](https://github.com/omphteliba/ha-speidel-braumeister/pull/44) documents those readings. They do not establish support for CrowPanel navigation or remote commands on the PLUS 50 L.

### Upgrade an already paired panel

1. Back up your HA configuration and the current `custom_components/braumeister_menu/` folder. Keep your existing `device_id`, `switchbot_automation_id` (if present), `crowpanel_key` include, and private key file. The key stays outside the integration folder.
2. In HACS, download **Braumeister Local Menu** [v0.1.0-beta.26](https://github.com/DanielP-1337/braumeister-menu-companion/releases/tag/v0.1.0-beta.26). Enable [pre-release updates](https://www.hacs.xyz/docs/use/entities/switch/) for this repository to track future betas. The older `main` branch and stock beta 25 lack the panel service.
3. For a manual installation, use the complete `custom_components/braumeister_menu/` directory from the same release instead of the HACS download. Keep a single copy. This release replaces the adapter previously bundled with the CrowPanel project.
4. Check the HA configuration and restart **Home Assistant Core**. Verify that `braumeister_menu.crowpanel_key` appears under **Developer tools → Actions**. An already paired panel keeps its existing firmware and key.

### Pair a new panel

Use the same physical brewer for the Bridge device ID and the panel’s [live display entities](https://github.com/DanielP-1337/crowpanel-home-assistant#enable-the-four-keys-on-a-20l-plus). Enable the Bridge controls you intend to use. The Bridge checks its own permissions for every command.

Generate a dedicated key once with `openssl rand -base64 32`. Save the single Base64 line in `esphome/crowpanel-privat/braumeister.key` under your HA configuration directory. Keep the key, rendered configuration, and firmware private. Use separate ESPHome API and OTA credentials.

Add `crowpanel_key` to the existing block in `configuration.yaml`. Keep any existing SwitchBot binding.

```yaml
braumeister_menu:
  device_id: "YOUR_BRIDGE_DEVICE_ID"
  crowpanel_key: !include esphome/crowpanel-privat/braumeister.key
```

In your private [US English](https://github.com/DanielP-1337/crowpanel-home-assistant/blob/main/esphome/crowpanel-home.yaml) or [German](https://github.com/DanielP-1337/crowpanel-home-assistant/blob/main/esphome/crowpanel-haus.yaml) ESPHome profile, set this substitution to the same file. The path is relative to the profile.

```yaml
substitutions:
  brewer_pairing_key: !include crowpanel-privat/braumeister.key
```

Validate the configuration and restart Home Assistant Core. Install the ESPHome profile with the shared `crowpanel/` package. Use an encrypted API connection, sync the panel clock, and enable **Allow the device to perform Home Assistant actions** only for a trusted panel. This permission extends beyond the menu service. Anyone with physical access to the panel can use its enabled controls.

With the brewer idle and both actuators off, open **Brew → Display → 20L Plus**. Wait for **Keys active**, open **Manual**, compare the two screens, and use the left key to return. [Screenshots of the physical brewer controls](https://github.com/DanielP-1337/crowpanel-home-assistant#braumeister-on-the-second-page) show the German interface.

### How a key press works

The service accepts a signed packet with a timestamp, a single-use nonce, and the displayed menu state. The Companion selects the target from its configuration and maps the key against Bridge data less than five seconds old. It rejects invalid signatures, repeated requests, and mismatched screens.

The pump, heater, target temperature confirmation, recipe selection, and program steps require a separate confirmation on the panel. Check the brewer in person before confirming. Canceling or letting the prompt expire sends no control command. A panel refresh preserves a pending SwitchBot confirmation. Switching between controllers to issue commands requires a fresh confirmation. If the result is **Unconfirmed**, check the physical brewer before trying again.

To disable the panel service, remove `crowpanel_key`, validate the configuration, and restart Home Assistant Core. To revert to an older stock release, remove the option before downgrading. Keep the private key for future pairing.

## SwitchBot guided brewing

To enable physical key presses from a SwitchBot remote, add `switchbot_automation_id: "YOUR_AUTOMATION_ID"` to your existing `braumeister_menu` configuration. Use the automation's `id` from `automations.yaml`. Check the configuration and restart Home Assistant Core.

This binding accepts `SwitchBot_4960` keyboard events when `input_select.fernbedienung_modus` is set to `Braumeister`. The matching automation can call `braumeister_menu.guided_program_key` with the step sensor and its current display code and indicator. The Companion checks the physical key and fresh Bridge status before selecting a program action. Resume, final abort and boil start require two separate presses on the same display. The Bridge enforces its existing program-control and heating settings.

## Live test coverage for locales and units

Live testing with MySpeidel and a physical Braumeister has so far used a German MySpeidel account, Celsius (°C), Plato (°P), and German date and time formats.

- **MySpeidel account settings:** English, Fahrenheit (°F), and Specific Gravity (SG) have not been tested against the live API. Whether these settings change API values, units, field formats, or only the portal display is unknown. Test each setting separately against the German / °C / °P baseline, then test them together.
- **System and browser locale:** Live tests with non-German system or browser languages and date/time formats, such as en-US, are pending. Test language and formatting separately while keeping the time zone fixed. Include 12-hour and 24-hour display, date rollover, and RTC monitoring where applicable.

The Companion uses the Bridge API. Verify that it still identifies the device and reports the outcome of supported menu actions under these settings.

## Earlier hardware observations

The [program control notes](docs/program-control-preparation.md) and release guides for [beta 13](release-v0.1.0-beta.13.md), [beta 14](release-v0.1.0-beta.14.md), and [beta 15](release-v0.1.0-beta.15.md) document earlier Bridge and Display Card requirements. The following observations describe the initial hardware tests.

### Water confirmation

After choosing a recipe on the Braumeister 20L Plus (firmware 1.1.27), the device shows its water confirmation screen. The two middle arrow keys change a displayed time value in 30-minute steps. Its meaning, the effect of confirming at zero or at a positive value, and the timing of pump or heater activation still need verification. Delayed preheating is a hypothesis. The next protocol check is to compare display and recorder data before and after a single arrow press, leaving the confirmation button untouched.

The `braumeister_menu.set_actuator` action supports manual pump and heater
control with Bridge `0.3.2-control.3-beta.3`. It requires an administrator,
fresh matching device telemetry, and the corresponding Bridge opt-in.
Configure the dashboard opt-ins separately in the Display Card.
