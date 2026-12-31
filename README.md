# Spectra Ink

Drives Samsung EMDX color e-paper (EM32DX, 32", 1440 × 2560) without Samsung's cloud or app, and makes pictures look as good as six inks allow. Send a photo, a painting or a web page over HTTP; the server turns it into pure ink dots, tells the panel to fetch it, and holds the newest picture for a panel that is asleep.

![The Great Wave: original, plain dithering, this renderer (simulated at 0.8 m)](examples/great-wave.jpg)

## Console

`http://SERVER:8086/` shows every display: its picture, battery and time left, sleep mode, and next wake. Send it a file (JPEG, PNG, SVG, WebP, GIF, HEIC) or a web address, vertical or horizontal, with a preview in the display's own inks. A web page can keep itself up to date.

| Mode | Battery | New pictures |
|---|---|---|
| Always on | most; for USB power | in seconds |
| Light sleep | about 1.5 % an hour on another owner's panel | after a Wake-on-LAN |
| Deep sleep, timed wakes | about 1.6 % a wake on another owner's panel; a panel that stays on Wi-Fi 25 minutes after a wake is put back to sleep | at the next wake: every 1 to 24 hours, through a time you pick |

Time left is measured from the display's own readings once it has dropped 2 % on battery in the current mode; before that it is a published figure or blank. Each display has its own page (`/#ID`): battery charts with the times it was plugged in, charge used per day, every run on battery and on power with its rate, all the panel's options, every reply it gives, and a log of every reading, loss of contact and picture sent (`/api/story/ID`, `/api/report/ID`, `/api/events/ID`). A display on *Always on* that stops answering gets a wake signal every 30 minutes.

## Send from a script

```sh
curl --data-binary @photo.jpg 'http://SERVER:8086/show?panel=ID'                          # seconds
curl --data-binary @art.jpg 'http://SERVER:8086/show?panel=ID&landscape=1&quality=best'   # minutes; every dot placed by the art renderer
curl -X POST 'http://SERVER:8086/page?panel=ID&url=http://…'                              # web page
curl http://SERVER:8086/status
```

| Option | Meaning |
|---|---|
| `landscape=1`, `2` | panel hung sideways: portrait top on the left, on the right |
| `fit=contain` | pad with white instead of cropping to fill |
| `zoom=1.5` | web pages: device pixel ratio, 0.5 to 4. Everything gets larger and stays sharp |
| `chroma=1.2` | richer color (fast path only) |
| `quality=best` | art renderer. Not for text, charts or flat color: a regular grid is better there |

`/preview/ID.png` simulates the look. Pixels already in a pure ink code (`000000 FFFFFF FF0000 FFFF00 00FF00 0000FF`) at the panel's size pass through the fast path untouched, so finished artwork can be sent as is. Only the networks in `ALLOW` may use the console.

## Pages made for the panel

The browser draws type in whole dots: no smoothing, hinting on (`spectra_ink/fonts.conf`). Gray or colored lettering, near-black and near-white become solid ink. With `quality=best` solid ink is left alone, so one page can hold sharp type and art-rendered pictures.

- Lay out at 1440 × 2560, or 2560 × 1440 turned, `zoom` 1. Color flat areas in the six ink codes above; `#00FF00` is teal.
- Use fonts hinted for old screens: Georgia, Verdana, Times New Roman, Trebuchet, Arial, Courier New, DejaVu, Liberation. Whole pixel sizes. 14 px is readable up close. Most newer fonts, Inter included, have weak hinting and come out uneven.
- Strokes jump from one dot to two near 17 px (Georgia, Times), so 14 and 16 look light and 18 looks bold.
- Put lettering in the page, not in pictures.

## Run

```sh
cp .env.example .env      # set the addresses for your network
docker compose up -d --build
```

| `.env` | |
|---|---|
| `BASE_URL` | the server's address as the displays reach it |
| `ALLOW` | networks that may use the console |
| `SCAN` | networks the displays are on |
| `SAMSUNG_EINK` | PIN for displays that have none of their own saved |
| `LISTEN` | port, or address and port; 8086 |
| `HOSTS` | other names the console is opened under |
| `TZ` | time zone for timed wakes |
| `COMPOSE_PROFILES=art`, `ART_URL` | turn on the art renderer |
| `ART_DEVICE`, `ART_ARGS`, `ART_CPUS` | its GPU, settings and CPU limit |

`server` is small and runs alone. The art renderer is optional: about 8 GB, because it carries PyTorch and Intel's compute runtime, for an Intel GPU used only while rendering. A refused PIN stops all contact with that display until a new PIN is entered, because it locks after five wrong tries.

Without the container, `python -m spectra_ink.art IN OUT.png --box 0,0.06,1,0.897` uses CUDA, Intel or the CPU, whichever it finds; it needs torch, torchvision, numpy, pillow and a C compiler. Tests: `python -m unittest discover -s tests`.

## Add displays

Set each one up once in Samsung's app, on a network that can reach the server, with content source *Mobile*. Press its power button and choose *Find displays* in the console. There is no limit on how many. Their names, PINs and schedules are saved in the data volume.

## Inside

| | |
|---|---|
| `spectra_ink/inks.py`, `fs.c` | measured inks, gamut mapping, fast dithering, flat two-ink mixes |
| `spectra_ink/art.py`, `dbs.c` | the art renderer |
| `spectra_ink/server.py`, `console.html`, `worker.py` | HTTP server, its page, GPU worker |
| `spectra_ink/panels.py` | per-display state, wake schedule, battery outlook |
| `spectra_ink/mdc.py` | panel control protocol |
| `tools/` | calibration charts; a periodic table in flat ink mixes |
| [docs/method.md](docs/method.md) | how the rendering works, what was tried, papers |
| [docs/panel.md](docs/panel.md) | the panel: inks, protocol, traps |

## Open

- Ink bleed between neighboring dots is not modeled. It needs close-up photos of a dot test chart on the real panel (Baqai 2003 measures all neighborhoods).
- Light and deep sleep are built from other owners' findings and tested against a fake panel only, not yet on a real one.

## License

GPL-3.0. See [LICENSE](LICENSE).
