# Security and privacy notes

## What is intentionally not in this repository

* Device DID, MAC address, serial number, BLE address or UUID
* `gatt_ltmk`, `device_key`, or the legacy cloud device `token`
* Xiaomi account `ssecurity`, `service_token`, `user_id`, cookies or login sessions
* MQTT host, username, password, or Home Assistant addresses
* HCI captures, bugreport archives, logs, databases or app preferences
* Mi Home APK, vendor native libraries, signing keystores or debug APKs
* Screenshots that contain any of the above

## Handling `gatt_ltmk`

`gatt_ltmk` is a long-lived 32-byte key. Treat it like a password:

* store it outside the repository, e.g. `~/.config/xiaomi-diffuser/ltmk.txt`
* `chmod 600` the file
* never paste it into an issue, log, screenshot or commit

All scripts in this repository read it from the `MIOT_LTMK_FILE` environment
variable and never write it anywhere.

## Responsible use

This project is interoperability research for devices you own or are explicitly
authorized to test. Do not use it against devices or accounts you do not control.

## Reporting

If you find a leaked credential in this repository, please open an issue that
describes the location **without** repeating the value, or contact the
maintainer privately.
