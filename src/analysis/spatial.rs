use super::{HOP, RATE, SIZE, sections, signal::*};
use crate::audio;
use anyhow::Result;
use rustfft::num_complex::Complex64;
use std::path::Path;

pub fn split(directory: &Path, progress: &dyn Fn(&str, f64)) -> Result<()> {
    let path = directory.join("electric-guitar.wav");
    if !path.is_file() {
        return Ok(());
    }
    let stereo = audio::read(&path)?;
    let (left, right): (Vec<_>, Vec<_>) = stereo.into_iter().map(|[l, r]| (l, r)).unzip();
    let update = |fraction| progress("Isolating electric guitar positions", fraction);
    update(0.);
    let l = power(&left);
    let r = power(&right);
    let cross = left
        .iter()
        .zip(&right)
        .map(|(a, b)| (a * b) as f64)
        .sum::<f64>();
    if l.min(r) <= (left.len() as f64 * 1e-10).max(l.max(r) * 1e-5)
        || cross.abs() >= 0.999 * (l * r).sqrt()
    {
        update(1.);
        return Ok(());
    }
    let mut positions = separate(&left, &right, &update);
    for (name, mono) in ["left", "center", "right"].into_iter().zip(&mut positions) {
        if power(mono) <= (l + r) * 0.00025 {
            mono.fill(0.);
            continue;
        }
        for v in mono.iter_mut() {
            *v = (*v * 32768.).floor().clamp(-32768., 32767.) / 32768.;
        }
        let stereo: Vec<_> = mono.iter().map(|&x| [x, x]).collect();
        audio::write(&directory.join(format!("{name}.wav")), &stereo)?;
    }
    update(1.);
    if left.len() >= RATE * 10 {
        progress("Finding individual guitars", 1.);
        sections::render(directory, &left, &right, &positions, 0.002 * (l + r))?;
    }
    Ok(())
}

const BINS: usize = SIZE / 2 + 1;

pub(super) struct Frame {
    pub left: Vec<Complex64>,
    pub right: Vec<Complex64>,
    pub power: Vec<[f64; 3]>,
}

impl Frame {
    pub fn new() -> Self {
        Self {
            left: vec![Complex64::default(); BINS],
            right: vec![Complex64::default(); BINS],
            power: vec![[0.; 3]; BINS],
        }
    }
    pub fn read(&mut self, fft: &mut Spectrum, left: &[f32], right: &[f32], center: isize) {
        let start = center - (SIZE / 2) as isize;
        fft.read(left, start);
        self.left.copy_from_slice(&fft.bins[..BINS]);
        fft.read(right, start);
        self.right.copy_from_slice(&fft.bins[..BINS]);
        for (i, energies) in self.power.iter_mut().enumerate() {
            let (l, r) = (self.left[i], self.right[i]);
            *energies = [l.norm_sqr(), r.norm_sqr(), (l - r).norm_sqr()];
        }
    }
}

fn separate(left: &[f32], right: &[f32], progress: &dyn Fn(f64)) -> [Vec<f32>; 3] {
    const FLOOR: f64 = 3e-15 * ((SIZE / 2) * (SIZE / 2)) as f64;
    let mut output = std::array::from_fn(|_| vec![0.; left.len()]);
    let mut bands = [(); 3].map(|_| vec![Complex64::default(); BINS]);
    let mut fft = Spectrum::new(SIZE, true);
    let [mut previous, mut frame, mut next] = [(); 3].map(|_| Frame::new());
    previous.read(&mut fft, left, right, -2 * HOP as isize);
    frame.read(&mut fft, left, right, -(HOP as isize));
    for center in (-(HOP as isize)..(left.len() + SIZE / 2) as isize).step_by(HOP) {
        next.read(&mut fft, left, right, center + HOP as isize);
        for (k, energies) in frame.power.iter().enumerate() {
            let [l, r, d] =
                std::array::from_fn(|i| previous.power[k][i] + energies[i] + next.power[k][i]);
            let delta = d / (l + r + FLOOR);
            let mid = 1. / (1. + (delta / 0.08).powi(2));
            let side = (1. - mid) / (l * l + r * r + FLOOR * FLOOR);
            bands[0][k] = frame.left[k] * side * l * l;
            bands[1][k] = (frame.left[k] + frame.right[k]) * 0.5 * mid;
            bands[2][k] = frame.right[k] * side * r * r;
        }
        for (band, out) in bands.iter().zip(&mut output) {
            fft.bins[..BINS].copy_from_slice(band);
            fft.overlap(out, center - (SIZE / 2) as isize, 1.5);
        }
        (previous, frame, next) = (frame, next, previous);
        if center >= 0 && (center as usize).is_multiple_of(HOP * 256) {
            progress(0.99 * (center as f64 / left.len() as f64).min(1.));
        }
    }
    output
}
