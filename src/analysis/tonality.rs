use super::{RATE, signal::*};
use serde_json::{Value, json};
use std::f64::consts::PI;

const PROFILES: [[f64; 12]; 2] = [
    [6., 0., 2., 0., 4., 3., 0., 5., 0., 2., 0., 1.5],
    [6., 0., 2., 4., 0., 3., 0., 5., 2., 0., 2., 1.],
];

pub(super) fn estimate(samples: &[f32]) -> Option<Value> {
    let mut histogram = [0.; 12];
    let mut count = 0.;
    for chunk in samples.chunks(30 * RATE) {
        count += accumulate(&decimate(chunk), &mut histogram) as f64;
    }
    if count < 8. || histogram.iter().filter(|&&v| v / count > 0.06).count() < 3 {
        return None;
    }
    let center = mean(&histogram);
    let norm = histogram
        .iter()
        .map(|v| (v - center).powi(2))
        .sum::<f64>()
        .sqrt();
    if norm / count / 12f64.sqrt() < 0.014 {
        return None;
    }
    let mut scores = [0.; 24];
    for (key, score) in scores.iter_mut().enumerate() {
        let profile = &PROFILES[key / 12];
        let base = mean(profile);
        let length = profile
            .iter()
            .map(|v| (v - base).powi(2))
            .sum::<f64>()
            .sqrt();
        for (i, x) in profile.iter().enumerate() {
            *score += (histogram[(key + i) % 12] - center) * (x - base) / (norm * length);
        }
    }
    let mut ranked: Vec<_> = (0..24).collect();
    ranked.sort_by(|&a, &b| scores[b].total_cmp(&scores[a]));
    let (best, alternate) = (ranked[0], ranked[1]);
    (scores[best]>=0.55).then(||json!({"key":best,"alternate":alternate,"tentative":scores[best]-scores[alternate]<0.08||scores[best]<0.75}))
}

fn decimate(samples: &[f32]) -> Vec<f32> {
    let mut kernel = [0.; 81];
    for (i, tap) in kernel.iter_mut().enumerate() {
        let offset = i as f64 - 40.;
        let phase = PI * offset / 4.;
        let x = 6.25 * (1. - (offset / 40.).powi(2));
        let mut term = 1.;
        let mut window = 1.;
        for n in 1..=20 {
            term *= x / (n * n) as f64;
            window += term;
        }
        *tap = window
            * if offset == 0. {
                1.
            } else {
                phase.sin() / phase
            };
    }
    let total = kernel.iter().sum::<f64>();
    kernel.iter_mut().for_each(|x| *x /= total);
    (0..samples.len())
        .step_by(4)
        .map(|i| {
            let input = &samples[i.saturating_sub(40)..samples.len().min(i + 41)];
            let taps = &kernel[40usize.saturating_sub(i)..];
            input
                .iter()
                .zip(taps)
                .map(|(&x, w)| x as f64 * w)
                .sum::<f64>() as f32
        })
        .collect()
}

fn accumulate(samples: &[f32], histogram: &mut [f64; 12]) -> usize {
    const SIZE: usize = 4096;
    let floor = (0.003 * samples.iter().map(|x| x.abs()).fold(0., f32::max) as f64).max(1e-5);
    let mut fft = Spectrum::new(SIZE, false);
    let mut bins = [0.; 800];
    let mut count = 0;
    for window in samples.windows(SIZE).step_by(1102) {
        if power(window) <= SIZE as f64 * floor * floor {
            continue;
        }
        fft.read(window, 0);
        fft.magnitudes(&mut bins);
        let peak = max(&bins[1..bins.len() - 1]);
        let mut row = [0.; 12];
        for k in 1..bins.len() - 1 {
            if bins[k] <= 0.06 * peak || bins[k] <= bins[k - 1] || bins[k] < bins[k + 1] {
                continue;
            }
            let [a, b, c] = [k - 1, k, k + 1].map(|i| (bins[i] + 1e-10).ln());
            let bin = k as f64 + 0.5 * (a - c) / (a - 2. * b + c).min(-1e-6);
            let hz = bin * 11025. / SIZE as f64;
            if hz < 42. {
                continue;
            }
            let midi = 69. + 12. * (hz / 440.).log2();
            let note = midi.round_ties_even();
            row[note as usize % 12] += bins[k].sqrt() * (-6. * (midi - note).powi(2)).exp();
        }
        let total = row.iter().sum::<f64>().max(1e-8);
        for (h, v) in histogram.iter_mut().zip(row) {
            *h += v / total;
        }
        count += 1;
    }
    count
}
