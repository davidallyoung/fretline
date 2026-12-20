pub mod weights;

use crate::audio;
use anyhow::{Result, bail, ensure};
use std::ffi::{CStr, CString, c_char, c_void};
use std::fs::File;
use std::io::{Read, Seek, Write};
use std::path::Path;

pub const STEMS: [&str; 53] = [
    "accordion",
    "acoustic-guitar",
    "back-vocal",
    "banjo",
    "bass",
    "bassoon",
    "bells",
    "bowed_strings",
    "brass",
    "cello",
    "clarinet",
    "congas",
    "digital-piano",
    "dobro",
    "double-bass",
    "drums",
    "electric-guitar",
    "flute",
    "french-horn",
    "glockenspiel",
    "guitar",
    "harmonica",
    "harp",
    "harpsichord",
    "hh",
    "keys",
    "kick",
    "lead-vocal",
    "mandolin",
    "marimba",
    "oboe",
    "organ",
    "percussion",
    "piano",
    "saxophone",
    "sitar",
    "snare",
    "strings",
    "synth",
    "tambourine",
    "timpani",
    "toms",
    "triangle",
    "trombone",
    "trumpet",
    "tuba",
    "ukulele",
    "viola",
    "violin",
    "vocals",
    "wind",
    "wind-chimes",
    "woodwind",
];

const WINDOW: usize = 862 * 512;
const HOP: usize = WINDOW / 2;
const BATCH: usize = 4;
const STAGE: &str = "Analyzing 53 instrument categories";
const DIGEST: [u8; 32] = [
    0xc6, 0x28, 0x20, 0x89, 0x3b, 0xbf, 0x86, 0xd4, 0xe7, 0x34, 0xf9, 0x66, 0xbd, 0x14, 0x2d, 0x91,
    0x57, 0xcf, 0xc8, 0xbb, 0x8e, 0x79, 0xe9, 0xd8, 0xf9, 0xea, 0x55, 0x3f, 0x3f, 0xf3, 0x51, 0x9f,
];

type ErrorMessage = *const c_char;
unsafe extern "C" {
    fn mega_cuda() -> bool;
    fn mega_create(out: *mut *mut c_void) -> ErrorMessage;
    fn mega_free(model: *mut c_void);
    fn mega_clear_audio(model: *mut c_void);
    fn mega_weight(
        model: *mut c_void,
        name: *const c_char,
        shape: *const i64,
        rank: usize,
        half: bool,
        data: *const u8,
        len: usize,
    ) -> ErrorMessage;
    fn mega_encode(model: *mut c_void, stereo: *mut f32, frames: i32) -> ErrorMessage;
    fn mega_decode(
        model: *mut c_void,
        first: i32,
        count: i32,
        frames: i32,
        out: *mut f32,
    ) -> ErrorMessage;
}

pub fn cuda() -> bool {
    unsafe { mega_cuda() }
}

fn check(error: ErrorMessage) -> Result<()> {
    if !error.is_null() {
        let message = unsafe { CStr::from_ptr(error) };
        bail!("MVSep: {}", message.to_string_lossy());
    }
    Ok(())
}

struct Model(*mut c_void);

// The pointer uniquely owns the LibTorch model. Moving it between workers
// never shares the model or an in-flight operation between threads.
unsafe impl Send for Model {}

static CACHE: std::sync::Mutex<Option<Model>> = std::sync::Mutex::new(None);

impl Model {
    fn load(path: &Path) -> Result<Self> {
        let mut ptr = std::ptr::null_mut();
        check(unsafe { mega_create(&mut ptr) })?;
        let model = Self(ptr);
        weights::read(path, &DIGEST, |name, shape, kind, bytes| {
            let name = CString::new(name)?;
            ensure!(
                kind != weights::Kind::Long,
                "Expected floating point weights"
            );
            check(unsafe {
                mega_weight(
                    model.0,
                    name.as_ptr(),
                    shape.as_ptr(),
                    shape.len(),
                    kind == weights::Kind::Half,
                    bytes.as_ptr(),
                    bytes.len(),
                )
            })
        })?;
        Ok(model)
    }

