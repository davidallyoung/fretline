use rustfft::{Fft, FftPlanner, num_complex::Complex64};
use std::{f64::consts::TAU, sync::Arc};

pub(crate) fn percentile(values: &[f64], fraction: f64) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_unstable_by(f64::total_cmp);
    let index = fraction * (sorted.len() - 1) as f64;
    let lower = sorted[index as usize];
    lower + (sorted[index.ceil() as usize] - lower) * index.fract()
}
pub(crate) fn max(values: &[f64]) -> f64 {
    values.iter().copied().fold(f64::NEG_INFINITY, f64::max)
}

pub(crate) fn mean(values: &[f64]) -> f64 {
    values.iter().sum::<f64>() / values.len() as f64
}

pub(crate) fn power(samples: &[f32]) -> f64 {
    samples.iter().map(|x| (x * x) as f64).sum()
}

pub(crate) fn reflect(index: isize, len: usize) -> usize {
    let k = index.rem_euclid(2 * len as isize) as usize;
    k.min(2 * len - 1 - k)
}

fn pad(values: &[f64], offset: isize, mirror: bool) -> f64 {
    values.get(offset as usize).copied().unwrap_or_else(|| {
        if mirror {
            values[reflect(offset, values.len())]
        } else {
            0.
        }
    })
}

pub(crate) fn rolling(values: &[f64], width: usize, mirror: bool) -> Vec<f64> {
    let first = -((width / 2) as isize);
    let get = |i: usize| pad(values, first + i as isize, mirror);
    let mut sum = (0..width).map(get).sum::<f64>();
    (0..values.len())
        .map(|i| {
            let result = sum / width as f64;
            sum += get(i + width) - get(i);
            result
        })
        .collect()
}

pub(crate) fn smooth(values: &[f64], sigma: f64, mirror: bool) -> Vec<f64> {
    let radius = (4. * sigma + 0.5) as isize;
    let kernel: Vec<_> = (-radius..=radius)
        .map(|i| (-0.5 * (i * i) as f64 / (sigma * sigma)).exp())
        .collect();
    let sum = kernel.iter().sum::<f64>();
    let padded: Vec<_> = (-radius..values.len() as isize + radius)
        .map(|i| pad(values, i, mirror))
        .collect();
    padded
        .windows(kernel.len())
        .map(|v| dot(v, &kernel) / sum)
        .collect()
}

pub(crate) fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

pub(crate) fn hann(size: usize, periodic: bool) -> Vec<f32> {
    let period = if periodic { size } else { size - 1 };
    (0..size)
        .map(|i| (0.5 - 0.5 * (TAU * i as f64 / period as f64).cos()) as f32)
        .collect()
}

pub(crate) struct Spectrum {
    pub window: Vec<f32>,
    pub bins: Vec<Complex64>,
    forward: Arc<dyn Fft<f64>>,
    inverse: Arc<dyn Fft<f64>>,
    scratch: Vec<Complex64>,
}

impl Spectrum {
    pub fn new(size: usize, periodic: bool) -> Self {
        let mut planner = FftPlanner::new();
        let forward = planner.plan_fft_forward(size);
        let inverse = planner.plan_fft_inverse(size);
        let scratch = vec![
            Complex64::default();
            forward
                .get_inplace_scratch_len()
                .max(inverse.get_inplace_scratch_len())
        ];
        Self {
            window: hann(size, periodic),
            bins: vec![Complex64::default(); size],
            forward,
            inverse,
            scratch,
        }
    }
    pub fn read(&mut self, samples: &[f32], start: isize) {
        for (i, (bin, w)) in self.bins.iter_mut().zip(&self.window).enumerate() {
            let x = samples
                .get((start + i as isize) as usize)
                .copied()
                .unwrap_or_default();
            *bin = Complex64::new((x * w) as f64, 0.);
        }
        self.forward();
    }
    pub fn forward(&mut self) {
        self.forward
            .process_with_scratch(&mut self.bins, &mut self.scratch);
    }
    pub fn magnitudes(&self, output: &mut [f64]) {
        for (m, z) in output.iter_mut().zip(&self.bins) {
            *m = z.norm();
        }
    }
    pub fn inverse(&mut self) {
        let n = self.bins.len();
        for i in n / 2 + 1..n {
            self.bins[i] = self.bins[n - i].conj();
        }
        self.inverse
            .process_with_scratch(&mut self.bins, &mut self.scratch);
        for bin in &mut self.bins {
            *bin /= n as f64;
        }
    }
    pub fn overlap(&mut self, out: &mut [f32], offset: isize, scale: f64) {
        self.inverse();
        let first = (-offset).max(0) as usize;
        let last = self
            .bins
            .len()
            .min((out.len() as isize - offset).max(0) as usize);
        for i in first..last {
            out[(offset + i as isize) as usize] +=
                (self.bins[i].re * self.window[i] as f64 / scale) as f32;
        }
    }
}
