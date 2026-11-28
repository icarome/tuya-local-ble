# Tuya Local BLE (Customized)

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

A customized Home Assistant integration for controlling **Tuya Bluetooth Low Energy (BLE)** devices locally, based on [ShonP40/Tuya-BLE](https://github.com/ShonP40/Tuya-BLE), with enhanced support for smart locks (such as Raykube / C501 / `rppmvevx`) and relay switches (`tdq`).

---

## ✨ Features

- **Direct Local BLE Communication**: Control and receive states directly via your Home Assistant Bluetooth adapter without cloud round-trips for routine operations.
- **Enhanced Smart Lock Support (`jtmspro` / `rppmvevx`)**:
  - **Lock / Unlock Control**: Lock and unlock commands over BLE (DP 6).
  - **Battery Reporting**: Accurate real-time battery sensor (DP 8).
  - **Granular Unlock Method Tracking**:
    - **Fingerprint Unlock** (DP 12): Updates last unlocked user ID and automatically updates lock state to unlocked.
    - **Keypad Password Unlock** (DP 13): Updates last unlocked user ID and automatically updates lock state to unlocked.
    - **NFC Tag / Card Unlock** (DP 15): Updates last unlocked user ID and automatically updates lock state to unlocked.
  - **Security Alarm Sensor** (DP 19): Detects tamper and abnormal security events.
  - **Lock Volume Configuration** (DP 31): Select entity allowing configuration between `Mute`, `Volume 1`, `Volume 2`, and `Volume 3`.
  - **Dynamic One-Time Password (OTP) Generation**:
    - Home Assistant service (`tuya_local_ble.get_dynamic_password`) that dynamically queries the Tuya Cloud API to generate a temporary OTP.
    - Reuses authentication credentials from the standard Home Assistant Tuya integration automatically.
- **Relay Switch Support (`tdq` category)**:
  - Local BLE control for relay switches, channel toggles, inching/timer parameters, and backlight configurations.

---

## 📦 Installation

### Option 1: Via HACS (Recommended)

1. Ensure [HACS](https://hacs.xyz/) is installed in Home Assistant.
2. Open HACS → **Integrations** → click the three dots in the top-right corner → **Custom repositories**.
3. Add this repository URL:
   ```text
   https://github.com/icarome/tuya-local-ble
   ```
   - Category: **Integration**
4. Click **Add**, find **Tuya Local BLE**, and click **Download**.
5. Restart Home Assistant.

### Option 2: Manual Installation

1. Copy the `custom_components/tuya_local_ble` directory into your Home Assistant configuration directory (`<config_dir>/custom_components/tuya_local_ble`).
2. Restart Home Assistant.

---

## ⚙️ Configuration & Setup

Once installed, add the integration from **Settings → Devices & Services → Add Integration → Tuya Local BLE** (or accept the automatic Bluetooth discovery notification when a supported device is nearby). Pick your device from the list, and if it isn't already registered, you'll be prompted right there in the UI for its credentials:
UUID, local key, device ID, category, and product ID (device name, product name, product model, sec key, and BLE unlock check are optional). You can obtain these using [TinyTuya](https://github.com/jasonacox/tinytuya) against your Tuya cloud account — no need to unpair the device from the Tuya app first.

**Legacy / bulk import:** If you'd rather provision several devices at once outside the UI, you can still manually create a `devices.json` file in `config/tuya_local_ble`, keyed by the device's BLE MAC address (see [`devices.json.example`](devices.json.example)).

- **Raykube A1 Ultra / A1 Pro Max (`hc7n0urm`), CTL20H SmartLock (`y2yaegze`), and HTMCKM5 B5 (`nglqaett`)** require the device-specific `ble_unlock_check` value in `devices.json` for remote unlock. Without it, remote unlock will fail before a BLE command is built. See [`docs/raykube-a1-ultra-fd50.md`](docs/raykube-a1-ultra-fd50.md) and [`docs/ctl20h-smartlock-fd50.md`](docs/ctl20h-smartlock-fd50.md) for FD50 lock setup examples.
- **`j3n6jw2y` lock**: Home Assistant lock/unlock toggles passage mode (DP 78 `special_control`) off/on. No `ble_unlock_check` value is needed.
- **Tuya New-Security (`sec_key`)**: Some newer Tuya BLE devices use Tuya's "new-security" login (security flags `0x0E`/`0x0F`): they drop the connection right after `FUN_SENDER_DEVICE_INFO` unless keys are derived from the per-device `sec_key` as well as `local_key`. Add `"sec_key": "<16 characters>"` in `devices.json` or the UI setup form. See [`docs/evanshow-lever-lock-sec-key.md`](docs/evanshow-lever-lock-sec-key.md).

---

## 📱 Supported Devices

<table align="center">
  <thead>
    <tr>
      <th>Category (ID)</th>
      <th>Device Name</th>
      <th>Product ID(s)</th>
      <th>Description / Features</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td rowspan="5">Fingerbots<br>(szjqr)</td>
      <td>Fingerbot</td>
      <td>'ltak7e1p', 'y6kttvd6', 'yrnk7mnn', 'nvr2rocq', 'bnt7wajf', 'rvdceqjh', '5xhbk964'</td>
      <td>The original CR2 battery-powered device.</td>
    </tr>
    <tr>
      <td>Adaprox Fingerbot</td>
      <td>'y6kttvd6'</td>
      <td>Similar to the original Fingerbot, featuring a built-in battery with USB-C charging.</td>
    </tr>
    <tr>
      <td>Fingerbot Plus</td>
      <td>'blliqpsj', 'ndvkgsrm', 'yiihr7zh', 'neq16kgd'</td>
      <td>Enhanced Fingerbot with a sensor button for manual control.</td>
    </tr>
    <tr>
      <td>CubeTouch 1s</td>
      <td>'3yqdo5yt'</td>
      <td>Built-in battery and USB-C charging.</td>
    </tr>
    <tr>
      <td>CubeTouch II</td>
      <td>'xhf790if'</td>
      <td>Built-in battery and USB-C charging.</td>
    </tr>
    <tr>
      <td rowspan="2">Temperature &amp; Humidity Sensors<br>(wsdcg)</td>
      <td>Soil Moisture Sensor</td>
      <td>'ojzlzzsw'</td>
      <td>Monitors soil moisture levels.</td>
    </tr>
    <tr>
      <td>Temperature Humidity Sensor</td>
      <td>'jm6iasmb'</td>
      <td>Monitors Temperature & Humidity levels.</td>
    </tr>
    <tr>
      <td>CO2 Sensors<br>(co2bj)</td>
      <td>CO2 Detector</td>
      <td>'59s19z5m'</td>
      <td>Measures CO2 concentrations.</td>
    </tr>
    <tr>
      <td>Luminance sensors<br>(ldcg)</td>
      <td>RV CO And Propane Gas Alarm</td>
      <td>'poaanotz'</td>
      <td>Measures CO and Propane concentrations.</td>
    </tr>
    <tr>
      <td>Smart Locks<br>(ms)</td>
      <td>Smart Lock</td>
      <td>'ludzroix', 'isk2p555'</td>
      <td>Allows lock/unlock control and status monitoring.</td>
    </tr>
    <tr>
      <td rowspan="3">Smart Locks<br>(jtmspro)</td>
      <td>Raykube A1 Ultra / A1 Pro Max / CTL20H SmartLock / HL Knob-2 / MYPIN HS0358 / j3n6jw2y Smart Lock / EC-LOCK (BAFUWEIY) / Evanshow Smart Lock / K5 Smart Key Box</td>
      <td>'rlyxv7pe', 'hc7n0urm', 'y2yaegze', 'ikphogdj', 'c6hfl8bt', 'j3n6jw2y', 'vsf3sqif', 'n1qxwwic', 'qymgyczo', '2ufqcqqi'</td>
      <td>Allows lock/unlock control and status monitoring.</td>
    </tr>
    <tr>
      <td>Smart Lock (rppmvevx)</td>
      <td>'rppmvevx'</td>
      <td>Enhanced tracking of fingerprint/keypad/NFC unlocks, security alarm sensor, volume, and dynamic password generation.</td>
    </tr>
    <tr>
      <td>HTMCKM5 B5</td>
      <td>'nglqaett'</td>
      <td>Supports remote unlock, lock status monitoring, battery state, beep volume, and auto-lock settings.</td>
    </tr>
    <tr>
      <td>Climate<br>(wk)</td>
      <td>Thermostatic Radiator Valve</td>
      <td>'drlajpqc', 'nhj2j7su'</td>
      <td>Controls and regulates radiator heating.</td>
    </tr>
    <tr>
      <td>Smart Water Bottle<br>(znhsb)</td>
      <td>Smart Water Bottle</td>
      <td>'cdlandip'</td>
      <td>Monitors water intake and temperature.</td>
    </tr>
    <tr>
      <td rowspan="2">Irrigation Computer<br>(ggq)</td>
      <td>Irrigation Computer</td>
      <td>'6pahkcau'</td>
      <td>Automates and schedules garden or lawn watering.</td>
    </tr>
    <tr>
      <td>Hoselink Dual-Outlet Tap Timer</td>
      <td>'qycalacn'</td>
      <td>Two independent outlets: switches, countdowns, normal/cyclic schedules, weather delays, and usage/battery/status/fault sensors. See the <a href="docs/hoselink-tap-timer.md#watering-schedules">schedule actions guide</a>.</td>
    </tr>
    <tr>
      <td>Relay Switch<br>(tdq)</td>
      <td>Relay Switch</td>
      <td>'dfs6sn0hbmfqqu3v'</td>
      <td>Local BLE control for relay switches, channel toggles, inching/timer parameters, and backlight configurations.</td>
    </tr>
  </tbody>
</table>

---

## 🔑 Services

### `tuya_local_ble.get_dynamic_password`

Generates a dynamic 5-minute temporary password (OTP) for supported smart locks using the Tuya Cloud API.

#### Example Call:
```yaml
service: tuya_local_ble.get_dynamic_password
data:
  device_id: "eb3137w0ypatrz0b"
  notify: true
```

### `tuya_local_ble.request_status`

Connects to the Tuya BLE device and queries latest datapoint values.

---

## 🛡️ License

Based on the [Tuya-BLE](https://github.com/ShonP40/Tuya-BLE) component with custom enhancements for locks and relays.