    fn encode(&mut self, stereo: &mut [f32]) -> Result<()> {
        assert_eq!(stereo.len(), 2 * WINDOW);
        check(unsafe { mega_encode(self.0, stereo.as_mut_ptr(), WINDOW as i32) })
    }

    fn decode(&mut self, first: usize, count: usize, out: &mut [f32]) -> Result<()> {
        assert!(count <= BATCH && out.len() >= count * 2 * WINDOW);
        check(unsafe {
            mega_decode(
                self.0,
                first as i32,
                count as i32,
                WINDOW as i32,
                out.as_mut_ptr(),
            )
        })
    }
}

impl Drop for Model {
    fn drop(&mut self) {
        unsafe { mega_free(self.0) }
    }
}

struct Stem {
    file: File,
    tail: Vec<[f32; 2]>,
    energy: f64,
    loudest: f64,
    peak: f32,
}

impl Stem {
    fn new(dir: &Path) -> Result<Self> {
        Ok(Self {
            file: tempfile::tempfile_in(dir)?,
            tail: vec![[0.; 2]; HOP],
            energy: 0.,
            loudest: 0.,
            peak: 0.,
        })
    }

    fn overlap(&mut self, audio: &[f32], fade: &[f32], block: &mut [[f32; 2]]) -> Result<()> {
        let (left, right) = audio.split_at(WINDOW);
        let mut power = 0.;
        for (i, frame) in block.iter_mut().enumerate() {
            let l = self.tail[i][0] + left[i] * fade[i];
            let r = self.tail[i][1] + right[i] * fade[i];
            *frame = [l, r];
            power += (l * l) as f64 + (r * r) as f64;
            self.peak = self.peak.max(l.abs()).max(r.abs());
        }
        ensure!(power.is_finite(), "Invalid output from MVSep.");
        self.energy += power;
        self.loudest = self.loudest.max(power / HOP as f64);
        self.file.write_all(bytemuck::cast_slice(block))?;
        for (i, tail) in self.tail.iter_mut().enumerate() {
            let gain = 1. - fade[i];
            *tail = [left[HOP + i] * gain, right[HOP + i] * gain];
        }
        Ok(())
    }

    fn write_if_active(
        mut self,
        path: &Path,
        samples: &mut [[f32; 2]],
        total: f64,
    ) -> Result<bool> {
        if total <= 0.
            || (self.energy <= total * 0.000063
                && self.loudest <= total / samples.len() as f64 * 0.001)
        {
            return Ok(false);
        }
        self.file.rewind()?;
        self.file.read_exact(bytemuck::cast_slice_mut(samples))?;
        if self.peak > 0.98 {
            let gain = 0.98 / self.peak;
            for v in samples.as_flattened_mut() {
                *v *= gain;
            }
        }
        audio::write24(path, samples)?;
        Ok(true)
    }
}

#[cfg(windows)]
fn check_space(path: &Path, frames: usize) -> Result<()> {
    use std::os::windows::ffi::OsStrExt;
    unsafe extern "system" {
        fn GetDiskFreeSpaceExW(
            path: *const u16,
            free: *mut u64,
            total: *mut u64,
            available: *mut u64,
        ) -> i32;
    }
    let path: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let mut free = 0;
    let null = std::ptr::null_mut();
    if unsafe { GetDiskFreeSpaceExW(path.as_ptr(), &mut free, null, null) } == 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let required = 8 * frames * (STEMS.len() + 1) + 512 * 1024 * 1024;
    ensure!(
        free >= required as u64,
        "Insufficient workspace space for the 53-instrument pass."
    );
    Ok(())
}

