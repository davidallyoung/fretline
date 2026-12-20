"""Chrome workflow shared by the isolated verifier and live server smoke test."""
import os
import re

from playwright.sync_api import sync_playwright, expect

from fretline.paths import SESSION_DIR


# Tap the rendered music before muting it, so we can compare the two signals
# on the same clock even when the browser is stretching the song.
AUDIO_PROBE = """
window.AudioContext = class extends AudioContext {
    constructor() {
        super();
        this.output = this.createAnalyser();
        this.output.fftSize = 8192;
        this.output.connect(super.destination);
        this.song = this.createGain();
        this.music = this.createAnalyser();
        this.music.fftSize = 16384;
        window.probe = this;
        if (window.checkClicks) this.listen();
    }
    get destination() { return this.output; }
    createMediaElementSource(audio) {
        return super.createMediaElementSource(audio).connect(this.music).connect(this.song);
    }
    resetClicks() {
        // The analyser retains a window of samples from the preceding passage.
        this.since = this.currentTime;
        this.clicks = [];
        this.passages = [];
    }
    listen() {
        this.song.gain.value = 0;
        this.resetClicks();
        const samples = new Float32Array(this.output.fftSize);
        const rendered = new Float32Array(this.music.fftSize);
        this.timer = setInterval(() => {
            this.output.getFloatTimeDomainData(samples);
            const start = this.currentTime - samples.length / this.sampleRate;
            for (let i = 0; i < samples.length; i++) {
                const peak = Math.abs(samples[i]);
                if (peak < .01) continue;
                const time = start + i / this.sampleRate;
                if (time < this.since) continue;
                const last = this.clicks.at(-1);
                if (!last || time > last.time + .1) this.clicks.push({time, peak});
                else last.peak = Math.max(last.peak, peak);
            }
            const last = this.clicks.at(-1);
            if (!last || this.passages.length >= this.clicks.length) return;
            const age = this.currentTime - last.time;
            if (age < .085) return;
            this.music.getFloatTimeDomainData(rendered);
            const offset = rendered.length - Math.round(age*this.sampleRate);
            const radius = Math.round(.08*this.sampleRate);
            this.passages.push(Array.from(rendered.slice(offset-radius, offset+radius)));
        }, 40);
    }
};
"""


