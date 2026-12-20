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

window.watchPlayback = () => {
    window.checkClicks = true;
    const audio = document.querySelector('audio');
    const m = window.playbackMetrics = {waiting: 0};
    let action, waiting;
    function finishWait() {
        if (waiting !== undefined) m.waiting += performance.now() - waiting;
        waiting = undefined;
    }
    // Mark the click before Fretline's handler runs. Playwright's action
    // checks, scrolling and network round trips stay outside each interval.
    m.arm = event => {
        m.result = null;
        document.addEventListener('click', () => {
            finishWait();
            action = {event, start: performance.now(), from: audio.currentTime};
        }, {capture: true, once: true});
    };
    audio.addEventListener('waiting', () => {
        if (!action && !audio.paused && !audio.seeking) waiting ??= performance.now();
    });
    for (const event of ['playing', 'pause', 'seeked']) {
        audio.addEventListener(event, () => {
            finishWait();
            if (action?.event !== event || audio.seeking || audio.currentSrc !== audio.src) return;
            m.result = {ms: performance.now() - action.start,
                        from: action.from, to: audio.currentTime, src: audio.currentSrc};
            action = null;
        });
    }
};

window.alignment = async (beats = 5) => {
    clearInterval(probe.timer);
    probe.song.gain.value = 1;
    const response = await fetch(document.querySelector('audio').currentSrc);
    if (!response.ok) throw Error('Could not retrieve reference mix');
    const mix = await probe.decodeAudioData(await response.arrayBuffer());
    if (mix.duration !== 16 || mix.numberOfChannels !== 2) throw Error('Expected stereo Night Drive');
    const left = mix.getChannelData(0), right = mix.getChannelData(1);
    const length = Math.round(.012 * mix.sampleRate);
    // Identify each picked attack by normalized cross-correlation against
    // the decoded mix on the same sample clock as the rendered click.
    return probe.passages.slice(0, beats).map((signal, beat) => {
        const start = Math.round(beat * mix.sampleRate / 2);
        const attack = new Float64Array(length);
        let energy = 0;
        for (let j = 0; j < length; j++) {
            attack[j] = (left[start + j] + right[start + j]) / 2;
            energy += attack[j] ** 2;
        }
        let best = 0, offset;
        for (let i = 0; i + length <= signal.length; i++) {
            let power = 0, dot = 0;
            for (let j = 0; j < length; j++) {
                power += signal[i + j] ** 2;
                dot += signal[i + j] * attack[j];
            }
            const score = dot / Math.sqrt(Math.max(power, 1e-10) * energy);
            if (score > best) {
                best = score;
                offset = 1000 * Math.abs(i - signal.length / 2) / mix.sampleRate;
            }
        }
        if (best < .65 || offset >= 25) throw Error('Click missed beat ' + beat + ' by ' + offset + ' ms');
        return offset;
    });
};
