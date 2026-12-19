"""Chrome workflow shared by the isolated verifier and live server smoke test."""
import os
import re

from playwright.sync_api import sync_playwright, expect

from fretline.paths import SESSION_DIR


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
    for source, suffix in (("listenStem", "/sw/guitar"), ("listenMix", "/mix")):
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
    # This synthetic riff is very quiet in SW's guitar estimate. Check both
    # channels against the actual level reported for the selected instrument.
    peak = np.max(np.abs(stem), axis=0)
    assert np.all((peak > 0) & (peak < 1)), f"Silent or clipped channel, peaks {peak}"
    level = 10 * np.log10(np.mean(stem ** 2))
    displayed = int(page.inner_text('[data-part="guitar"] small').split()[0])
    assert abs(level - displayed) < 1, (level, displayed)
    assert not np.allclose(stem, original, atol=.0001), "Guitar WAV returned the full mix"
    print("Downloaded stereo guitar WAV", stem.shape, rate, "Hz", displayed, "dBFS")


def check_export(page, text):
    assert "mix - BS-RoFormer - All guitars - Left" in text.splitlines()[0]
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
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.set_default_timeout(25000)
    try:
        page.goto(url)
        expect(page.locator("#parts")).to_be_visible(timeout=180000)
        if page.inner_text("#title") == "Saved song":
            expect(page.locator('[data-model="mega"]')).to_have_attribute("aria-pressed","true")
            page.click('[data-model="sw"]')
            page.click('[data-part="guitar"]')
            page.click("#play")
            page.wait_for_function("document.querySelector('audio').currentTime>.3")
            page.click('[data-model="mega"]')
            page.click('[data-part="electric-guitar"]')
            page.wait_for_function("document.querySelector('audio').currentTime>.6")
            assert page.locator("audio").get_attribute("src").endswith("/mega/electric-guitar")
            page.click("#play")
            page.screenshot(path=output / "detail.png",full_page=True)
            expect(page.locator("#keyEstimate")).to_contain_text("Estimated key")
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
            page.click('[data-model="demucs"]')
            page.click('[data-part="lead"]')
            page.click("#generate")
            expect(page.locator("#export")).to_be_enabled(timeout=60000)
            page.select_option("#filter",value="0")
            expect(page.locator("#export")).to_be_enabled()
            page.click("#reset")
        expect(page.locator("#export")).to_be_enabled()
        expect(page.locator("#title")).to_have_text("Night Drive")
        expect(page.locator("#notice")).to_be_hidden()
        check_opening(page)
        page.screenshot(path=output / "studio.png",full_page=True)
        page.click("#youtube")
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
        expect(page.locator("#export")).to_be_disabled()
        expect(page.locator(".fret")).to_have_count(0)
        page.click("#split")
        expect(page.locator("#generate")).to_be_enabled(timeout=180000)
        expect(page.locator("#notice")).to_be_hidden()
        page.click('[data-part="rhythm"]')
        expect(page.locator("#stem")).to_have_attribute("href",page.locator("audio").get_attribute("src"))
        assert page.locator("audio").get_attribute("src").endswith("/rhythm")
        page.click('[data-part="drums"]')
        expect(page.locator("#generate")).to_be_disabled()
        page.click('[data-part="guitar"]')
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
        page.screenshot(path=output / "mobile.png",full_page=True)
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
        page.uncheck("#showNotes")
        assert not page.locator(".pitch").count()
        assert frets.count() == len(labels)
        page.select_option("#tuning", label="E Standard")
        page.click("#minus")
        page.click("#reset")
        expect(page.locator("#title")).to_have_text("Night Drive")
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
