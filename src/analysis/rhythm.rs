use super::{RATE, signal::*};
use serde_json::{Value, json};

const FPS: usize = 100;
const LEAD: usize = 3;

pub(super) fn estimate(samples: &[f32]) -> Option<Value> {
    let [mut bass, mut upper] = attacks(samples);
    if bass.len() < 3 * FPS || max(&bass).max(max(&upper)) < 0.01 {
        return None;
    }
    for band in [&mut bass, &mut upper] {
        *band = smooth(band, 1.25, false);
        let scale = percentile(band, 0.97).max(max(band) * 0.25).max(0.01);
        band.iter_mut().for_each(|x| *x /= scale);
    }
    let pulse: Vec<_> = bass
        .iter()
        .zip(&upper)
        .map(|(l, h)| 0.5 * (l.min(3.) + h.min(3.)))
        .collect();
    let peaks = beats(&pulse, period(&pulse)?);
    if peaks.len() < 6 || 2 * peaks.iter().filter(|&&i| pulse[i] > 0.2).count() < peaks.len() {
        return None;
    }
    let at_beats = |band: &[f64]| peaks.iter().map(|&i| band[i]).collect::<Vec<_>>();
    let (signature, downbeat) = meter(&at_beats(&bass), &at_beats(&upper));
    let (bpm, beats) = timing(
        peaks
            .iter()
            .map(|&i| i.saturating_sub(LEAD) as f64 / FPS as f64)
            .collect(),
    );
    Some(json!({"bpm":bpm,"signature":signature,"downbeat":downbeat,"beats":beats}))
}

fn attacks(samples: &[f32]) -> [Vec<f64>; 2] {
    const SIZE: usize = 2048;
    const HOP: usize = RATE / FPS;
    const LOW: usize = (150 * SIZE + RATE / 2) / RATE;
    const HIGH: usize = (9000 * SIZE + RATE / 2) / RATE;
    let mut fft = Spectrum::new(SIZE, false);
    let padding = SIZE / 2 + (LEAD + 1) * HOP;
    let count = (samples.len() + padding - SIZE) / HOP;
    let [mut low, mut high] = [vec![0.; count], vec![0.; count]];
    let mut previous = [0.; HIGH];
    fft.read(samples, -(padding as isize));
    fft.magnitudes(&mut previous);
    for (i, (bass, upper)) in low.iter_mut().zip(&mut high).enumerate() {
        fft.read(samples, ((i + 1) * HOP) as isize - padding as isize);
        let mut level = 0.;
        let mut delta = 0.;
        let mut flux = [0.; 2];
        for (k, (past, bin)) in previous.iter_mut().zip(&fft.bins).enumerate() {
            let value = bin.norm();
            level += value;
            delta += (value - *past).abs();
            if value > *past {
                flux[usize::from(k >= LOW)] += ((1. + value) / (1. + *past)).ln();
            }
            *past = value;
        }
        if delta >= 0.02 * level {
            *bass = flux[0];
            *upper = flux[1];
        }
    }
    [low, high]
}

fn period(pulse: &[f64]) -> Option<usize> {
    let center = mean(pulse);
    let x: Vec<_> = pulse.iter().map(|v| v - center).collect();
    let correlation = |lag: usize| dot(&x[lag..], &x);
    let energy = correlation(0);
    if energy <= 0. {
        return None;
    }
    let mut best = 0.;
    let mut period = None;
    for lag in 30..101.min(x.len() / 5) {
        let repeat =
            (correlation(lag) + 0.5 * correlation(2 * lag) + 0.25 * correlation(3 * lag)) / energy;
        let bias = (lag as f64 / 47.).log2() / 0.8;
        let weighted = repeat * (-0.5 * bias * bias).exp();
        if weighted > best {
            best = weighted;
            period = (repeat > 0.23).then_some(lag);
        }
    }
    period
}

fn beats(pulse: &[f64], period: usize) -> Vec<usize> {
    let min = (period as f64 * 0.7).round_ties_even() as usize;
    let max = (period as f64 * 1.3).round_ties_even() as usize;
    let penalties: Vec<_> = (min..=max)
        .map(|gap| 20. * (gap as f64 / period as f64).ln().powi(2))
        .collect();
    let mut score = vec![0.; pulse.len()];
    let mut previous = vec![None; pulse.len()];
    let mut end = 0;
    for (i, &value) in pulse.iter().enumerate() {
        let mut best = 0.;
        for (gap, penalty) in (min..=max.min(i)).zip(&penalties) {
            let candidate = score[i - gap] - penalty;
            if candidate > best {
                best = candidate;
                previous[i] = Some(i - gap);
            }
        }
        score[i] = value + best;
        if score[i] > score[end] {
            end = i;
        }
    }
    let mut sequence: Vec<_> = std::iter::successors(Some(end), |&i| previous[i]).collect();
    sequence.reverse();
    sequence
}

fn variance(x: &[f64]) -> f64 {
    let center = mean(x);
    x.iter().map(|v| (v - center).powi(2)).sum::<f64>() / x.len() as f64
}

fn meter(low: &[f64], high: &[f64]) -> (Option<String>, usize) {
    let n = low.len();
    let total = variance(low) + variance(high);
    let mut result = (None, 0);
    if total <= (0.03 * (mean(low) + mean(high))).powi(2) {
        return result;
    }
    let mut best = 0.12;
    for width in [3, 4, 5, 7] {
        if n < 3 * width {
            continue;
        }
        let profile = |x: &[f64]| {
            (0..width)
                .map(|k| {
                    let beats = x[k..].iter().step_by(width);
                    beats.clone().sum::<f64>() / beats.len() as f64
                })
                .collect::<Vec<_>>()
        };
        let bass = profile(low);
        let upper = profile(high);
        let residual = |x: &[f64], p: &[f64]| {
            variance(
                &x.iter()
                    .zip(p.iter().cycle())
                    .map(|(v, q)| v - q)
                    .collect::<Vec<_>>(),
            )
        };
        let explained = 1.
            - (residual(low, &bass) + residual(high, &upper)) / total * (n - 1) as f64
                / (n - width) as f64;
        if explained > best {
            best = explained;
            let accent = if variance(&bass).sqrt() > 0.06 {
                bass
            } else {
                upper
            };
            let peak = max(&accent);
            result = (
                Some(format!("{width}/4")),
                accent.iter().position(|&a| a == peak).unwrap_or(0),
            );
        }
    }
    result
}

fn timing(times: Vec<f64>) -> (f64, Vec<f64>) {
    let n = times.len();
    let span = n / 2;
    let periods: Vec<_> = times[span..]
        .iter()
        .zip(&times)
        .map(|(a, b)| a - b)
        .collect();
    let period = percentile(&periods, 0.5) / span as f64;
    let bpm = (600. / period).round_ties_even() / 10.;
    let grid = |i: usize| i as f64 * (60. / bpm);
    let mut deviations: Vec<_> = times.iter().enumerate().map(|(i, t)| t - grid(i)).collect();
    let start = percentile(&deviations, 0.5);
    deviations.iter_mut().for_each(|x| *x = (*x - start).abs());
    if percentile(&deviations, 0.9) <= 0.018 {
        return (bpm, (0..n).map(|i| (start + grid(i)).max(0.)).collect());
    }
    (
        (600. * (n - 1) as f64 / (times[n - 1] - times[0])).round_ties_even() / 10.,
        times,
    )
}
