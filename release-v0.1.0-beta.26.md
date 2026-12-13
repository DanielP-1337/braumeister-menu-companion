# Companion 0.1.0-beta.26

Braumeister Local Menu now includes the four CrowPanel softkeys for a physical Braumeister 20L Plus. Both German and US English panels can pair with one configured brewer. Dashboard and SwitchBot users can upgrade without changing their YAML.

## Upgrade

- Download **v0.1.0-beta.26** in HACS or install the complete `custom_components/braumeister_menu/` directory from this release. The older `main` branch and stock beta 25 lack CrowPanel support.
- If you already use the CrowPanel edition of beta 25, keep the same `crowpanel_key` include, private key file, Bridge device ID, and any SwitchBot binding. This release replaces the bundled adapter. No firmware update or new key is required.
- Check the configuration and restart Home Assistant Core. Verify that **Keys active** appears on the 20L Plus display. For first-time setup, see the [pairing and upgrade guide](https://github.com/DanielP-1337/braumeister-menu-companion/tree/v0.1.0-beta.26#crowpanel-controls).

## Controls and verification

The optional `braumeister_menu.crowpanel_key` action verifies signed requests and checks the current Bridge state. The panel asks for confirmation before controlling the pump, heater, target temperature, recipe selection, or program steps. Confirmations are specific to the controller and menu state. The Bridge still enforces its control settings.

Automated tests use a simulated Bridge and cover both languages, replay rejection, stale data, cancellation, timeouts, and coexistence with SwitchBot. The earlier German panel build was checked on a physical 20L Plus for manual navigation, cancellation, and return. This release was tested offline. No pump, heater, or brew command was sent to a physical device during release testing.
