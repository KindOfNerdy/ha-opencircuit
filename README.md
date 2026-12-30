# OpenCircuit for Home Assistant

[![GitHub stars](https://img.shields.io/github/stars/KindOfNerdy/ha-opencircuit?style=social)](https://github.com/KindOfNerdy/ha-opencircuit)

Get your RingConn smart ring data into Home Assistant – without the RingConn cloud.

The [OpenCircuit](https://github.com/perezjuanj/OpenCircuit) iOS app reads the ring over Bluetooth on your iPhone. This integration gives Home Assistant a webhook. The app's JSON export goes there, and the integration turns it into sensors, long-term statistics and a "woke up" event.

> Not affiliated with RingConn or the OpenCircuit project. Not a medical device.

## What you get

- **Sensors** for the newest values: heart rate, heart rate variability, blood oxygen, respiratory rate, skin temperature, steps.
- **Last night**: sleep duration, deep/light/REM/awake minutes, sleep efficiency, sleep score, stress score, fell asleep, woke up.
- **Long-term statistics** with the real timestamps: `opencircuit:heart_rate`, `opencircuit:hrv`, `opencircuit:spo2`, `opencircuit:respiratory_rate`, `opencircuit:skin_temperature`. Show them with a *Statistics graph* card.
- **Event entity "Sleep"** that fires `woke_up` once per new night. Use it to trigger morning automations.

The phone delivers data in batches, usually in the morning. That is why the history lives in the statistics: the sensors only show the newest value.

## Installation

[![Add repository](https://my.home-assistant.io/badges/marketplace_repositories.svg)](https://my.home-assistant.io/redirect/marketplace_repositories/?url=https%3A%2F%2Fgithub.com%2FKindOfNerdy%2Fha-opencircuit)

1. Add `https://github.com/KindOfNerdy/ha-opencircuit` as a custom repository (button above).
2. Install it:

   [![Install](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=KindOfNerdy&repository=ha-opencircuit&category=integration)

   On older versions with HACS: [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=KindOfNerdy&repository=ha-opencircuit&category=integration)
3. Restart Home Assistant and set up the integration:

   [![Set up integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=opencircuit)

At the end of the setup Home Assistant shows the webhook URL. Copy it.

## Set up the Shortcut

1. Open **Shortcuts** on the iPhone and create a new shortcut.
2. Add **Export Wearable Data** (OpenCircuit). Data: **Last night**, Format: **JSON**.
3. Add **Get Contents of URL**. URL: your webhook URL. Method: **POST**. Request Body: **File**, and pick the export from step 2.

Run it once by hand to test. In Home Assistant the sensors fill up.

### Run it every morning

The app only has the night after it has synced with the ring, and the export only runs while the iPhone is unlocked. Two personal automations (**Automation** tab, *Run Immediately*) cover both:

1. **Sleep Focus turns off** → **Open App**: OpenCircuit. The app opens once you unlock the phone and syncs the night.
2. **App is closed**: OpenCircuit → run the shortcut from above.

The "woke up" event fires when this push arrives, so a few minutes after you first use the phone in the morning.

If you use the webhook away from home, the URL must be reachable from the internet (external URL or Home Assistant Cloud).

## Limits

- Data arrives when the phone sends it, not live.
- Skin temperature during sleep is only available live in the app, not from the ring's history.
- One ring per Home Assistant instance.
- Removing the integration keeps the imported statistics. Delete them under *Developer tools › Statistics* if you want them gone.

## Credits

The integration icon is the OpenCircuit app icon from [perezjuanj/OpenCircuit](https://github.com/perezjuanj/OpenCircuit), used with permission. It is licensed under the PolyForm Noncommercial License 1.0.0, not the MIT License of this integration (see [brand/NOTICE](custom_components/opencircuit/brand/NOTICE)).

## Support

Enjoying the integration? A ⭐ on GitHub helps others find it, or [buy me a coffee on Ko-fi](https://ko-fi.com/kindofnerdy) ☕
