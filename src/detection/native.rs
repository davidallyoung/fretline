use super::PITCHES;
use crate::mega::weights::{self, Kind};
use anyhow::{Context, Result, ensure};
use std::ffi::{CStr, CString, c_char, c_void};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

unsafe extern "C" {
    fn detect_create(model: *mut *mut c_void, crepe: bool, gpu: *mut bool) -> *const c_char;
    fn detect_destroy(model: *mut c_void);
    fn detect_weight(
        model: *mut c_void,
        name: *const c_char,
        dims: *const i64,
        rank: usize,
        bytes: *const u8,
        length: usize,
    ) -> *const c_char;
    fn detect_run(
        model: *const c_void,
        index: i32,
        size: i64,
        data: *mut f32,
        out: *mut f32,
        count: usize,
    ) -> *const c_char;
}

pub struct Model {
    ptr: *mut c_void,
    pub gpu: bool,
    path: PathBuf,
}

// The C++ object is owned by one Model, accessed exclusively under its cache mutex.
unsafe impl Send for Model {}
impl Drop for Model {
    fn drop(&mut self) {
        unsafe { detect_destroy(self.ptr) }
    }
}

fn check(error: *const c_char) -> Result<()> {
    // Exceptions are copied to a thread-local string valid until the next native call.
    if !error.is_null() {
        anyhow::bail!("{}", unsafe { CStr::from_ptr(error) }.to_string_lossy())
    }
    Ok(())
}

impl Model {
    pub fn with<T>(models: &Path, crepe: bool, run: impl FnOnce(&Model) -> Result<T>) -> Result<T> {
        static GUITAR: Mutex<Option<Model>> = Mutex::new(None);
        static CREPE: Mutex<Option<Model>> = Mutex::new(None);
        let mut slot = if crepe { &CREPE } else { &GUITAR }
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        let path = models.join(if crepe { "full.pth" } else { "guitar.npz" });
        if let Some(m) = slot.as_ref()
            && m.path == path
        {
            return run(m);
        }
        let mut ptr = std::ptr::null_mut();
        let mut gpu = false;
        check(unsafe { detect_create(&mut ptr, crepe, &mut gpu) })?;
        let mut model = Model { ptr, gpu, path };
        if crepe {
            model.load_crepe()?;
        } else {
            model.load_guitar()?;
        }
        run(slot.insert(model))
    }
    fn weight(&mut self, name: &str, dims: &[i64], data: &[u8]) -> Result<()> {
        let name = CString::new(name)?;
        check(unsafe {
            detect_weight(
                self.ptr,
                name.as_ptr(),
                dims.as_ptr(),
                dims.len(),
                data.as_ptr(),
                data.len(),
            )
        })
    }
    fn load_crepe(&mut self) -> Result<()> {
        let digest = [
            0x13, 0x32, 0x25, 0x60, 0x4D, 0xED, 0xD2, 0xE4, 0x00, 0x5F, 0x8B, 0xBD, 0x1B, 0xD0,
            0xA2, 0xEC, 0x07, 0x3B, 0xA8, 0xB7, 0xA6, 0xCD, 0x31, 0xFF, 0x6D, 0x5E, 0xDB, 0xBF,
            0xA3, 0x53, 0x99, 0x86,
        ];
        weights::read(&self.path.clone(), &digest, |name, dims, kind, data| {
            if name.ends_with(".num_batches_tracked") {
                return Ok(());
            }
            ensure!(matches!(kind, Kind::Float), "Expected float CREPE weights");
            self.weight(name, dims, data)
        })
    }
    fn load_guitar(&mut self) -> Result<()> {
        let mut zip = zip::ZipArchive::new(std::fs::File::open(&self.path)?)?;
        for i in 0..zip.len() {
            let mut entry = zip.by_index(i)?;
            let name = entry
                .name()?
                .strip_suffix(".npy")
                .context("Expected a NumPy tensor")?
                .to_owned();
            if name.ends_with(".num_batches_tracked") {
                continue;
            }
            let mut prefix = [0u8; 10];
            entry.read_exact(&mut prefix)?;
            ensure!(
                &prefix[..8] == b"\x93NUMPY\x01\0",
                "Expected a NumPy v1 tensor"
            );
            let mut header = vec![0; u16::from_le_bytes([prefix[8], prefix[9]]) as usize];
            entry.read_exact(&mut header)?;
            let header = std::str::from_utf8(&header)?;
            ensure!(
                header.contains("'<f4'") && header.contains("'fortran_order': False"),
                "Expected contiguous float32 guitar weights"
            );
            let shape = header
                .split_once("'shape': (")
                .and_then(|(_, s)| s.split_once(')'))
                .context("Missing tensor shape")?
                .0;
            let dims = shape
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::parse::<i64>)
                .collect::<Result<Vec<_>, _>>()?;
            let n = dims
                .iter()
                .try_fold(4usize, |a, &b| a.checked_mul(usize::try_from(b).ok()?))
                .context("Invalid weight dimensions")?;
            ensure!(
                n <= 4_000_000 && entry.size() == (n + 10 + header.len()) as u64,
                "Invalid guitar weight size"
            );
            let mut data = vec![0; n];
            entry.read_exact(&mut data)?;
            self.weight(&name, &dims, &data)?;
        }
        Ok(())
    }
    pub fn predict(&self, index: i32, input: &mut [f32]) -> Result<Vec<f32>> {
        let (width, output) = match index {
            -1 => (1024, 360),
            0 | 1 => (48 * PITCHES, 2 * PITCHES),
            2 => (64 * PITCHES, PITCHES),
            _ => anyhow::bail!("Unknown detector"),
        };
        ensure!(input.len().is_multiple_of(width), "Misaligned input");
        let size = input.len() / width;
        let mut prediction = vec![0.0; size * output];
        // The input is borrowed only for this synchronous call and the native side
        // checks its result size before copying into the caller's output.
        check(unsafe {
            detect_run(
                self.ptr,
                index,
                size as i64,
                input.as_mut_ptr(),
                prediction.as_mut_ptr(),
                prediction.len(),
            )
        })?;
        Ok(prediction)
    }
}
