//! Hosted build of `bio-phantoms-check`: runs the plan once as a Xous process under
//! the xous-core kernel in hosted mode (ADR 0031), then prints the result file
//! between the same marker lines as the board build and exits.
//!
//! * BIO block: `FakeBio` from the library, the RTL table. Hosted mode has no BIO
//!   server (bao1x-hal leaves its `bio` module out there), so no answer here comes
//!   from a chip.
//! * Seed: the hosted kernel's random pool through `xous::create_server_id`, the
//!   same call the board build makes. The hosted pool is a seeded ChaCha8
//!   generator, so the seed repeats from run to run.
//! * Log: through the Xous log server, as on the board.
//!
//! Built and run by `run-hosted.sh`; `tools/xous_emu.py` turns the console text
//! into `results/xous-emu.json`.
use bio_phantoms_check::events;
use bio_phantoms_check::fake::FakeBio;
use bio_phantoms_check::json::{document, exit_code, Meta};
use bio_phantoms_check::plan::parse;
use bio_phantoms_check::rng::Entropy;
use bio_phantoms_check::run::run_plan;
use bio_phantoms_check::sha256::{hex, Digest, Sha256};

const PLAN: &str = include_str!("../../plan.txt");

struct KernelPool;
impl Entropy for KernelPool {
    fn seed(&mut self) -> u64 {
        let id = xous::create_server_id().expect("kernel random pool").to_array();
        ((id[0] as u64) << 32) | id[1] as u64
    }
    fn source(&self) -> &'static str { "kernel pool (xous hosted)" }
}

fn main() -> ! {
    log_server::init_wait().unwrap();
    log::set_max_level(log::LevelFilter::Info);
    log::info!("bio-phantoms-hosted PID {}", xous::process::id());
    let plan = parse(PLAN).expect("plan");
    let mut d = Box::new(Sha256::default());
    d.update(PLAN.as_bytes());
    let plan_sha = hex(&d.finish());
    let mut bio = FakeBio::new(&plan);
    let t0 = std::time::Instant::now();
    let outcome = run_plan(&plan, &mut bio, &mut KernelPool, Box::new(Sha256::default()), &|_| true).expect("run");
    let finished = format!("{} ms after start", t0.elapsed().as_millis());
    let firmware = format!("xous-core {} hosted", option_env!("BIO_PHANTOMS_XOUS_COMMIT").unwrap_or("unknown"));
    let meta = Meta {
        started: "hosted, no clock",
        finished: &finished,
        firmware: Some(&firmware),
        host: "xous hosted mode, stand-in BIO block",
        plan_sha256: &plan_sha,
    };
    println!("----- BEGIN bio-phantoms result -----");
    print!("{}", document(&plan, &outcome, &meta));
    println!("----- END bio-phantoms result -----");
    println!("Score: {} (exit {})", outcome.score(), exit_code(&outcome));
    println!("Event register: {}", events::summary(&outcome.events));
    xous::terminate_process(exit_code(&outcome) as u32)
}
