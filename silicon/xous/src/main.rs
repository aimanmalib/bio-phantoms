//! Host build: runs the plan against the stand-in BIO block and writes the result
//! file, so the run logic and the file format can be checked without a chip.
//!
//!   bio-phantoms-check [--plan FILE] [--seed N] [--out FILE] [--only NAME]
//!
//! The board build (board/) replaces `FakeBio` and `FixedSeed` with the chip's
//! BIO block and its TRNG seed (see README.md).

use std::time::{SystemTime, UNIX_EPOCH};

use bio_phantoms_check::fake::FakeBio;
use bio_phantoms_check::json::{document, exit_code, iso_utc, Meta};
use bio_phantoms_check::plan::parse;
use bio_phantoms_check::rng::FixedSeed;
use bio_phantoms_check::run::run_plan;
use bio_phantoms_check::sha256::{hex, Digest, Sha256};

fn now() -> String { iso_utc(SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)) }

fn main() {
    let mut plan_path = concat!(env!("CARGO_MANIFEST_DIR"), "/plan.txt").to_string();
    let (mut seed, mut out, mut only) = (1u64, None::<String>, None::<String>);
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        let mut val = || args.next().unwrap_or_else(|| fail(&format!("{a} needs a value")));
        match a.as_str() {
            "--plan" => plan_path = val(),
            "--seed" => {
                let v = val();
                let n = v.strip_prefix("0x").map(|h| u64::from_str_radix(h, 16)).unwrap_or_else(|| v.parse());
                seed = n.unwrap_or_else(|_| fail("--seed takes a number"));
            }
            "--out" => out = Some(val()),
            "--only" => only = Some(val()),
            _ => fail(&format!("unknown argument {a}")),
        }
    }
    let text = std::fs::read_to_string(&plan_path).unwrap_or_else(|e| fail(&format!("{plan_path}: {e}")));
    let plan = parse(&text).unwrap_or_else(|e| fail(&e));
    let mut plan_digest = Box::new(Sha256::default());
    plan_digest.update(text.as_bytes());
    let plan_sha = hex(&plan_digest.finish());
    let started = now();
    let keep = |name: &str| only.as_deref().is_none_or(|o| name.starts_with(o));
    let mut bio = FakeBio::new(&plan);
    let outcome = run_plan(&plan, &mut bio, &mut FixedSeed(seed), Box::new(Sha256::default()), &keep)
        .unwrap_or_else(|e| fail(&e));
    let meta = Meta { started: &started, finished: &now(), firmware: None, host: "host (stand-in BIO block)", plan_sha256: &plan_sha };
    let doc = document(&plan, &outcome, &meta);
    match out {
        Some(p) => std::fs::write(&p, doc).unwrap_or_else(|e| fail(&format!("{p}: {e}"))),
        None => print!("{doc}"),
    }
    eprintln!("Score: {}", outcome.score());
    eprintln!("Event register: {}", bio_phantoms_check::events::summary(&outcome.events));
    std::process::exit(exit_code(&outcome));
}

fn fail(msg: &str) -> ! {
    eprintln!("bio-phantoms-check: {msg}");
    std::process::exit(2)
}
