# The panel

Samsung EM32DX. Firmware S-RSEDWWC-1130.7 (July 2026) was the newest on Samsung's support pages in December 2026; pages differ by region, and some list older builds. What `spectra_ink/` relies on is tested here; the rest is from other people's panels.

## Screen

Send exactly 1440×2560 portrait. Active area 391.68 × 696.32 mm, pixel 0.272 mm, 93 ppi.

E Ink Spectra 6: each pixel is one of black, white, red, yellow, green, blue. Any other size is scaled, which ruins dithering and text. Landscape = rotate before sending.

- Pure ink values (`000000 FFFFFF FF0000 FFFF00 00FF00 0000FF`) are shown pixel for pixel; every other color is dithered by the panel.
- Inks relative to panel white: black `34253C`, white `E7E7E7`, red `B01518`, yellow `F9D90B`, green `487879`, blue `225CB2`. Black is purple and green is teal, so black+white greys look purple; mix greys from red+green+white.
- Panel white is about half as bright as paper under 2700 K, 92 CRI lamps.

## Battery

Removable 4600 mAh Li-ion under the rear cover; voltage TBD (on its label). About 10 W during a refresh, per Samsung.

- Deep sleep is a full shutdown: Wi-Fi off, and each wake is a cold boot. Only the wake clock and the power button work.
- A wake costs about 1.25-1.5 % (another owner, custom app, awake 3-4 min), nearly the same whether or not the picture changes. The refresh is the small part.
- Samsung's firmware downloads (USB `.msd`, network `.bem`) are encrypted end to end, so they show nothing about sleep; measure the panel instead.
- Wi-Fi left up costs 1.5-1.7 %/h. The panel can stay up by itself after a change, so check that it left the network.
- The daily panel cleaning also wakes it and can't be turned off, only moved. Put it about 10 minutes before the picture change; at night it often made the panel miss the change.

## Control

- MDC on TCP 1515: `MDCSTART<<TLS>>` → TLS → PIN. One session at a time, ≥300 ms between commands. We send a manifest URL; the panel then downloads the manifest and PNG from us, so it needs a path from its network to the server's `BASE_URL`.
- Content source must be Phone/mobile or pushed images are accepted and not shown.
- Wake-on-LAN needs network standby on (~1.5 %/h battery). Standby off = invisible until the power button, a playlist change, or power.
- The panel runs a multi-image playlist by itself in deep sleep and comes online briefly after each change. Resend the playlist at every change; leave it alone ±15 min around a change and the daily panel cleaning.
- The panel caches pictures by file id: resend one and it fetches only the manifest.
- Use the Vivid picture mode.
- Battery reply (`0x1B 73`): `73`, charging, present, healthy, %, unknown (2 on USB), source (0 battery, 1 AC, 2 USB, 3 wireless). The charging byte reads 0 while charging on USB; trust the level.
- The level shown is about 1.08 × the battery gauge (factory item 32), capped at 100, so it reads 100 % until the gauge falls below about 93 %. Judge drain by the gauge.
- Factory menu: large frame `D2`, data `10` + ASCII `item:1:1:0` reads. **A 2 in the second field sets or runs the item, and item 2 is Factory Reset.** `0:1:2:0` lists them. 20 watchdog count, 21 screen refresh count, 33 battery charging limit (off/on, level TBD). 31 *Cycle count* and 32 *SOH* are mislabeled: both give the battery gauge and move as it charges.
- `0xA7` reads and sets the panel's clock, which another owner found runs ~1.2 % fast in deep sleep.
- Samsung's app also sends `ScheduleContent`: one block per daily `start_time`, run by the panel's own clock. Untried; if it wakes from deep sleep it replaces our timed playlist.

Code to borrow: `nathanapples/unsung` (HA, Python MDC client), `a-elkaim/emdx-controller` (Rust CLI), `beastyrabbit/emdx-photo-frame` (playlist, dithering; `docs/findings.md`).
