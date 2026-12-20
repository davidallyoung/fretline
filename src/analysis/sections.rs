use super::{
    STEP,
    catalog::{Features, Part, Parts, choose},
    continuity, guidance,
    signal::*,
};
use crate::audio;
use anyhow::Result;
use std::{collections::BTreeMap, path::Path};

pub(super) fn logistic(x: f64) -> f64 {
    1. / (1. + (-x).exp())
}

fn distance(a: &[f64], b: &[f64]) -> f64 {
    a.iter()
        .zip(b)
        .map(|(x, y)| (x - y).powi(2))
        .sum::<f64>()
        .sqrt()
}

fn cluster<const N: usize>(
    points: &[[f64; N]],
    mut centers: [[f64; N]; 2],
    iterations: usize,
    min: usize,
) -> Option<[[f64; N]; 2]> {
    for iteration in 1..=iterations {
        let mut sums = [[0.; N]; 2];
        let mut counts = [0; 2];
        for point in points {
            let index = usize::from(distance(point, &centers[0]) > distance(point, &centers[1]));
            counts[index] += 1;
            for (v, x) in sums[index].iter_mut().zip(point) {
                *v += x;
            }
        }
        if counts.contains(&0) || iteration == iterations && counts[0].min(counts[1]) < min {
            return None;
        }
        for i in 0..2 {
            centers[i] = sums[i].map(|x| x / counts[i] as f64);
        }
    }
    Some(centers)
}

pub(super) fn interpolate(frames: &[f64], count: usize) -> Vec<f32> {
    (0..count)
        .map(|i| {
            let pos =
                (i.saturating_sub(STEP / 2) as f64 / STEP as f64).min((frames.len() - 1) as f64);
            let index = pos as usize;
            let next = frames[(index + 1).min(frames.len() - 1)];
            (frames[index] + (next - frames[index]) * pos.fract()) as f32
        })
        .collect()
}

fn profiles<const N: usize>(left: &Features, right: &Features, levels: bool) -> Vec<[f64; N]> {
    let bands: [Vec<_>; 8] = std::array::from_fn(|j| {
        let values: Vec<_> = left
            .bands
            .iter()
            .zip(&right.bands)
            .map(|(a, b)| a[j] + b[j])
            .collect();
        smooth(&values, if levels { 4. } else { 12. }, true)
    });
    (0..left.power.len())
        .map(|i| {
            let total = bands.iter().map(|v| v[i]).sum::<f64>() + 1e-12;
            std::array::from_fn(|j| {
                if j == 8 {
                    6. * total.log10()
                } else {
                    10. * (bands[j][i] / total + if levels { 0.003 } else { 0.001 }).log10()
                }
            })
        })
        .collect()
}

fn timbre(left: &Features, right: &Features, n: usize) -> Option<Vec<f32>> {
    let features = profiles::<9>(left, right, true);
    let minimum = percentile(&features.iter().map(|x| x[8]).collect::<Vec<_>>(), 0.95) - 0.6 * 23.;
    let mut active: Vec<_> = features
        .iter()
        .copied()
        .filter(|x| x[8] > minimum)
        .collect();
    if active.len() < 40 {
        return None;
    }
    active.sort_by(|a, b| a[8].total_cmp(&b[8]));
    let a = active[active.len() / 5];
    let b = active[active.len() - active.len().div_ceil(5)];
    if distance(&a, &b) < 1. {
        return None;
    }
    let [mut low, mut high] = cluster(&active, [a, b], 20, 20)?;
    if low[8] > high[8] {
        std::mem::swap(&mut low, &mut high);
    }
    if distance(&low[..8], &high[..8]) < 6. {
        return None;
    }
    let weights: Vec<_> = features
        .iter()
        .map(|x| logistic((distance(x, &low) - distance(x, &high)) * 1.3))
        .collect();
    Some(interpolate(&weights, n))
}

fn transition(left: &Part, right: &Part) -> Option<Vec<f32>> {
    let full: Vec<_> = left
        .features
        .power
        .iter()
        .zip(&right.features.power)
        .map(|(a, b)| a + b)
        .collect();
    let power = smooth(&full, 4., true);
    let minimum = (percentile(&power, 0.95) * 10f64.powf(-1.6)).max(1e-12);
    if power.iter().filter(|&&x| x > minimum).count() < 200 {
        return None;
    }
    let profiles = profiles::<8>(&left.features, &right.features, false);
    let mut active: Vec<_> = profiles
        .iter()
        .zip(&power)
        .filter_map(|(&row, &p)| (p > minimum).then_some(row))
        .collect();
    let typical =
        std::array::from_fn(|j| percentile(&active.iter().map(|x| x[j]).collect::<Vec<_>>(), 0.5));
    active.sort_by(|a, b| distance(a, &typical).total_cmp(&distance(b, &typical)));
    let other = active[(0.95 * active.len() as f64) as usize];
    if distance(&other, &typical) < 8. {
        return None;
    }
    let [a, b] = cluster(&active, [typical, other], 30, 1)?;
    if distance(&a, &b) < 8. {
        return None;
    }
    let mut runs = [0; 2];
    let mut longest = [0; 2];
    let mut labels = vec![];
    for (row, p) in profiles.iter().zip(power) {
        let i = usize::from(distance(row, &a) > distance(row, &b));
        labels.push(i as f64);
        runs[1 - i] = 0;
        runs[i] = if p > minimum { runs[i] + 1 } else { 0 };
        longest[i] = longest[i].max(runs[i]);
    }
    if longest[0].min(longest[1]) < 100 {
        return None;
    }
    Some(interpolate(&smooth(&labels, 2., true), left.samples.len()))
}

