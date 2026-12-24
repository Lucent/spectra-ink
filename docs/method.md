# How the rendering works

Errors here are modeled, not measured on the panel: the dots are blurred the way an eye would at a given distance, and the remaining difference from the target is reported as brightness / color error. Lower is better.

## Fast path

Every color is mapped into what the inks can mix, protecting hue first, then chroma, then lightness, and dithered by serpentine Floyd–Steinberg in linear light with the nearest ink chosen in OKLab. On photographed charts it had about half the hue error and half the grey cast of the panel's own dithering.

## Art path (`art.py`)

1. **Fit.** Every pixel starts as a mix of the six inks, so whatever comes out is printable. Gradient descent moves the mixes until the picture matches the original in VGG16 features, local contrast at five scales, and hue. A penalty on brightness spread within a mix steers it to tones the inks can hold smoothly (the idea of choosing the least grainy of several equivalent recipes, Morovič 2012). VGG runs in tiles on a grid that moves every step, which bounds memory and leaves no seams.
2. **Anneal.** All 3.7 million dots are resampled together, 260 times, with a falling temperature. The energy is the error left after exponential eye filters (Näsänen for brightness, Mullen for color) blended over 0.5, 0.8 and 1.6 m. Dots are updated on an 8-pixel lattice, so each step is one FFT convolution.
3. **Polish.** Direct binary search tries changing each dot, or swapping it with a neighbor, and keeps what helps.

Both dot stages weight brightness error by `wy=4` and charge extra for a dot far from its target's brightness (`speck`), which removes lone white dots in blue.

Great Wave, dots against the target they aim for, at 0.8 m: plain dithering 1.23 / 0.90, art path 0.48 / 0.47. At 0.5 m: 2.94 / 1.71 and 2.53 / 2.23, so less grain but more color speckle up close.

Against the original picture (OKLab, 0.8 m): lightness error 0.0144 → 0.0135, edge match 0.989 → 0.998, color error 0.0052 → 0.0057. The gain is finer grain and cleaner edges, not more accurate average color.

64 steps and 120 sweeps come within a few percent of 160 and 260 on all of these; the Arc uses the short setting.

## Rules for flat color and text

- Visible grain is brightness difference between neighboring dots. White and yellow are light; red, green, blue and black are dark. Mixes within a group look solid: cream, magenta, purple, steel blue. Dark dots on white look pixelated; orange is the exception that still looks good.
- For flat tints a regular 4 × 4 grid scores as well as or better than optimized dots.
- No clear outline around text: it shows as a halo.
- Text: fonts with hand-made pixel hinting (Tahoma, Verdana, Arial), drawn without smoothing, beat shrinking a large rendering. Use solid ink, white on the dark group.

## What did not work

- Greedy search alone with a strong brightness weight (`wy=16`, Agar's value of 4 on the frequency response, squared): smoothest, but colors near the edge of the gamut drift.
- Holding color to the fast path's mapping: pale teal went lavender. The fit now aims at the original's hue.
- Scoring only a random quarter of the picture per fit step, with or without remembered gradients: faster, but it settles in a worse place. Fewer full steps are better.
- float16 for VGG: small gradients round to zero. Use bfloat16.
- Going below ink codes: the refresh waveforms are in Samsung's firmware, which only installs Samsung-signed apps.

## Speed, 2560 × 1440

| | 160 steps, 260 sweeps | 64 steps, 120 sweeps |
|---|---|---|
| RTX 4090 | 73 s | 39 s |
| Arc A310, 4 GB | 19 min | about 9 min (estimated) |

## Sources

- Agar & Allebach 2005, *Model-based color halftoning using direct binary search*, `10.1109/tip.2005.859380`: color space, eye filters, brightness weight, search.
- Morovič, Morovič & Arnabat 2012, *HANS: Controlling Ink-Jet Print Attributes Via Neugebauer Primary Area Coverages*, `10.1109/tip.2011.2164418`: equivalent recipes, choose by print attribute.
- Morovič et al. 2017, *Direct Pattern Control Halftoning of Neugebauer Primaries*, `10.1109/tip.2017.2713939`: one threshold matrix for all inks. Not used.
- Baqai & Allebach 2003, *Halftoning via direct binary search using analytical and stochastic printer models*, `10.1109/tip.2002.806244`: measured dot interaction. Not built yet.
- [US5991438](https://patents.google.com/patent/US5991438), HP: minimum brightness variation, the light and dark group rule.
- [US12249291](https://patents.google.com/patent/US12249291), E Ink: ink bleed shifts the color of dot patterns; clustering lowers it.
- `dbs.c` was written after reading the MIT-licensed [epaper-dithering](https://github.com/OpenDisplay/epaper-dithering).