pub fn separate(
    mix: &Path,
    output: &Path,
    models: &Path,
    progress: &dyn Fn(&str, f64),
) -> Result<Vec<String>> {
    std::fs::create_dir_all(output)?;
    let mut samples = audio::read(mix)?;
    let frames = samples.len();
    ensure!(frames > 0, "Missing WAV sample data.");
    #[cfg(windows)]
    check_space(output, frames)?;
    let total = samples.as_flattened().iter().map(|x| (x * x) as f64).sum();
    let path = models.join("mega.ckpt");
    let keep = std::env::var("FRETLINE_KEEP_MEGA").as_deref() == Ok("1");
    let cached = CACHE.lock().unwrap().take();
    let mut model = match cached {
        Some(model) if keep => {
            weights::verify(&path, &DIGEST)?;
            model
        }
        _ => Model::load(&path)?,
    };
    let fade: Vec<_> = (0..HOP)
        .map(|i| {
            let s = (i as f64 * std::f64::consts::PI / WINDOW as f64).sin() as f32;
            s * s
        })
        .collect();
    let mut stems = STEMS
        .iter()
        .map(|_| Stem::new(output))
        .collect::<Result<Vec<_>>>()?;
    let mut stereo = vec![0.; 2 * WINDOW];
    let mut batch = vec![0.; BATCH * 2 * WINDOW];
    let mut block = vec![[0.; 2]; HOP];
    for center in (0..frames + HOP).step_by(HOP) {
        stereo.fill(0.);
        let start = center.saturating_sub(HOP);
        let offset = HOP.saturating_sub(center);
        let count = if center == 0 {
            0
        } else {
            HOP.min(frames - start)
        };
        for (i, [l, r]) in samples[start..frames.min(center + HOP)].iter().enumerate() {
            stereo[offset + i] = *l;
            stereo[WINDOW + offset + i] = *r;
        }
        model.encode(&mut stereo)?;
        for (i, group) in stems.chunks_mut(BATCH).enumerate() {
            model.decode(i * BATCH, group.len(), &mut batch)?;
            for (stem, estimate) in group.iter_mut().zip(batch.chunks_exact(2 * WINDOW)) {
                stem.overlap(estimate, &fade, &mut block[..count])?;
            }
        }
        progress(
            STAGE,
            0.94 * ((center + HOP) as f64 / (frames + HOP) as f64).min(1.),
        );
    }
    let mut kept = Vec::new();
    for (i, stem) in stems.into_iter().enumerate() {
        let name = STEMS[i];
        if stem.write_if_active(&output.join(format!("{name}.wav")), &mut samples, total)? {
            kept.push(name.to_owned());
        }
        progress(STAGE, 0.94 + 0.06 * (i + 1) as f64 / STEMS.len() as f64);
    }
    if keep {
        unsafe { mega_clear_audio(model.0) };
        *CACHE.lock().unwrap() = Some(model);
    }
    Ok(kept)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn overlap_carries_stereo_tail_and_preserves_partial_final_block() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let mut stem = Stem::new(dir.path())?;
        let mut audio = vec![0.; WINDOW * 2];
        let fade = vec![0.25; HOP];
        audio[HOP] = 0.5;
        audio[WINDOW + HOP] = -0.5;
        stem.overlap(&audio, &fade, &mut [])?;
        audio[0] = 0.25;
        audio[WINDOW] = 0.5;
        let mut block = [[0.; 2]; 2];
        stem.overlap(&audio, &fade, &mut block)?;
        assert_eq!(block, [[0.4375, -0.25], [0., 0.]]);
        assert_eq!(stem.file.metadata()?.len(), 16);
        Ok(())
    }

    #[test]
    fn rejects_nonfinite_estimates_and_drops_inactive_stems() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let mut stem = Stem::new(dir.path())?;
        let fade = vec![1.; HOP];
        let mut audio = vec![0.; WINDOW * 2];
        let path = dir.path().join("silent.wav");
        stem.overlap(&audio, &fade, &mut [[0.; 2]])?;
        assert!(!stem.write_if_active(&path, &mut [[0.; 2]], 1.)?);
        assert!(!path.exists());
        let mut stem = Stem::new(dir.path())?;
        audio[0] = f32::NAN;
        assert!(stem.overlap(&audio, &fade, &mut [[0.; 2]]).is_err());
        Ok(())
    }
}