pub(super) struct Scene<'a> {
    pub left: &'a [f32],
    pub right: &'a [f32],
    pub center: &'a [f32],
    pub high: Vec<f32>,
    pub narrow: Vec<f32>,
}

impl Scene<'_> {
    pub fn residual(&self, i: usize, left: bool) -> f32 {
        let (source, other) = if left {
            (self.left, self.right)
        } else {
            (self.right, self.left)
        };
        source[i] - 0.08 * other[i] - 0.2 * self.center[i]
    }
}

pub(super) fn render(
    directory: &Path,
    left: &[f32],
    right: &[f32],
    positions: &[Vec<f32>; 3],
    minimum: f64,
) -> Result<()> {
    let (l, r) = (Features::new(left), Features::new(right));
    let n = left.len();
    let Some(high) = timbre(&l, &r, n) else {
        return Ok(());
    };
    let full: Vec<_> = l.power.iter().zip(&r.power).map(|(a, b)| a + b).collect();
    let mut side = vec![0.; full.len()];
    let common: Vec<_> = left
        .iter()
        .zip(right)
        .enumerate()
        .map(|(i, (a, b))| {
            side[i / STEP] += ((*a - *b) as f64).powi(2) / STEP as f64;
            (a + b) * 0.5
        })
        .collect();
    let width = rolling(&side, 17, true);
    let values: Vec<_> = rolling(&full, 17, true)
        .iter()
        .zip(&width)
        .map(|(p, w)| logistic((0.22 - w / (p + 1e-12)) * 35.))
        .collect();
    let mut scene = Scene {
        left,
        right,
        center: &positions[1],
        high,
        narrow: interpolate(&values, n),
    };
    let mut parts = Parts::new();
    let mut solo: Vec<_> = common
        .iter()
        .zip(&scene.narrow)
        .map(|(a, b)| a * b)
        .collect();
    if let Some(backing) = continuity::backing(&mut scene, &common, &mut solo, &full, &side) {
        parts.insert("center-backing".into(), Part::new(backing));
    }
    let mut add = |key: String, samples: Vec<f32>, threshold: f64| {
        if power(&samples) > threshold {
            parts.insert(key, Part::new(samples));
        }
    };
    add("center-solo".into(), solo, minimum);
    for (name, spatial) in [("left", &positions[0]), ("right", &positions[2])] {
        let loud = (0..n)
            .map(|i| spatial[i] * (1. - scene.narrow[i]) * scene.high[i])
            .collect();
        add(format!("{name}-high"), loud, minimum);
        let soft = (0..n)
            .map(|i| {
                scene.residual(i, name == "left") * (1. - scene.narrow[i]) * (1. - scene.high[i])
            })
            .collect();
        add(format!("{name}-low"), soft, minimum);
    }
    for tone in ["high", "low"] {
        let mut energy = 0.;
        let mid = (0..n)
            .map(|i| {
                let weight = if tone == "high" {
                    scene.high[i]
                } else {
                    1. - scene.high[i]
                };
                energy += (common[i] * weight).powi(2) as f64;
                scene.center[i] * (1. - scene.narrow[i]) * weight
            })
            .collect();
        add(format!("center-{tone}"), mid, minimum.max(0.12 * energy));
    }
    let templates: BTreeMap<_, _> = choose(&parts, 15)
        .into_iter()
        .map(|(key, start)| {
            let template = guidance::template(&parts[&key].samples, start);
            (key, template)
        })
        .collect();
    for tone in ["high", "low"] {
        let (a, b) = (
            parts.get(&format!("left-{tone}")),
            parts.get(&format!("right-{tone}")),
        );
        let mask = a.zip(b).and_then(|(a, b)| transition(a, b));
        for side in ["left", "right", "center"] {
            let key = format!("{side}-{tone}");
            let Some(part) = parts.get(&key) else {
                continue;
            };
            let split = mask
                .as_deref()
                .filter(|m| side != "center" && balanced(&part.samples, m));
            save(directory, &format!("guitar-{key}"), &part.samples, split)?;
            let guided = guidance::refine(&scene, &key, part, &templates);
            save(directory, &format!("guided-{key}"), &guided, split)?;
        }
    }
    for key in ["center-solo", "center-backing"] {
        if let Some(part) = parts.get(key) {
            save(directory, &format!("guitar-{key}"), &part.samples, None)?;
        }
    }
    Ok(())
}

fn balanced(samples: &[f32], mask: &[f32]) -> bool {
    let (mut one, mut two) = (0f64, 0f64);
    for (x, m) in samples.iter().zip(mask) {
        one += ((x * (1. - m)) as f64).powi(2);
        two += ((x * m) as f64).powi(2);
    }
    one.min(two) > 0.05 * power(samples)
}

fn save(directory: &Path, name: &str, samples: &[f32], mask: Option<&[f32]>) -> Result<()> {
    let write = |suffix: &str, frames: &[[f32; 2]]| {
        audio::write_float(&directory.join(format!("{name}{suffix}.wav")), frames)
    };
    if let Some(mask) = mask {
        let mut stereo: Vec<_> = samples
            .iter()
            .zip(mask)
            .map(|(x, m)| [x * (1. - m); 2])
            .collect();
        write("-1", &stereo)?;
        for ((frame, x), m) in stereo.iter_mut().zip(samples).zip(mask) {
            *frame = [x * m; 2];
        }
        write("-2", &stereo)
    } else {
        write("", &samples.iter().map(|&x| [x; 2]).collect::<Vec<_>>())
    }
}
