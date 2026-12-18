//! Link the hybrid/table-packaging system libraries.
//!
//! No brotli/zstd crates are available offline (checked the
//! cargo registry cache 2026-12-17: only jni and its deps), so
//! dz21 FFI-links the C libraries directly (declarations in
//! src/main.rs, "hybrid DZHYB1" section):
//!
//! - brotli: static libbrotlienc.a / libbrotlidec.a /
//!   libbrotlicommon.a, so the desktop binary carries its
//!   brotli encoder/decoder (also what inflates the embedded
//!   English tables).  On this VM they are in
//!   /usr/lib/x86_64-linux-gnu (headers /usr/include/brotli).
//! - zstd: only the shared libzstd.so.1 exists here (no
//!   libzstd.so dev symlink, no .a, no header), so it is
//!   linked verbatim by soname from /lib/x86_64-linux-gnu.
//!   The binary therefore needs libzstd.so.1 at runtime
//!   (present on this VM; check `ldd dz21`).
//!
//! Android (next step, not done here): the NDK sysroot has
//! neither library as a public link target, so the APK build
//! must compile brotli + zstd C sources for arm64-v8a into
//! static archives and point this script at them:
//!   DZ_BROTLI_LIB_DIR=<dir with libbrotli{enc,dec,common}.a>
//!   DZ_ZSTD_LIB_DIR=<dir with libzstd.a>
//!   DZ_ZSTD_STATIC=1
//! With those set (any target), the script links from those
//! directories instead of the desktop system paths.  The
//! embedded table package to ship is
//! rust-v21/tables/en-expandedpool.br (51,506 B, already
//! include_bytes!-ed by src/main.rs, so it rides along when
//! main.rs is copied into the Android crate).

use std::env;

fn decode_tables() {
    // tables/en-expandedpool.br.b64 is the brotli table package
    // stored as base64 text (keeps the repo all-text); decode it
    // to OUT_DIR for include_bytes! in src/main.rs.
    let src = std::path::Path::new("tables/en-expandedpool.br.b64");
    println!("cargo:rerun-if-changed={}", src.display());
    let text = std::fs::read_to_string(src).expect("read tables b64");
    let mut vals: Vec<u8> = Vec::new();
    for c in text.bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            b'=' | b'\n' | b'\r' | b' ' | b'\t' => continue,
            _ => panic!("bad base64 byte {c}"),
        };
        vals.push(v);
    }
    let mut out: Vec<u8> = Vec::new();
    for chunk in vals.chunks(4) {
        let mut n: u32 = 0;
        for &v in chunk { n = (n << 6) | v as u32; }
        n <<= 6 * (4 - chunk.len());
        out.push((n >> 16) as u8);
        if chunk.len() > 2 { out.push((n >> 8) as u8); }
        if chunk.len() > 3 { out.push(n as u8); }
    }
    let dst = std::path::Path::new(&env::var("OUT_DIR").unwrap())
        .join("en-expandedpool.br");
    std::fs::write(dst, out).expect("write decoded tables");
}

fn main() {
    decode_tables();
    println!("cargo:rerun-if-env-changed=DZ_BROTLI_LIB_DIR");
    println!("cargo:rerun-if-env-changed=DZ_ZSTD_LIB_DIR");
    println!("cargo:rerun-if-env-changed=DZ_ZSTD_STATIC");

    let brotli_dir = env::var("DZ_BROTLI_LIB_DIR").ok();
    let zstd_dir = env::var("DZ_ZSTD_LIB_DIR").ok();
    let zstd_static = env::var("DZ_ZSTD_STATIC").is_ok();
    let target = env::var("TARGET").unwrap_or_default();
    let android = target.contains("android");

    // Brotli: static archives, enc/dec before common.
    match &brotli_dir {
        Some(dir) => println!("cargo:rustc-link-search=native={dir}"),
        None if !android => {
            println!(
                "cargo:rustc-link-search=native=/usr/lib/x86_64-linux-gnu"
            );
        }
        None => {}
    }
    println!("cargo:rustc-link-lib=static=brotlienc");
    println!("cargo:rustc-link-lib=static=brotlidec");
    println!("cargo:rustc-link-lib=static=brotlicommon");

    // Zstd: static archive when provided (Android), else the
    // system shared library by verbatim soname.
    if zstd_static {
        if let Some(dir) = &zstd_dir {
            println!("cargo:rustc-link-search=native={dir}");
        }
        println!("cargo:rustc-link-lib=static=zstd");
    } else {
        match &zstd_dir {
            Some(dir) => {
                println!("cargo:rustc-link-search=native={dir}");
            }
            None if !android => {
                println!(
                    "cargo:rustc-link-search=native=/lib/x86_64-linux-gnu"
                );
            }
            None => {}
        }
        println!("cargo:rustc-link-lib=dylib:+verbatim=libzstd.so.1");
    }
}
