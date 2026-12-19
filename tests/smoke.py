"""Optional browser integration test against the running local server."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

from fretline.paths import SESSION_DIR

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 990})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: print(m.text) if m.type=="error" else None)
    page.set_default_timeout(25000)
    page.goto("http://127.0.0.1:" + str(int(os.environ.get("FRETLINE_TEST_PORT", "7861"))))
    try:
        expect(page.locator("#parts")).to_be_visible()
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
            page.screenshot(path=SESSION_DIR / "detail.png", full_page=True)
            expect(page.locator("#keyEstimate")).to_contain_text("Estimated key")
            page.click('[data-part="left"]')
            expect(page.locator("#detector")).to_have_value("melody")
            page.select_option("#tuning", label="Drop C")
            page.click("#generate")
            expect(page.locator("#export")).to_be_enabled(timeout=90000)
            print("Left", page.inner_text("#keyEstimate"), page.inner_text("#agreement"))
            expect(page.locator("#agreement")).to_contain_text("in scale")
            page.locator(".sheet").screenshot(path=SESSION_DIR / "review.png")
            page.locator(".settings").screenshot(path=SESSION_DIR / "settings.png")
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
        page.screenshot(path=SESSION_DIR / "studio.png")
        page.click("#youtube")
        page.fill("#link", "https://www.youtube.com/playlist?list=example")
        page.click("#linkForm button[type=submit]")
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
        page.set_input_files("#file", SESSION_DIR / "demo" / "mix.wav")
        page.click("#split")
        expect(page.locator("#generate")).to_be_enabled(timeout=90000)
        page.click('[data-part="rhythm"]')
        expect(page.locator("#stem")).to_have_attribute("href",page.locator("audio").get_attribute("src"))
        assert page.locator("audio").get_attribute("src").endswith("/rhythm")
        page.click('[data-part="drums"]')
        expect(page.locator("#generate")).to_be_disabled()
        page.click('[data-part="guitar"]')
        page.select_option("#tuning", label="Hot Mulligan")
        page.click("#generate")
        expect(page.locator("#export")).to_be_enabled()
        print("Retuned",page.inner_text("#count"))
        page.click("#plus")
        page.select_option("#channel",value="0")
        page.select_option("#strings select:first-child", value="38")
        page.click("#generate")
        expect(page.locator("#export")).to_be_enabled()
        with page.expect_download() as dl:
            page.click("#export")
        text=Path(dl.value.path()).read_text()
        print(text[:360])
        assert "D2 G#2 B2 F#3 B3 Eb4" in text and "Capo 1" in text
        page.set_viewport_size({"width":390,"height":844})
        page.screenshot(path=SESSION_DIR / "mobile.png", full_page=True)
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
        page.click("#reset")
        expect(page.locator("#export")).to_be_enabled()
        assert not errors, errors
        print("Browser test passed")
    finally:
        if errors:
            print(ascii(errors))
        page.screenshot(path=SESSION_DIR / "check.png", full_page=True)
        browser.close()
