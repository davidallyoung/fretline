use super::{
    HOP, RATE, SIZE, STEP,
    sections::{Scene, interpolate, logistic},
    signal::*,
    spatial::Frame,
};
use std::ops::Range;

fn runs(length: usize, active: impl Fn(usize) -> bool) -> Vec<Range<usize>> {
    let mut spans = vec![];
    let mut i = 0;
    while i < length {
        if !active(i) {
            i += 1;
            continue;
        }
        let start = i;
        i += 1;
        while i < length && active(i) {
            i += 1;
        }
        spans.push(start..i);
    }
    spans
}

pub(super) fn backing(
    scene: &mut Scene,
    common: &[f32],
    solo: &mut [f32],
    full: &[f64],
    side: &[f64],
) -> Option<Vec<f32>> {
    let energy = rolling(full, 7, true);
    let width = rolling(side, 7, true);
    let minimum = 0.002 * percentile(&energy, 0.95);
    let mut lead = vec![0.; energy.len()];
    for span in runs(energy.len(), |i| {
        width[i] / (energy[i] + 1e-12) < 0.1 && energy[i] > minimum
    }) {
        if span.start > 0
            && span.len() >= 12
            && (span.end - 1..energy.len().min(span.end + 14)).any(|i| scene.high[i * STEP] > 0.8)
        {
            lead[span].fill(1.);
        }
    }
    if max(&lead) == 0. {
        return None;
    }
    let n = common.len();
    let mut transition = interpolate(&smooth(&lead, 1., true), n);
    let mut isolated = vec![0.; n];
    for span in runs(n, |i| transition[i] > 0.) {
        if span.len() > 30 * RATE
            || !persistent(
                &common[span.clone()],
                &transition[span.clone()],
                &mut isolated[span.clone()],
            )
        {
            transition[span].fill(0.);
        }
    }
    let energy = power(&isolated);
    if energy == 0. {
        return None;
    }
    let sustained = follow(scene.left, scene.right, &isolated);
    let rms = (energy / power(&transition)).sqrt();
    let mut expected = moving_energy(&sustained, None, RATE);
    let mut stereo = moving_energy(scene.left, Some(scene.right), STEP);
    for i in 0..n {
        scene.narrow[i] = scene.narrow[i].max(transition[i]);
        solo[i] = common[i] * scene.narrow[i] - isolated[i];
        let (level, _) = expected.next()?;
        let (total, side) = stereo.next()?;
        let gain = (0.7 * rms / level.max(1e-10).sqrt()).min(1.);
        let centered = logistic((0.1 - side / (total + 1e-12)) * 70.);
        isolated[i] += (sustained[i] as f64
            * gain
            * scene.high[i] as f64
            * (1. - scene.narrow[i]) as f64
            * (1. - transition[i]) as f64
            * (1. - centered)) as f32;
    }
    Some(isolated)
}

fn moving_energy<'a>(
    left: &'a [f32],
    right: Option<&'a [f32]>,
    width: usize,
) -> impl Iterator<Item = (f64, f64)> + 'a {
    let energy = move |i: usize| {
        let k = reflect(i as isize - (width / 2) as isize, left.len());
        let l = left[k] as f64;
        let r = right.map_or(0., |v| v[k] as f64);
        (
            (l * l + r * r) / width as f64,
            (l - r).powi(2) / width as f64,
        )
    };
    let mut sum = (0..width)
        .map(energy)
        .fold((0., 0.), |(a, b), (x, y)| (a + x, b + y));
    (0..left.len()).map(move |i| {
        let result = sum;
        let (a, b) = energy(i);
        let (x, y) = energy(i + width);
        sum = (sum.0 - a + x, sum.1 - b + y);
        result
    })
}

