# Braumeister Local Menu v1.0.0

This first stable release brings the tested control code from [beta 26](https://github.com/DanielP-1337/braumeister-menu-companion/releases/tag/v0.1.0-beta.26) to the Home Assistant Marketplace. The only change inside the integration is the version number.

## What’s included

- Menu navigation and recipe selection for the Braumeister Display Card.
- Four signed CrowPanel softkeys with German and US English prompts. Pump, heater, target temperature confirmation, recipe selection, and program steps require a separate confirmation on the panel.
- Guided brewing for a bound SwitchBot remote. Its confirmations stay separate from the panel’s.

The [Home Assistant interface](https://github.com/DanielP-1337/braumeister-menu-companion/tree/v1.0.0#home-assistant-interface) defines the compatibility commitment for 1.x.

## Upgrade from beta 26

1. Back up your HA configuration. Keep the existing Bridge device ID, panel key, and any SwitchBot binding.
2. In **Settings → Updates**, select **Braumeister Local Menu** and verify that the target is **v1.0.0**. If you see a commit ID, refresh the repository information in **Settings → Marketplace**.
3. Check the configuration and restart Home Assistant Core. A paired CrowPanel keeps its firmware and key. With the brewer idle, verify **Keys active**, open **Manual**, then use the left key to return.

For a new installation or a manual upgrade, see the [setup guide](https://github.com/DanielP-1337/braumeister-menu-companion/tree/v1.0.0#install-the-companion).

## Verification and scope

The automated suite uses a simulated Bridge. With Home Assistant running beta 26 and connected to a physical 20L Plus, the German CrowPanel opened Manual and returned to the main menu. The Bridge confirmed both actions while the pump and heater stayed off.

A full brew controlled from the panel and four-key control on V2 hardware remain unverified. Available actions depend on the Bridge settings and the controller’s current screen.