def check_alignment(page, mix):
    import numpy as np
    import soundfile as sf
    from scipy.signal import correlate, resample_poly

    rate, passages = page.evaluate("[probe.sampleRate, probe.passages]")
    reference, sr = sf.read(mix)
    reference = resample_poly(reference.mean(axis=1), rate, sr)
    # The demo attacks every 500 ms. Match the waveform around the clicks,
    # including those after pause and resume at half speed.
    assert len(passages) == 7, len(passages)
    for i, samples in enumerate(passages):
        start = round(i * rate / 2)
        attack = reference[start:start+round(.012*rate)]
        signal = np.array(samples)
        power = correlate(signal**2, np.ones(len(attack)), mode="valid")
        match = correlate(signal, attack, mode="valid") / np.sqrt(np.maximum(power, 1e-10) * sum(attack**2))
        delta = (match.argmax() - len(signal)//2) / rate
        assert match.max() > .65 and abs(delta) < .025, (i, delta, match.max())


def check_click_volume(page, output, regular_peak, accent_peak):
    slider = page.get_by_role("slider", name="Click volume")
    expect(slider).to_have_value("100")
    slider.press("End")
    expect(page.locator("#clickPercent")).to_have_text("200%")
    page.locator(".rhythmRow").screenshot(path=output / "click-volume.png")
    page.evaluate("probe.resetClicks()")
    page.click("#play")
    page.wait_for_function("probe.clicks.length && probe.currentTime > probe.clicks[0].time + .045")
    slider.press("Home")
    expect(page.locator("#clickPercent")).to_have_text("0%")
    # Leave a full beat silent, then turn the click back up during playback.
    page.wait_for_function("document.querySelector('audio').currentTime > 2.16")
    slider.press("PageUp")
    expect(slider).to_have_value("20")
    page.wait_for_function("document.querySelector('audio').currentTime > 2.6")
    page.click("#play")
    clicks = page.evaluate("probe.clicks")
    assert len(clicks) == 2, clicks
    assert abs(clicks[0]["peak"] / regular_peak - 2) < .05, clicks
    assert abs(clicks[1]["peak"] / accent_peak - .2) < .02, clicks
    expect(page.get_by_role("slider", name="Track volume")).to_have_value("80")
    print("Measured 200%, silent and 20% clicks with unchanged track volume")


def check_track_volume(page, output, regular_peak):
    track = page.get_by_role("slider", name="Track volume")
    click = page.get_by_role("slider", name="Click volume")
    track.press("Home")
    page.click("#restart")
    # Restore the full signal path. At zero track volume only clicks should reach the output.
    page.evaluate("probe.song.gain.value = 1; probe.resetClicks()")
    page.click("#play")
    page.wait_for_function("document.querySelector('audio').currentTime > .55")
    page.click("#mute")
    page.wait_for_function("document.querySelector('audio').currentTime > .99")
    page.click("#mute")
    page.wait_for_function("document.querySelector('audio').currentTime > 1.36")
    page.click("#play")
    clicks = page.evaluate("probe.clicks")
    assert len(clicks) == 3 and abs(clicks[1]["peak"] / regular_peak - .2) < .02, clicks
    expect(track).to_have_value("0")
    expect(click).to_have_value("20")
    page.evaluate("clearInterval(probe.timer)")
    page.click("#metronome")
    track.press("PageUp")
    track.press("PageUp")
    expect(track).to_have_value("20")
    page.locator(".player").screenshot(path=output / "track-volume.png")
    page.click("#play")
    page.wait_for_function("document.querySelector('audio').currentTime > 1.8")
    # Compare the same audio samples before and after the track volume control.
    ratio = page.evaluate("""() => {
        const peak = node => {
            const samples = new Float32Array(node.fftSize);
            node.getFloatTimeDomainData(samples);
            return Math.max(...samples.slice(-8192).map(Math.abs));
        };
        return peak(probe.output) / peak(probe.music);
    }""")
    page.click("#play")
    assert abs(ratio - .2) < .02, ratio
    print("Measured click-only playback, mute all and reduced track gain", round(ratio, 2))


def check_metronome(page, output, mix):
    expect(page.locator("#rhythm")).to_contain_text("120 BPM")
    expect(page.locator("#rhythm")).to_contain_text("4/4")
    toggle = page.locator("#metronome")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.evaluate("window.checkClicks = true; window.probe?.listen()")
    page.click("#play")
    page.wait_for_function("document.querySelector('audio').currentTime > 2.15")
    page.click("#play")
    page.wait_for_timeout(550)  # Paused across the next beat.
    clicks = page.evaluate("probe.clicks")
    assert len(clicks) == 5, clicks
    for a, b in zip(clicks, clicks[1:]):
        assert abs(b["time"] - a["time"] - .5) < .06, clicks
    assert min(clicks[0]["peak"], clicks[4]["peak"]) > 1.1 * max(c["peak"] for c in clicks[1:4]), clicks
    page.select_option("#rate", ".5")
    page.click("#play")
    page.wait_for_function("document.querySelector('audio').currentTime > 3.1")
    toggle.click()
    page.wait_for_function("document.querySelector('audio').currentTime > 3.6")
    page.click("#play")
    clicks = page.evaluate("probe.clicks")
    assert len(clicks) == 7 and abs(clicks[-1]["time"] - clicks[-2]["time"] - 1) < .06, clicks
    check_alignment(page, mix)
    page.select_option("#rate", "1")
    # Exactly three beats precede this anchor at 150 BPM, including time zero.
    page.locator("audio").evaluate("el => el.currentTime = 1.2")
    page.click("#rhythm")
    page.fill("#bpm", "150")
    page.select_option("#signature", "3/4")
    page.check("#alignBeat")
    page.locator("#rhythmDialog").screenshot(path=output / "metronome.png")
    page.click("#rhythmForm button[type=submit]")
    expect(page.locator("#rhythm")).to_contain_text("150 BPM · 3/4")
    page.click("#restart")
    page.evaluate("probe.resetClicks()")
    toggle.click()
    page.click("#play")
    page.wait_for_function("document.querySelector('audio').currentTime > 1.33")
    page.click("#play")
    clicks = page.evaluate("probe.clicks")
    assert len(clicks) == 4 and abs(clicks[-1]["time"] - clicks[0]["time"] - 1.2) < .06, clicks
    assert min(clicks[0]["peak"], clicks[3]["peak"]) > 1.1 * max(c["peak"] for c in clicks[1:3]), clicks
    check_click_volume(page, output, clicks[1]["peak"], clicks[0]["peak"])
    check_track_volume(page, output, clicks[1]["peak"])
    page.click("#rhythm")
    page.click("#autoRhythm")
    expect(page.locator("#rhythm")).to_contain_text("120 BPM · 4/4")
    page.click("#restart")
    print("Measured accented 120 BPM clicks, half speed, pause, toggle off and manual 150 BPM in 3/4")


def check_unclear_rhythm(page):
    import io
    import wave

    silence = io.BytesIO()
    with wave.open(silence, "wb") as wav:
        wav.setparams((1, 2, 44100, 0, "NONE", "NONE"))
        wav.writeframes(bytes(44100 * 2 * 4))
    page.set_input_files("#file", {"name": "silence.wav", "mimeType": "audio/wav", "buffer": silence.getvalue()})
    expect(page.locator("#rhythm")).to_contain_text("Set BPM")
    expect(page.locator("#metronome")).to_be_disabled()
    page.click("#rhythm")
    page.fill("#bpm", "90")
    page.select_option("#signature", "6/8")
    page.click("#rhythmForm button[type=submit]")
    expect(page.locator("#rhythm")).to_contain_text("90 BPM · 6/8")
    page.click("#metronome")
    expect(page.locator("#metronome")).to_have_attribute("aria-pressed", "true")


def check_opening(page):
    # Night Drive opens on E3, B3, E4, G4. Allow one missed detection.
    titles = page.locator(".fret").evaluate_all("notes=>notes.map(n=>n.title)")
    attacks = [(t.split()[0], float(re.search(r"([\d.]+)s", t)[1])) for t in titles]
    matches = sum(
        any(name == pitch and abs(start - step * .25) < .08 for name, start in attacks)
        for step, pitch in enumerate(["E3", "B3", "E4", "G4"])
    )
    assert matches >= 3, f"Night Drive opening did not match: {attacks[:6]}"
    print(f"Matched {matches}/4 opening pitches within 80 ms")


def check_neck_position(page, output):
    frets = page.locator(".fret")
    original = frets.all_text_contents()
    opening = frets.evaluate_all("els=>els.slice(0,4).map(el=>el.title)")
    frets.first.click()
    page.select_option("#position", "7")
    expect(page.locator("#export")).to_be_enabled()
    expect(page.locator("#position")).to_have_value("7")
    assert frets.evaluate_all("els=>els.slice(0,4).map(el=>el.title)") == opening
    assert frets.all_text_contents()[:4] != original[:4]
    frets.nth(8).click()
    page.select_option("#position", "auto")
    expect(page.locator("#export")).to_be_enabled()
    expect(page.locator("#changes button[aria-label]")).to_have_count(2)
    page.locator("#changes button").first.click()
    expect(page.locator("#position")).to_have_value("7")
    page.locator(".sheet").screenshot(path=output / "neck.png")
    viewport = page.viewport_size
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator(".sheet").screenshot(path=output / "neck-mobile.png")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.locator("#changes button[aria-label]").last.click()
    expect(page.locator("#export")).to_be_enabled()
    page.locator("#changes button[aria-label]").click()
    expect(page.locator("#position")).to_have_value("auto")
    assert frets.all_text_contents() == original
    page.set_viewport_size(viewport)
    page.click("#restart")


def check_playback(page):
    audio = page.locator("audio")
    frets = page.locator(".fret")
    note = frets.nth(frets.count() // 2)
    onset = float(re.search(r"([\d.]+)s", note.get_attribute("title"))[1])
    note.click()
    page.wait_for_function("t => Math.abs(document.querySelector('audio').currentTime-t)<.01", arg=onset)
    delta = note.evaluate("""note => {
        const center = el => el.getBoundingClientRect().left + el.getBoundingClientRect().width/2;
        return Math.abs(center(note) - center(document.querySelector('.cursor')));
    }""")
    assert delta < 1, f"Cursor missed the selected fret by {delta}px"
    page.click("#listenTab")
    expect(audio).to_have_attribute("src", re.compile("^blob:"))
    page.wait_for_function("document.querySelector('audio').readyState>=2")
    assert abs(audio.evaluate("el=>el.currentTime") - onset) < .01
    page.click("#tabPlay")
    for source, suffix in (("listenStem", "/mega/keys"), ("listenMix", "/mix")):
        page.wait_for_function("t=>document.querySelector('audio').currentTime>t+.25", arg=onset)
        onset = audio.evaluate("el=>el.currentTime")
        page.click("#" + source)
        expect(audio).to_have_attribute("src", re.compile(suffix + "$"))
    page.wait_for_function("t=>document.querySelector('audio').currentTime>t+.25", arg=onset)
    page.click("#tabPlay")


def check_wav(page, mix):
    import numpy as np
    import soundfile as sf

    with page.expect_download() as download:
        page.click("#stem")
    stem, rate = sf.read(download.value.path(), dtype="float32")
    original, original_rate = sf.read(mix, dtype="float32")
    assert rate == original_rate == 44100 and stem.shape == original.shape == (16 * rate, 2)
    peak = np.max(np.abs(stem), axis=0)
    assert np.all((peak > 0) & (peak < 1)), f"Silent or clipped channel, peaks {peak}"
    level = 10 * np.log10(np.mean(stem ** 2))
    displayed = int(page.inner_text('[data-part="keys"] small').split()[0])
    assert abs(level - displayed) < 1, (level, displayed)
    assert not np.allclose(stem, original, atol=.0001), "Keys WAV returned the full mix"
    print("Downloaded stereo Keys WAV", stem.shape, rate, "Hz", displayed, "dBFS")


def check_export(page, text):
    assert "mix - MVSep Mega - Keys - Left" in text.splitlines()[0]
    assert "D2 G#2 B2 F#3 B3 Eb4" in text and "Capo 1" in text
    rows = [line.split("|") for line in text.splitlines() if "|" in line]
    labels = ["Eb", "B", "F#", "B", "G#", "D"]
    assert rows and [row[0].strip() for row in rows] == labels * (len(rows) // 6)
    exported = [[] for _ in labels]
    for index, (_, frets, _) in enumerate(rows):
        exported[index % 6].extend(re.findall(r"\d+", frets))
    # Read each string in playing order, including across wrapped screen rows.
    rendered = page.locator(".grid").evaluate_all("""grids => {
        const strings = Array.from({length: 6}, () => []);
        const center = el => el.getBoundingClientRect().top + el.getBoundingClientRect().height / 2;
        for (const grid of grids) {
            const lines = [...grid.querySelectorAll('.line')].map(center);
            for (const fret of grid.querySelectorAll('.fret')) {
                const string = lines.findIndex(y => Math.abs(y - center(fret)) < 1);
                strings[string].push(fret.textContent);
            }
        }
        return strings;
    }""")
    count = sum(map(len, rendered))
    assert count and exported == rendered, "Downloaded frets differ from the displayed tab"
    print(f"Matched {count} displayed frets in {len(rows)//6} exported blocks")


def exercise(pw, url, mix, output):
    browser = pw.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 990})
    page.add_init_script(AUDIO_PROBE)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.set_default_timeout(25000)
    try:
        page.goto(url)
        expect(page.locator("#parts")).to_be_visible(timeout=180000)
        if page.inner_text("#title") == "Saved song":
            page.click("#mix")
            page.click("#play")
            page.wait_for_function("document.querySelector('audio').currentTime>.3")
            page.click('[data-part="electric-guitar"]')
            page.wait_for_function("document.querySelector('audio').currentTime>.6")
            assert page.locator("audio").get_attribute("src").endswith("/mega/electric-guitar")
            page.click("#play")
            page.screenshot(path=output / "detail.png",full_page=True)
            expect(page.locator("#keyEstimate")).to_contain_text("Estimated key")
            expect(page.locator("#codexUsage")).to_contain_text("Sends the full stem online")
            if page.locator(".guitarOptions").count():
                page.locator(".guitarOptions summary").click()
            page.click('[data-part="left"]')
            expect(page.locator("#detector")).to_have_value("melody")
            page.select_option("#tuning", label="Drop C")
            page.click("#generate")
            expect(page.locator("#export")).to_be_enabled(timeout=90000)
            print("Left", page.inner_text("#keyEstimate"), page.inner_text("#agreement"))
            expect(page.locator("#agreement")).to_contain_text("in scale")
            page.locator(".sheet").screenshot(path=output / "review.png")
            page.locator(".settings").screenshot(path=output / "settings.png")
            for fraction in [.01,.5,.97]:
                delta=page.evaluate("""fraction=>{
                    const notes=document.querySelectorAll('.fret');
                    const note=notes[Math.floor(fraction*notes.length)];
                    note.click();
                    const center=el=>el.getBoundingClientRect().left+el.getBoundingClientRect().width/2;
                    return Math.abs(center(note)-center(document.querySelector('.cursor')));
                }""",fraction)
                assert delta < 1, delta
            page.select_option("#keyGuide",value="off")
            assert not page.locator(".outside").count()
            page.select_option("#keyGuide",value="1")
            assert page.locator(".outside").count()
            page.select_option("#keyGuide",value="auto")
            page.evaluate("document.querySelector('.fret').click()")
            pos=page.locator('audio').evaluate("el=>el.currentTime")
            page.click("#listenTab")
            page.wait_for_function("document.querySelector('audio').readyState>=2")
            assert abs(page.locator('audio').evaluate("el=>el.currentTime")-pos)<.01
            page.click("#tabPlay")
            page.wait_for_function("t=>document.querySelector('audio').currentTime>t+.25",arg=pos)
            page.click("#listenStem")
            page.wait_for_function("t=>document.querySelector('audio').currentTime>t+.5",arg=pos)
            page.click("#tabPlay")
            page.select_option("#tuning", label="E Standard")
            page.click('[data-part="back-vocal"]')
            page.click('[data-part="electric-guitar"]')
            expect(page.locator("#detector")).to_have_value("chords")
            page.click("#generate")
            expect(page.locator("#export")).to_be_enabled(timeout=60000)
            page.select_option("#filter",value="0")
            expect(page.locator("#export")).to_be_enabled()
            page.click("#reset")
        expect(page.locator("#export")).to_be_enabled()
        expect(page.locator("#title")).to_have_text("Night Drive")
        expect(page.locator("#notice")).to_be_hidden()
        expect(page.locator("[data-model]")).to_have_count(0)
        expect(page.locator("#summary")).to_contain_text("MVSep Mega")
        expect(page.locator("#stem")).to_have_attribute("href", "/audio/demo/mega/keys")
        expect(page.locator("#codexBar")).to_be_hidden()
        check_opening(page)
        page.screenshot(path=output / "studio.png",full_page=True)
        page.click("#guide")
        expect(page.locator("#help")).to_contain_text("Copyright and responsible use")
        page.locator("#help").screenshot(path=output / "guide.png")
        page.keyboard.press("Escape")
        check_metronome(page, output, mix)
        check_neck_position(page, output)
        page.click("#youtube")
        expect(page.locator("#linkDialog")).to_contain_text("authorize the download")
        page.locator("#linkDialog").screenshot(path=output / "import.png")
        page.fill("#link", "https://www.youtube.com/playlist?list=example")
        with page.expect_response(url + "/load") as rejected:
            page.click("#linkForm button[type=submit]")
        assert rejected.value.status == 400
        errors.remove(f"400 {url}/load")
        expect(page.locator("#notice")).to_contain_text("one YouTube video")
        expect(page.locator("#export")).to_be_enabled()
        if os.environ.get("FRETLINE_TEST_YOUTUBE"):
            page.click("#youtube")
            page.fill("#link", os.environ["FRETLINE_TEST_YOUTUBE"])
            page.click("#linkForm button[type=submit]")
            expect(page.locator("#split")).to_be_visible(timeout=195000)
            expect(page.locator("#meta")).to_contain_text("YouTube")
            print("Imported", ascii(page.inner_text("#title")), page.inner_text("#length"), flush=True)
            page.click("#split")
            expect(page.locator("#generate")).to_be_enabled(timeout=180000)
            page.click("#generate")
            expect(page.locator("#export")).to_be_enabled(timeout=60000)
            print("YouTube tab", page.inner_text("#count"), flush=True)
            page.click("#reset")
            expect(page.locator("#export")).to_be_enabled()
        page.click("#play")
        page.wait_for_function("document.querySelector('audio').currentTime > .3")
        page.click("#guitar")
        page.click("#play")
        with page.expect_file_chooser() as chooser:
            page.click("#load")
        chooser.value.set_files(mix)
        expect(page.locator("#title")).to_have_text("mix")
        expect(page.locator("#rhythm")).to_contain_text("120 BPM · 4/4")
        expect(page.locator("#export")).to_be_disabled()
        expect(page.locator(".fret")).to_have_count(0)
        expect(page.locator("#split")).to_be_visible()
        page.locator(".player").screenshot(path=output / "before-split.png")
        page.click("#split")
        expect(page.locator("#generate")).to_be_enabled(timeout=180000)
        expect(page.locator("#notice")).to_be_hidden()
        expect(page.locator("#stem")).to_have_attribute("href", re.compile("/mega/keys$"))
        page.click('[data-part="bass"]')
        expect(page.locator("#stem")).to_have_attribute("href",page.locator("audio").get_attribute("src"))
        assert page.locator("audio").get_attribute("src").endswith("/mega/bass")
        page.click('[data-part="drums"]')
        expect(page.locator("#generate")).to_be_disabled()
        page.click('[data-part="keys"]')
        check_wav(page, mix)
        print("Tuning choices", ascii(page.locator("#tuning option").all_text_contents()))
        page.select_option("#tuning", label="Custom")
        for index, pitch in enumerate([37, 44, 47, 54, 59, 63]):
            page.locator("#strings select").nth(index).select_option(str(pitch))
        page.click("#generate")
        expect(page.locator("#export")).to_be_enabled()
        print("Retuned",page.inner_text("#count"))
        page.click("#plus")
        expect(page.locator("#export")).to_be_disabled()
        page.select_option("#channel",value="0")
        page.select_option("#strings select:first-child", value="38")
        page.click("#generate")
        expect(page.locator("#export")).to_be_enabled()
        with page.expect_download() as dl:
            page.click("#export")
        dl.value.save_as(output / "tab.txt")
        text = (output / "tab.txt").read_text(encoding="utf-8")
        check_export(page, text)
        check_playback(page)
        page.screenshot(path=output / "tab.png", full_page=True)
        assert "Sounding notes" not in text
        frets = page.locator(".fret")
        labels = frets.evaluate_all("els=>els.map(el=>el.title.split(' ')[0])")
        page.check("#showNotes")
        assert page.locator(".pitch:not(.unplaced)").all_text_contents() == labels
        first = page.locator(".pitch:not(.unplaced)").first
        first.click()
        expect(page.locator("#positions")).to_contain_text(labels[0] + " at ")
        expect(page.locator("#positions")).to_contain_text("(tab)")
        expect(page.locator(".pitch.hit").first).to_be_visible()
        page.locator(".sheet").screenshot(path=output / "notes.png")
        with page.expect_download() as dl:
            page.click("#export")
        dl.value.save_as(output / "notes.txt")
        annotated = (output / "notes.txt").read_text(encoding="utf-8")
        rows = annotated.split("Sounding notes")[1].splitlines()[2:]
        assert [row.split()[1] for row in rows] == page.locator(".pitch").all_text_contents()
        page.set_viewport_size({"width":390,"height":844})
        expect(page.locator("#volume")).to_be_visible()
        expect(page.locator("#volume")).to_have_value("20")
        page.locator("#volume").press("ArrowRight")
        expect(page.locator('output[for="volume"]')).to_have_text("21%")
        expect(page.locator("#metronomeVolume")).to_have_value("20")
        page.locator("#metronomeVolume").press("ArrowRight")
        expect(page.locator("#clickPercent")).to_have_text("25%")
        page.screenshot(path=output / "mobile.png",full_page=True)
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
        page.click("#rhythm")
        page.locator("#rhythmDialog").screenshot(path=output / "metronome-mobile.png")
        assert page.locator("#rhythmDialog").evaluate("el=>el.scrollWidth<=el.clientWidth")
        page.click("#cancelRhythm")
        page.uncheck("#showNotes")
        assert not page.locator(".pitch").count()
        assert frets.count() == len(labels)
        page.select_option("#tuning", label="E Standard")
        page.click("#minus")
        check_unclear_rhythm(page)
        page.click("#reset")
        expect(page.locator("#title")).to_have_text("Night Drive")
        expect(page.locator("#metronome")).to_have_attribute("aria-pressed", "false")
        expect(page.locator("#rhythm")).to_contain_text("120 BPM · 4/4")
        expect(page.locator("#export")).to_be_enabled()
        assert not errors, errors
    finally:
        if errors:
            print(ascii(errors))
        if page.locator("#notice").is_visible():
            print("Final notice:", ascii(page.inner_text("#notice")))
        page.screenshot(path=output / "check.png",full_page=True)
        browser.close()


if __name__ == "__main__":
    port = int(os.environ.get("FRETLINE_TEST_PORT", "7861"))
    with sync_playwright() as pw:
        exercise(pw, f"http://127.0.0.1:{port}", SESSION_DIR / "demo/mix.wav", SESSION_DIR)
    print("Browser test passed")