fn persistent(common: &[f32], mask: &[f32], target: &mut [f32]) -> bool {
    const LENGTH: usize = 8192;
    const LOW: usize = (70 * LENGTH).div_ceil(RATE);
    const HIGH: usize = 1200 * LENGTH / RATE;
    let phrase: Vec<_> = common.iter().zip(mask).map(|(x, m)| x * m).collect();
    let mut fft = Spectrum::new(LENGTH, true);
    let mut magnitudes = [0.; 2 * HIGH + 2];
    let mut pairs = vec![];
    let mut peak = 0f64;
    for center in (0..phrase.len() + HOP).step_by(HOP) {
        fft.read(&phrase, center as isize - (LENGTH / 2) as isize);
        fft.magnitudes(&mut magnitudes);
        let mut row = [0.; HIGH + 1];
        for k in LOW..=HIGH {
            let octave = max(&magnitudes[2 * k - 1..=2 * k + 1]);
            row[k] = (magnitudes[k] * octave).sqrt();
            peak = peak.max(row[k]);
        }
        pairs.push(row);
    }
    let (mut presence, mut fundamental) = (0, 0.);
    for k in LOW..=HIGH {
        let count = pairs.iter().filter(|row| row[k] > 0.1 * peak).count();
        if count > presence {
            presence = count;
            fundamental = k as f64;
        }
    }
    if (presence as f64) < 0.3 * phrase.len() as f64 / HOP as f64 {
        return false;
    }
    let weights: Vec<_> = (0..=LENGTH / 2)
        .map(|k| {
            let k = k as f64;
            let harmonic = (k / fundamental).round_ties_even();
            let detune = (k - harmonic * fundamental).abs() / (0.02 * k).max(2.);
            let weight = if harmonic >= 1. {
                1. / (1. + detune.powi(4))
            } else {
                0.
            };
            let attack = (k / (2.4 * fundamental)).powi(6);
            weight.max(attack / (attack + 1.))
        })
        .collect();
    for center in (0..phrase.len() + HOP).step_by(HOP) {
        let offset = center as isize - (LENGTH / 2) as isize;
        fft.read(&phrase, offset);
        for (bin, w) in fft.bins.iter_mut().zip(&weights) {
            *bin *= *w;
        }
        fft.overlap(target, offset, 1.);
    }
    normalize(target, &fft.window);
    true
}

fn normalize(samples: &mut [f32], window: &[f32]) {
    let last = samples.len().div_ceil(HOP) * HOP;
    let half = window.len() / 2;
    for (i, sample) in samples.iter_mut().enumerate() {
        let first = i.saturating_sub(half) / HOP * HOP;
        let mut norm = 0.;
        for center in (first..=last.min(i + half)).step_by(HOP) {
            if let Some(w) = window.get(i + half - center) {
                norm += (w * w) as f64;
            }
        }
        *sample /= norm as f32;
    }
}

fn follow(left: &[f32], right: &[f32], phrase: &[f32]) -> Vec<f32> {
    let mut energy = vec![0.; SIZE / 2 + 1];
    let mut delta = vec![0.; energy.len()];
    let mut fft = Spectrum::new(SIZE, false);
    for chunk in phrase.chunks_exact(SIZE) {
        fft.read(chunk, 0);
        for (e, z) in energy.iter_mut().zip(&fft.bins) {
            *e += z.norm_sqr();
        }
    }
    let mut envelope = smooth(&energy, 4., true);
    let peak = max(&envelope);
    for v in &mut envelope {
        *v = (*v / (peak + 1e-12)).powf(0.08);
    }
    const RADIUS: usize = 16;
    const SPAN: usize = RADIUS * 2 + 1;
    fft.window = hann(SIZE, true);
    let mut frames = [(); SPAN].map(|_| Frame::new());
    let kernel: Vec<_> = (0..SPAN)
        .map(|i| (-(i as f64 - RADIUS as f64).powi(2) / 32.).exp())
        .collect();
    let floor = kernel.iter().sum::<f64>() * (SIZE * SIZE) as f64 * 1e-12;
    let mut result = vec![0.; phrase.len()];
    let count = phrase.len().div_ceil(HOP) + 1;
    for index in 0..count + RADIUS {
        if index < count {
            frames[index % SPAN].read(&mut fft, left, right, (index * HOP) as isize);
        }
        if index < RADIUS {
            continue;
        }
        let center = index - RADIUS;
        energy.fill(0.);
        delta.fill(0.);
        for (j, &weight) in kernel.iter().enumerate() {
            let row = &frames[reflect((center + j) as isize - RADIUS as isize, count) % SPAN];
            for (k, &[a, b, d]) in row.power.iter().enumerate() {
                energy[k] += weight * (2. * (a + b) - d);
                delta[k] += weight * d;
            }
        }
        let current = &frames[center % SPAN];
        for k in 0..energy.len() {
            let gain = 0.5 * envelope[k] * energy[k] / (energy[k] + 5. * delta[k] + floor);
            fft.bins[k] = (current.left[k] + current.right[k]) * gain;
        }
        fft.overlap(
            &mut result,
            (center * HOP) as isize - (SIZE / 2) as isize,
            1.,
        );
    }
    normalize(&mut result, &fft.window);
    result
}
