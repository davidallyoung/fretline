use std::{env, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=LIBTORCH");
    println!("cargo:rerun-if-changed=native");
    let torch = env::var_os("LIBTORCH")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(".models/libtorch"));
    let lib = torch.join("lib");
    assert!(
        torch.join("include/ATen/ATen.h").exists(),
        "Install LibTorch in .models/libtorch or set LIBTORCH to its root"
    );
    let mut build = cc::Build::new();
    build
        .cpp(true)
        .std("c++17")
        .warnings(false)
        .flag_if_supported("/EHsc")
        .flag_if_supported("/bigobj")
        .include(torch.join("include"))
        .include(torch.join("include/torch/csrc/api/include"))
        .file("native/mega.cpp");
    if std::path::Path::new("native/detect.cpp").exists() {
        build.file("native/detect.cpp");
    }
    build.compile("fretline_native");
    println!("cargo:rustc-link-search=native={}", lib.display());
    println!("cargo:rustc-link-lib=torch_cpu");
    println!("cargo:rustc-link-lib=c10");
    if lib.join("torch_cuda.lib").exists() {
        println!("cargo:rustc-link-lib=torch_cuda");
        println!("cargo:rustc-link-arg=/INCLUDE:?warp_size@cuda@at@@YAHXZ");
    }
}
