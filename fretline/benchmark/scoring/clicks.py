"""Compare rendered click and music samples on Chrome's Web Audio clock."""
import base64

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.paths import ROOT


def measure(folder):
    from playwright.sync_api import sync_playwright
    from .auxiliary import timing

    # Short gated tones mark beats in the actual media stream. Analyze after
    # Chrome's time stretcher and before mixing the song with the click bus.
    path = folder / "beats.wav"
    markers = np.zeros(5 * SR)
    pulse = .6 * np.sin(2 * np.pi * 440 * np.arange(SR // 40) / SR)
    for i in range(0, len(markers), SR // 2):
        markers[i:i + len(pulse)] = pulse
    sf.write(path, markers, SR)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        data = base64.b64encode(path.read_bytes()).decode()
        page.set_content(f'<audio src="data:audio/wav;base64,{data}"></audio>')
        module = (ROOT / "static/metronome.js").read_text()
        page.add_script_tag(type="module", content=module + "\nwindow.createMetro = createMetronome")
        page.wait_for_function("window.createMetro && document.querySelector('audio').readyState >= 3")
        page.evaluate("""async () => {
          const audio = document.querySelector('audio');
          const ctx = new AudioContext();
          await ctx.resume();
          const silent = ctx.createGain();
          silent.gain.value = 0;
          silent.connect(ctx.destination);
          function tap() {
            const analyser = ctx.createAnalyser();
            analyser.fftSize = 8192;
            analyser.connect(silent);
            const data = new Float32Array(analyser.fftSize), times = [];
            let seen = -Infinity;
            setInterval(() => {
              analyser.getFloatTimeDomainData(data);
              const now = ctx.currentTime;
              for (let i=0; i<data.length; i++) {
                const t = now + (i-data.length)/ctx.sampleRate;
                if(t>seen && Math.abs(data[i])>.015 &&
                    (!times.length || t-times.at(-1)>.18)) times.push(t);
              }
              seen = now - 0.5/ctx.sampleRate;
            }, 30);
            return {analyser, times};
          }
          const music = tap(), click = tap();
          ctx.createMediaElementSource(audio).connect(music.analyser);
          const metro = createMetro(audio);
          metro.connect({destination:click.analyser, get currentTime(){return ctx.currentTime},
            createGain:()=>ctx.createGain(), createOscillator:()=>ctx.createOscillator()});
          metro.setGrid(Array.from({length:10}, (_,i)=>i/2), 4);
          metro.setEnabled(true);
          window.probe = {audio, music:music.times, clicks:click.times};
          await audio.play();
        }""")
        page.wait_for_function("probe.audio.currentTime > .67")
        page.evaluate("""async () => {
          const a = probe.audio;
          a.pause();
          a.playbackRate = .5;
          await new Promise(resolve => {
            a.addEventListener('seeked', resolve, {once:true});
            a.currentTime = 2.2;
          });
          await a.play();
        }""")
        page.wait_for_function("probe.audio.currentTime > 3.7")
        page.evaluate("probe.audio.pause()")
        page.wait_for_timeout(100)
        music, clicks = page.evaluate("[probe.music, probe.clicks]")
        chrome = browser.version
        browser.close()
    if len(music) != 5:
        raise ValueError(f"Expected 5 rendered marker pulses, got {len(music)}")
    return dict(metrics=timing("clicks", music, clicks), music=music, clicks=clicks, chrome=chrome)
