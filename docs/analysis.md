# How the audio becomes a tab

[Back to Fretline](../README.md) · [Practice guide](practice.md) · [Model terms](../THIRD_PARTY.md#models)

## Import and decode

- YouTube import uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) with [Node.js](https://github.com/yt-dlp/yt-dlp/wiki/EJS) on PATH. Regular, shortened, YouTube Music and Shorts links work. Playlist and timestamp parameters are ignored. Live streams and sign-in requests are unsupported. If a video is unavailable, use a local file. The import contacts YouTube, downloads audio into temporary storage, then uses the same local pipeline as uploads.

- FFmpeg via imageio-ffmpeg decodes to 44.1 kHz stereo WAV.

## Separate the instruments

- [MVSep Mega](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) checks 53 categories. It runs the encoder once per window and decodes up to four masks at a time. Use **Electric guitar** and **Acoustic guitar** for distinct estimates, or **Left**, **Center** and **Right** for the position within electric guitar. Other outputs can include lead and backing vocals, kick, snare, keyboards and strings. Estimates below both a song-wide power threshold and a short-term power threshold are omitted. Some outputs are quiet leakage or redundant, such as the same note in guitar and electric guitar. Do not sum the 53 categories to reconstruct a mix. Individual peaks above 0.98 are attenuated independently to prevent clipping.
- A separate frequency analysis weights each sound by channel level and phase. Left, Center and Right estimate positions within the electric guitar stem. Each position may include multiple players. Mono recordings and positions without meaningful energy may yield fewer choices.

## Detect pitches and estimate the key

- Chords uses [Spotify Basic Pitch](https://github.com/spotify/basic-pitch) on CPU with overlapping ONNX windows. On guitar stems, a [small guitar model](guitar-model.md) also checks how each pitch and its harmonics change during a strum. Choose **All detections** to include quiet chord tones and possible re-picks. **Balanced** is the default on imports and helps remove extra notes.
- Single line combines the bundled torchcrepe full model with harmonic evidence every 10 ms. A sequence search balances changes of pitch against sustained notes and silence. The detector can jump between guitarists when both are loud. Events are cached separately for each detector, stem and channel.
- The key estimator aggregates spectral peaks into twelve pitch classes, normalizes each time slice and compares the full recording with major and minor profiles in each key. A close second is displayed for tentative estimates. Weak or ambiguous evidence may produce no estimate.

## Choose strings and frets

- A beam search groups near-simultaneous attacks and selects positions up to physical fret 24. It penalizes large stretches, hand movement and interrupted sustained notes. It reports notes it cannot place. Equivalent fingerings may differ from the player's actual positions.
- The score is a draft. Listen for missed attacks, extra notes, bends and overlapping parts. There is no guarantee of recovering individual studio takes. There is no technique labeling, beat quantization or in-app note editor yet. The text export can be edited externally.

## Local files and sessions

- If a local saved song exists in `.session/current`, Fretline loads it on startup. Saved audio, separated stems and downloaded separation weights are excluded from Git. New imports remain temporary.
- Audio is processed locally. Downloaded model weights live under `.models`. The server keeps decoded audio in `.session` while you work. Loading another song releases the previous track. Temporary files can remain after a forced shutdown. Closing a browser tab does not shut down the server. This is a single-user local development server.

## Implementation notes

The Basic Pitch wheel supplies the ONNX model. The uv metadata override in `pyproject.toml` skips the wheel's Python dependencies, including TensorFlow. Fretline runs the model with ONNX Runtime.

To update the YouTube downloader, run `uv lock --upgrade-package yt-dlp`, then repeat your sync command. See the [initial research](research.md) for experiments and alternative model choices.
