use super::{
    HOP, SIZE, STEP,
    catalog::Part,
    sections::{Scene, interpolate, logistic},
    signal::*,
};
use std::{borrow::Cow, collections::BTreeMap};

pub(super) fn template(samples: &[f32], start: usize) -> Vec<f64> {
    let clip = &samples[start * STEP..samples.len().min((start + 15) * STEP)];
    let mut fft = Spectrum::new(SIZE, true);
    let mut profile = vec![0.; SIZE / 2 + 1];
    for center in (0..clip.len() + HOP).step_by(HOP) {
        fft.read(clip, center as isize - (SIZE / 2) as isize);
        for (p, z) in profile.iter_mut().zip(&fft.bins) {
            *p += z.norm();
        }
    }
    let mut profile = smooth(&profile, 3., true);
    let scale = max(&profile) + 1e-9;
    profile.iter_mut().for_each(|x| *x /= scale);
    profile
}

fn affinity(samples: &[f32], template: &[f64]) -> Vec<f32> {
    let target: Vec<_> = (0..=STEP / 2)
        .map(|i| {
            let index = (i * SIZE) as f64 / STEP as f64;
            let j = index as usize;
            template[j] + index.fract() * (template[(j + 1).min(template.len() - 1)] - template[j])
        })
        .collect();
    let norm = dot(&target, &target).sqrt();
    let mut fft = Spectrum::new(STEP, false);
    let mut bands = vec![0.; target.len()];
    let similarity: Vec<_> = samples
        .chunks(STEP)
        .map(|chunk| {
            fft.read(chunk, 0);
            fft.magnitudes(&mut bands);
            let profile = smooth(&bands, 2., true);
            dot(&profile, &target) / (dot(&profile, &profile).sqrt() * norm + 1e-12)
        })
        .collect();
    interpolate(&smooth(&similarity, 10., true), samples.len())
}

fn support(power: &[f64], n: usize) -> Option<Vec<f32>> {
    let typical = percentile(power, 0.95) + 1e-15;
    let active: Vec<_> = power
        .iter()
        .map(|v| f64::from(10. * ((v + 1e-15) / typical).log10() > -17.))
        .collect();
    if active.iter().sum::<f64>() < 180. {
        return None;
    }
    let density = rolling(&active, 100, false);
    let present: Vec<_> = (0..density.len())
        .map(|i| {
            f64::from(
                density[i.saturating_sub(45)..(i + 45).min(density.len())]
                    .iter()
                    .any(|&v| v > 0.7),
            )
        })
        .collect();
    if max(&present) == 0. {
        return None;
    }
    let mut envelope = smooth(&present, 3., true);
    envelope.iter_mut().for_each(|x| *x = 0.025 + 0.975 * *x);
    Some(interpolate(&envelope, n))
}

pub(super) fn refine<'a>(
    scene: &Scene,
    key: &str,
    part: &'a Part,
    templates: &BTreeMap<String, Vec<f64>>,
) -> Cow<'a, [f32]> {
    let samples = &part.samples;
    let Some(target) = templates.get(key) else {
        return Cow::Borrowed(samples);
    };
    let power = &part.features.power;
    let n = samples.len();
    if key.ends_with("-low") {
        let affinity = affinity(samples, target);
        let support = support(power, n);
        let cutoff = if key == "center-low" { 0.53 } else { 0.42 };
        return Cow::Owned(
            (0..n)
                .map(|i| {
                    let weight = logistic((affinity[i] as f64 - cutoff) * 25.);
                    (samples[i] as f64 * weight * support.as_ref().map_or(1., |v| v[i] as f64))
                        as f32
                })
                .collect(),
        );
    }
    let typical = percentile(power, 0.95) + 1e-12;
    let loud: Vec<_> = power
        .iter()
        .map(|v| logistic((10. * (v / typical + 1e-12).log10() + 18.) * 1.5))
        .collect();
    let active = interpolate(&smooth(&loud, 3., true), n);
    if key == "center-high" {
        let Some((a, b)) = templates.get("left-high").zip(templates.get("right-high")) else {
            return Cow::Borrowed(samples);
        };
        let mask: Vec<_> = target
            .iter()
            .enumerate()
            .map(|(i, v)| v / (v + 0.5 * (a[i] + b[i]) + 0.01))
            .collect();
        let residual: Vec<_> = (0..n)
            .map(|i| {
                0.5 * (scene.left[i] + scene.right[i]) * scene.high[i] * (1. - scene.narrow[i])
                    - samples[i]
            })
            .collect();
        let filtered = filter_residual(&residual, &mask);
        Cow::Owned(
            (0..n)
                .map(|i| samples[i] + 0.16 * active[i] * filtered[i])
                .collect(),
        )
    } else {
        let affinity = affinity(samples, target);
        Cow::Owned(
            (0..n)
                .map(|i| {
                    let soft = scene.residual(i, key == "left-high")
                        * scene.high[i]
                        * (1. - scene.narrow[i]);
                    let restore = 0.6 * logistic((affinity[i] as f64 - 0.63) * 32.);
                    (samples[i] as f64 + active[i] as f64 * restore * (soft - samples[i]) as f64)
                        as f32
                })
                .collect(),
        )
    }
}

fn filter_residual(samples: &[f32], mask: &[f64]) -> Vec<f32> {
    const LENGTH: usize = 4 * SIZE;
    const BLOCK: usize = LENGTH - SIZE;
    let mut impulse = Spectrum::new(SIZE, false);
    for (z, x) in impulse.bins.iter_mut().zip(mask) {
        z.re = *x;
    }
    impulse.inverse();
    let mut fft = Spectrum::new(LENGTH, false);
    for i in 0..SIZE {
        fft.bins[i].re = impulse.bins[(i + SIZE / 2) % SIZE].re * impulse.window[i] as f64;
    }
    fft.forward();
    let filter = fft.bins.clone();
    let mut result = vec![0.; samples.len()];
    for (i, chunk) in samples.chunks(BLOCK).enumerate() {
        fft.bins.fill(Default::default());
        for (z, x) in fft.bins.iter_mut().zip(chunk) {
            z.re = *x as f64;
        }
        fft.forward();
        for (z, h) in fft.bins.iter_mut().zip(&filter) {
            *z *= h;
        }
        fft.inverse();
        let start = (i * BLOCK) as isize - (SIZE / 2) as isize;
        for k in 0..chunk.len() + SIZE - 1 {
            if let Some(v) = result.get_mut((start + k as isize) as usize) {
                *v += fft.bins[k].re as f32;
            }
        }
    }
    result
}
